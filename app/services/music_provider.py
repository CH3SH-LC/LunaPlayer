"""
MusicProvider – online music search & download.

Talks to the paid, key-protected 明月浩空 (myhkw.cn) open API::

    GET https://myhkw.cn/open/music/search?key=…&name=…&type=wy&page=1&limit=10&format=1
    GET https://myhkw.cn/open/music/info?key=…&id=…&type=…&url=1&pic=1&lrc=1

Search only returns ids, so a second ``info`` call resolves the MP3 address
and the lyrics.  That call is made lazily — when the user actually adds the
song to the playlist or downloads it — because the API is billed per request.

The key belongs to the user, never to the repository: it is read from the
user config file (设置 → 在线音乐) or the ``MYHKW_API_KEY`` environment
variable and is redacted from every error message we surface or log.
"""

from __future__ import annotations

import logging, os, re
from pathlib import Path
from urllib.parse import unquote

import urllib3
from PySide6.QtCore import QObject, QThread, Signal

from app.models.song import Song
from app.services import config as cfg

logger = logging.getLogger(__name__)

UA = ("Mozilla/5.0 (Linux; Android 6.0; Nexus 5 Build/MRA58N) "
      "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/127.0.0.0 Mobile Safari/537.36")
HTTP = urllib3.PoolManager(timeout=20.0, retries=2, maxsize=10)

API_BASE = "https://myhkw.cn/open/music/"
API_KEY_SETTING = "myhkw_api_key"
API_KEY_ENV = "MYHKW_API_KEY"
SEARCH_LIMIT = 10

# UI platform id -> the ``type`` code expected by the API.
PLATFORM_TYPES = {"netease": "wy", "qq": "qq"}

PLATFORMS: tuple[tuple[str, str], ...] = (
    ("netease", "网易云音乐"),
    ("qq", "QQ音乐"),
)

_CONTENT_TYPE_FORMATS = {
    "audio/aac": "aac",
    "audio/flac": "flac",
    "audio/mp4": "m4a",
    "audio/mpeg": "mp3",
    "audio/ogg": "ogg",
    "audio/opus": "opus",
    "audio/wav": "wav",
    "audio/x-aac": "aac",
    "audio/x-flac": "flac",
    "audio/x-m4a": "m4a",
    "audio/x-ms-wma": "wma",
    "audio/x-wav": "wav",
}
_FORMAT_ALIASES = {
    "mpeg": "mp3",
    "mp4": "m4a",
    "x-flac": "flac",
    "x-m4a": "m4a",
    "x-ms-wma": "wma",
    "x-wav": "wav",
}


# ---------------------------------------------------------------------------
# API access (key handling + one thin request helper)
# ---------------------------------------------------------------------------

def get_api_key() -> str:
    """Return the user's API key (env var wins over the config file).

    The key is deliberately *not* a constant here: shipping it in the source
    would publish a paid credential to everyone with the repository.
    """
    return (os.environ.get(API_KEY_ENV) or cfg.get(API_KEY_SETTING, "") or "").strip()


def _redact(text: str, key: str) -> str:
    """Strip the API key out of messages that may echo the request URL."""
    return text.replace(key, "***") if key else text


def remote_ref(platform: str, track_id: str) -> str:
    """Opaque ``"<type>:<id>"`` handle used to resolve a song later."""
    return f"{PLATFORM_TYPES.get(platform, platform)}:{track_id}"


def _split_remote_ref(ref: str) -> tuple[str, str]:
    api_type, _, track_id = ref.partition(":")
    return api_type, track_id


def _media_headers() -> dict:
    return {
        "User-Agent": UA,
        "Accept": "*/*",
        "Accept-Encoding": "gzip, deflate",
    }


def _sanitise(name: str) -> str:
    # Replace illegal filename characters with '_'.
    # Keep trailing spaces/dots — they are valid in most FS but we strip
    # leading/trailing whitespace for convenience.
    return re.sub(r'[\\/:*?"<>|]', "_", name).strip()


def _normalise_format(value: object) -> str:
    if value is None:
        return ""
    cleaned = str(value).strip().lower().lstrip(".")
    cleaned = cleaned.split(";", 1)[0].strip()
    cleaned = _FORMAT_ALIASES.get(cleaned, cleaned)
    if not re.fullmatch(r"[a-z0-9]{1,8}", cleaned):
        return ""
    return cleaned

def _format_from_content_disposition(value: str | None) -> str:
    if not value:
        return ""
    match = re.search(r"filename\*\s*=\s*(?:UTF-8'')?([^;]+)", value, re.IGNORECASE)
    if match:
        filename = unquote(match.group(1).strip().strip('"'))
        return _normalise_format(Path(filename).suffix)
    match = re.search(r'filename\s*=\s*"?([^";]+)"?', value, re.IGNORECASE)
    if not match:
        return ""
    return _normalise_format(Path(match.group(1).strip()).suffix)


def _format_from_content_type(value: str | None) -> str:
    if not value:
        return ""
    content_type = value.split(";", 1)[0].strip().lower()
    if content_type in _CONTENT_TYPE_FORMATS:
        return _CONTENT_TYPE_FORMATS[content_type]
    if content_type.startswith("audio/"):
        return _normalise_format(content_type.split("/", 1)[1])
    return ""


def _format_from_url(url: str) -> str:
    if not url:
        return ""
    path = url.split("?", 1)[0].split("#", 1)[0]
    return _normalise_format(Path(path).suffix)


def _format_from_magic(data: bytes) -> str:
    if data.startswith(b"ID3") or data[:2] == b"\xff\xfb" or data[:2] == b"\xff\xf3":
        return "mp3"
    if data.startswith(b"fLaC"):
        return "flac"
    if data.startswith(b"OggS"):
        return "ogg"
    if data.startswith(b"RIFF") and data[8:12] == b"WAVE":
        return "wav"
    if data.startswith(b"FORM") and data[8:12] in (b"AIFF", b"AIFC"):
        return "aiff"
    if len(data) >= 12 and data[4:8] == b"ftyp":
        return "m4a"
    if data.startswith(b"\x30\x26\xb2\x75\x8e\x66\xcf\x11"):
        return "wma"
    return ""


def _header_value(headers: object, name: str) -> str | None:
    get_header = getattr(headers, "get", None)
    value = get_header(name) if get_header else None
    if value is not None:
        return str(value)
    items = getattr(headers, "items", None)
    if not items:
        return None
    wanted = name.lower()
    for key, item_value in items():
        if str(key).lower() == wanted:
            return str(item_value)
    return None


def _select_audio_format(headers: object, url: str, first_chunk: bytes,
                         fallback: str = "") -> str:
    content_disposition = _header_value(headers, "Content-Disposition")
    content_type = _header_value(headers, "Content-Type")
    fallback_format = _normalise_format(fallback)
    return (
        _format_from_magic(first_chunk)
        or _format_from_content_type(content_type)
        or _format_from_content_disposition(content_disposition)
        or _format_from_url(url)
        or fallback_format
        or "mp3"
    )


def _looks_like_web_page(headers: object, first_chunk: bytes) -> bool:
    """True when the server answered with a page instead of audio.

    Songs without rights come back as the site's error page with status 200;
    saving that as ``.mp3`` would poison the playlist, so reject it early.
    """
    content_type = (_header_value(headers, "Content-Type") or "").lower()
    if content_type.startswith("text/"):
        return True
    return first_chunk.lstrip()[:1] == b"<"


# ---------------------------------------------------------------------------
# Generic worker helper – reduces boilerplate for Search/Download/Lyrics
# ---------------------------------------------------------------------------

class _SourceError(Exception):
    """One API request failed."""

    def __init__(self, category: str, detail: str) -> None:
        super().__init__(detail)
        self.category = category
        self.detail = detail


class _Worker(QThread):
    """Minimal QThread wrapper. Implement ``run_task()`` in subclasses."""

    # Use a name that does NOT shadow QThread.finished so the built-in
    # signal (which fires on thread exit regardless of success/error)
    # remains available for cleanup in MusicProvider._run().
    task_done = Signal(object)                    # type varies per subclass
    error = Signal(str, str)   # (category, detail) — "network" or "server"

    def run_task(self) -> None: ...               # override in subclass

    def run(self) -> None:
        try:
            self.run_task()
        except _SourceError as exc:
            self.error.emit(exc.category, exc.detail)
        except urllib3.exceptions.MaxRetryError:
            logger.exception("%s failed (network)", type(self).__name__)
            self.error.emit("network", "无法连接到服务器，请检查网络")
        except (urllib3.exceptions.ReadTimeoutError,
                ConnectionError, TimeoutError, OSError):
            logger.exception("%s failed (network)", type(self).__name__)
            self.error.emit("network", "网络连接异常，请稍后重试")
        except Exception as exc:
            logger.exception("%s failed", type(self).__name__)
            self.error.emit("server", str(exc))


def _describe_error_body(resp: object, key: str) -> str:
    """Best-effort summary of a non-200 body.

    The API answers with an HTML error page on server errors, so surface its
    title (``系统发生错误``) instead of leaving the user with a bare "HTTP 500".
    """
    try:
        text = resp.data.decode("utf-8", errors="replace")  # type: ignore[attr-defined]
    except (AttributeError, UnicodeError):
        return ""
    match = re.search(r"<title>(.*?)</title>", text, re.IGNORECASE | re.DOTALL)
    summary = match.group(1) if match else re.sub(r"<[^>]+>", " ", text)
    summary = re.sub(r"\s+", " ", _redact(summary, key)).strip()
    return f": {summary[:80]}" if summary else ""


def _api_get(path: str, **params: object) -> dict:
    """GET one API endpoint and return its parsed JSON payload.

    ``code`` is 1 on success; any other value comes with a human readable
    ``msg`` (bad key, quota exhausted, no rights, ...) that we pass through.
    """
    key = get_api_key()
    if not key:
        raise _SourceError("config", "未配置 API KEY，请在 “设置 → 在线音乐” 中填写")
    params["key"] = key
    try:
        resp = HTTP.request("GET", API_BASE + path, fields=params,
                            headers=_media_headers())
    except (urllib3.exceptions.HTTPError, OSError) as exc:
        # urllib3 puts the full request URL (key included) into its messages.
        raise _SourceError("network", _redact(str(exc), key)) from None
    if resp.status != 200:
        raise _SourceError("server", f"HTTP {resp.status}{_describe_error_body(resp, key)}")
    try:
        payload = resp.json()
    except ValueError as exc:
        raise _SourceError("server", "返回数据格式异常") from exc
    if not isinstance(payload, dict):
        raise _SourceError("server", "返回数据格式异常")
    if payload.get("code") != 1:
        raise _SourceError("server", str(payload.get("msg") or "未知错误"))
    return payload


def _song_from_search_item(item: dict, platform: str) -> Song | None:
    """Build a not-yet-resolved :class:`Song` from one search result."""
    title = str(item.get("name") or "").strip()
    track_id = str(item.get("id") or "").strip()
    if not title or not track_id:
        return None
    artist = item.get("artist")
    if isinstance(artist, list):
        artist = "/".join(str(part) for part in artist)
    return Song(
        title=title,
        artist=str(artist or "").strip() or "未知艺术家",
        album=str(item.get("album") or "").strip(),
        remote_ref=remote_ref(str(item.get("type") or platform), track_id),
    )


class _SearchWorker(_Worker):
    task_done = Signal(list)   # List[Song]

    def __init__(self, keyword: str, page: int, platform: str,
                 parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._keyword, self._page, self._platform = keyword, page, platform

    def run_task(self) -> None:
        payload = _api_get("search", name=self._keyword,
                           type=PLATFORM_TYPES.get(self._platform, self._platform),
                           page=self._page, limit=SEARCH_LIMIT, format=1)
        items = payload.get("data")
        if not isinstance(items, list):
            self.task_done.emit([])
            return
        self.task_done.emit([
            song for item in items
            if isinstance(item, dict)
            and (song := _song_from_search_item(item, self._platform))
        ])


class _ResolveWorker(_Worker):
    """Fill a search result with its MP3 address and lyrics."""

    task_done = Signal(object)   # Song

    def __init__(self, song: Song, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._song = song

    def run_task(self) -> None:
        api_type, track_id = _split_remote_ref(self._song.remote_ref)
        payload = _api_get("info", id=track_id, type=api_type, url=1, pic=1, lrc=1)
        data = payload.get("data")
        if not isinstance(data, dict):
            raise _SourceError("server", "返回数据格式异常")
        url = str(data.get("url") or "").strip()
        if not url:
            raise _SourceError("server", "该歌曲没有可用的播放地址")
        self._song.file_path = url
        self._song.lyrics_text = str(data.get("lrc") or "").strip()
        if data.get("album"):
            self._song.album = str(data["album"]).strip()
        self.task_done.emit(self._song)


class _DownloadWorker(_Worker):
    task_done = Signal(str, str)   # local path, detected format

    def __init__(self, url: str, save_dir: str, base_name: str, fallback_format: str,
                 parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._url = url
        self._save_dir = save_dir
        self._base_name = base_name
        self._fallback_format = fallback_format

    def run_task(self) -> None:
        resp = HTTP.request("GET", self._url,
            headers=_media_headers(),
            preload_content=False,
            decode_content=True)
        try:
            if resp.status != 200:
                self.error.emit("server", f"HTTP {resp.status}")
                return
            chunks = resp.stream(32768, decode_content=True)
            first_chunk = next(chunks, b"")
            if _looks_like_web_page(resp.headers, first_chunk):
                self.error.emit("server", "该歌曲无版权或链接已失效")
                return
            file_format = _select_audio_format(
                resp.headers,
                self._url,
                first_chunk,
                self._fallback_format,
            )
            save_path = Path(self._save_dir) / f"{self._base_name}.{file_format}"
            save_path.parent.mkdir(parents=True, exist_ok=True)
            with save_path.open("wb") as output:
                if first_chunk:
                    output.write(first_chunk)
                for chunk in chunks:
                    output.write(chunk)
        finally:
            resp.release_conn()
        self.task_done.emit(str(save_path), file_format)


# ===================================================================
# MusicProvider – main-thread API
# ===================================================================

class MusicProvider(QObject):
    """Search, resolve, download & lyrics.  All operations are async."""

    results_ready = Signal(list)        # List[Song] (not yet resolved)
    search_error = Signal(str, str)   # (category, detail)
    song_resolved = Signal(object)    # Song with file_path + lyrics_text filled
    resolve_error = Signal(object, str)   # Song, message
    download_ready = Signal(object, str)  # Song, local_path
    download_error = Signal(object, str)  # Song, message
    lyrics_ready = Signal(str)
    lyrics_error = Signal(str, str)   # (category, detail)

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._workers: list[QThread] = []                     # keep GC alive

    def _run(self, w: QThread) -> None:
        # Append *before* connecting finished so the lambda can safely remove.
        self._workers.append(w)
        w.finished.connect(lambda: self._workers.remove(w))
        w.start()

    def search(self, keyword: str, page: int = 1, source: str = "netease") -> None:
        w = _SearchWorker(keyword, page, source, self)
        w.task_done.connect(self.results_ready.emit)
        w.error.connect(self.search_error.emit)
        self._run(w)

    def resolve(self, song: Song) -> None:
        """Fetch the MP3 address + lyrics for a search result.

        Search results only carry an id, so playback needs this call first.
        """
        w = _ResolveWorker(song, self)
        w.task_done.connect(self.song_resolved.emit)
        w.error.connect(lambda cat, msg: self.resolve_error.emit(song, msg))
        self._run(w)

    def download(self, song: Song, save_dir: str) -> None:
        if not song.file_path:
            if not song.remote_ref:
                self.download_error.emit(song, "歌曲缺少下载地址")
                return
            w = _ResolveWorker(song, self)
            w.task_done.connect(lambda resolved: self._download_resolved(resolved, save_dir))
            w.error.connect(lambda cat, msg: self.download_error.emit(song, msg))
            self._run(w)
            return
        self._download_resolved(song, save_dir)

    def _download_resolved(self, song: Song, save_dir: str) -> None:
        safe_name = _sanitise(f"{song.artist} - {song.title}") or song.title
        w = _DownloadWorker(song.file_path, save_dir, safe_name, song.file_format, self)
        w.task_done.connect(lambda p, fmt: self._on_download_done(song, p, fmt))
        w.error.connect(lambda cat, msg: self.download_error.emit(song, msg))
        self._run(w)

    def download_lyrics(self, song: Song, save_dir: str) -> None:
        """Save the lyrics shipped by the API as a ``.lrc`` file.

        The file uses the same base name as the audio download
        (``<artist> - <title>.lrc``) so the lyrics window can find it via
        ``Path(song.file_path).with_suffix(".lrc")`` at play time.
        """
        if not song.lyrics_text:
            self.lyrics_error.emit("server", "该歌曲没有歌词")
            return
        safe_name = _sanitise(f"{song.artist} - {song.title}") or song.title
        path = Path(save_dir) / f"{safe_name}.lrc"
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(song.lyrics_text, encoding="utf-8")
        except OSError as exc:
            self.lyrics_error.emit("local", str(exc))
            return
        self.lyrics_ready.emit(str(path))

    def _on_download_done(self, song: Song, local_path: str, file_format: str) -> None:
        song.file_format = file_format
        self.download_ready.emit(song, local_path)
