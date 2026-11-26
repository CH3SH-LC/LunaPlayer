"""
MusicProvider – online music search & download.

The sites we talk to expose the *maicong/music* style search interface: a
single POST endpoint that answers ``{"code": 200, "data": [...]}``.  Several
mirrors run the very same code, so the mirror list is **data, not logic**:
append a :class:`MusicSource` to :data:`SOURCES` to add another site, and the
UI/fallback machinery picks it up automatically.

All I/O runs in background QThreads; every search tries the selected mirror
first and silently falls back to the other mirrors when it is down, which is
what makes the feature survive a single site going away.
"""

from __future__ import annotations

import logging, re
from dataclasses import dataclass
from pathlib import Path
from typing import Callable
from urllib.parse import quote, unquote, urlencode, urljoin

import urllib3
from PySide6.QtCore import QObject, QThread, Signal

from app.models.song import Song

logger = logging.getLogger(__name__)

UA = ("Mozilla/5.0 (Linux; Android 6.0; Nexus 5 Build/MRA58N) "
      "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/127.0.0.0 Mobile Safari/537.36")
HTTP = urllib3.PoolManager(timeout=20.0, retries=3, maxsize=10)

# Platform ids are what the search API expects in ``type``.
# Only the platforms that current mirrors still serve are exposed in the UI;
# kugou/kuwo return no usable results or links, so they are left out.
PLATFORMS: tuple[tuple[str, str], ...] = (
    ("netease", "网易云音乐"),
    ("qq", "QQ音乐"),
)

AUTO_SITE = "auto"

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
# Search mirrors (data-driven)
# ---------------------------------------------------------------------------

def _abs(url: str, base_url: str) -> str:
    if not url or url.startswith(("http://", "https://")):
        return url
    return urljoin(base_url, url)


def _to_seconds(value: object) -> float:
    try:
        return float(value or 0)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return 0.0


def _build_song(item: dict, base_url: str) -> Song | None:
    """Map one search result to a :class:`Song`.

    Mirrors differ slightly in field names (``name``/``artist`` vs
    ``title``/``author``) and in how they ship the lyrics: some return inline
    LRC text, older ones a URL.  Both shapes are accepted here so one parser
    covers the whole family of sites.
    """
    title = (item.get("title") or item.get("name") or "").strip()
    if not title:
        return None
    lrc_raw = str(item.get("lrc") or "").strip()
    lyrics_text = lrc_raw if lrc_raw.startswith("[") else ""
    # Format is left empty — it is detected from the actual file content at
    # download time (_select_audio_format) or at play time (audio engine).
    return Song(
        title=title,
        artist=(item.get("author") or item.get("artist") or "").strip() or "未知艺术家",
        album=(item.get("album") or "").strip(),
        file_path=_abs(str(item.get("url") or ""), base_url),
        file_format="",
        duration=_to_seconds(item.get("duration")),
        lrc_url="" if lyrics_text else _abs(lrc_raw, base_url),
        lyrics_text=lyrics_text,
    )


@dataclass(frozen=True)
class MusicSource:
    """One search-API mirror.

    ``supports`` lists the platforms the site is known to answer for; it is a
    hint used to pick mirrors and to skip requests that are known to fail.
    ``parse`` lets a site with a different JSON shape plug in its own mapper.
    """

    id: str
    name: str
    base_url: str
    supports: tuple[str, ...]
    parse: Callable[[dict, str], Song | None] = _build_song


SOURCES: tuple[MusicSource, ...] = (
    MusicSource("imfang", "imfang", "https://m.imfang.net/", ("netease", "qq")),
    MusicSource("iqwq", "iqwq", "https://music.iqwq.cn/", ("netease",)),
)

SITE_OPTIONS: tuple[tuple[str, str], ...] = (
    (AUTO_SITE, "自动选择"),
    *((source.id, source.name) for source in SOURCES),
)


def get_source(source_id: str) -> MusicSource | None:
    """Return the mirror with *source_id*, or ``None``."""
    return next((source for source in SOURCES if source.id == source_id), None)


def candidate_sources(platform: str, site_id: str = AUTO_SITE) -> list[MusicSource]:
    """Mirrors to try for *platform*, most preferred first.

    The user-selected mirror comes first, followed by the remaining mirrors,
    so a dead or degraded site is compensated for by the others.
    """
    preferred = get_source(site_id)
    if preferred is None:
        ordered = list(SOURCES)
    else:
        ordered = [preferred, *(source for source in SOURCES if source is not preferred)]
    supported = [source for source in ordered if platform in source.supports]
    # Unknown platform: still try every mirror rather than refusing outright,
    # because "supports" is only a hint captured when the site was added.
    return supported or ordered


def _search_headers(source: MusicSource, referer: str) -> dict:
    return {
        "User-Agent": UA,
        "Accept": "application/json, text/javascript, */*; q=0.01",
        "Accept-Encoding": "gzip, deflate",
        "Origin": source.base_url.rstrip("/"),
        "Referer": referer,
        "X-Requested-With": "XMLHttpRequest",
        "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
    }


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
    """One mirror failed; the caller may try the next one."""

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


class _SearchWorker(_Worker):
    task_done = Signal(list)   # List[Song]

    def __init__(self, keyword: str, page: int, platform: str,
                 sources: list[MusicSource], parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._keyword = keyword
        self._page = page
        self._platform = platform
        self._sources = sources

    def run_task(self) -> None:
        failures: list[tuple[str, str]] = []
        answered = False
        for source in self._sources:
            try:
                songs = self._search(source)
            except _SourceError as exc:
                logger.warning("search via %s failed: %s", source.id, exc.detail)
                failures.append((exc.category, f"{source.name}: {exc.detail}"))
                continue
            answered = True
            if songs:
                if source is not self._sources[0]:
                    logger.info("search served by fallback mirror %s", source.id)
                self.task_done.emit(songs)
                return
        if answered:
            # A mirror answered — there simply was no match.
            self.task_done.emit([])
            return
        category = "network" if all(cat == "network" for cat, _ in failures) else "server"
        self.error.emit(category, "；".join(text for _, text in failures) or "未知错误")

    def _search(self, source: MusicSource) -> list[Song]:
        params = {"input": self._keyword, "filter": "name",
                  "type": self._platform, "page": self._page}
        referer = f"{source.base_url}?name={quote(self._keyword, safe='')}&type={self._platform}"
        try:
            resp = HTTP.request("POST", source.base_url,
                                headers=_search_headers(source, referer),
                                body=urlencode(params))
        except (urllib3.exceptions.HTTPError, OSError) as exc:
            raise _SourceError("network", "无法连接") from exc
        if resp.status != 200:
            raise _SourceError("server", f"HTTP {resp.status}")
        try:
            payload = resp.json()
        except ValueError as exc:
            raise _SourceError("server", "返回数据格式异常") from exc
        if not isinstance(payload, dict):
            raise _SourceError("server", "返回数据格式异常")
        if payload.get("code") != 200:
            raise _SourceError(
                "server", str(payload.get("error") or payload.get("code") or "未知错误"))
        items = payload.get("data")
        if not isinstance(items, list):
            return []
        return [song for item in items
                if isinstance(item, dict) and (song := source.parse(item, source.base_url))]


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


class _LyricsWorker(_Worker):
    task_done = Signal(str)   # saved .lrc path when saving; otherwise LRC text
    def __init__(self, lrc_url: str, save_path: str | None = None,
                 parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._lrc_url = lrc_url
        self._save_path = save_path

    def run_task(self) -> None:
        resp = HTTP.request("GET", self._lrc_url, headers=_media_headers())
        if resp.status == 200:
            text = resp.data.decode("utf-8", errors="replace")
            if self._save_path:
                # Persist the LRC next to the audio download (same base name)
                # so the lyrics window can find it at play time.
                path = Path(self._save_path)
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(text, encoding="utf-8")
                self.task_done.emit(str(path))
            else:
                self.task_done.emit(text)
        else:
            self.error.emit("server", f"HTTP {resp.status}")


# ===================================================================
# MusicProvider – main-thread API
# ===================================================================

class MusicProvider(QObject):
    """Search, download & lyrics.  All operations are async (QThread)."""

    results_ready = Signal(list)        # List[Song]
    search_error = Signal(str, str)   # (category, detail)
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

    def search(self, keyword: str, page: int = 1,
               source: str = "netease", site: str = AUTO_SITE) -> None:
        """Search *keyword*, falling back to other mirrors on failure."""
        sources = candidate_sources(source, site)
        w = _SearchWorker(keyword, page, source, sources, self)
        w.task_done.connect(self.results_ready.emit)
        w.error.connect(self.search_error.emit)
        self._run(w)

    def download(self, song: Song, save_dir: str) -> None:
        safe_name = _sanitise(f"{song.artist} - {song.title}") or song.title
        w = _DownloadWorker(song.file_path, save_dir, safe_name, song.file_format, self)
        w.task_done.connect(lambda p, fmt: self._on_download_done(song, p, fmt))
        w.error.connect(lambda cat, msg: self.download_error.emit(song, msg))
        self._run(w)

    def fetch_lyrics(self, lrc_url: str) -> None:
        w = _LyricsWorker(lrc_url, parent=self)
        w.task_done.connect(self.lyrics_ready.emit)
        w.error.connect(lambda cat, msg: self.lyrics_error.emit(cat, msg))
        self._run(w)

    def download_lyrics(self, song: Song, save_dir: str) -> None:
        """Save the lyrics of *song* as a ``.lrc`` file next to the audio.

        The file uses the same base name as the audio download
        (``<artist> - <title>.lrc``) so the lyrics window can find it via
        ``Path(song.file_path).with_suffix(".lrc")`` at play time.  Mirrors
        that embed the lyrics in the search response are written directly —
        only URL-based lyrics need a network round-trip.
        """
        safe_name = _sanitise(f"{song.artist} - {song.title}") or song.title
        save_path = str(Path(save_dir) / f"{safe_name}.lrc")
        if song.lyrics_text:
            path = Path(save_path)
            try:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(song.lyrics_text, encoding="utf-8")
            except OSError as exc:
                self.lyrics_error.emit("local", str(exc))
                return
            self.lyrics_ready.emit(str(path))
            return
        if not song.lrc_url:
            return
        w = _LyricsWorker(song.lrc_url, save_path, self)
        w.task_done.connect(self.lyrics_ready.emit)
        w.error.connect(lambda cat, msg: self.lyrics_error.emit(cat, msg))
        self._run(w)

    def _on_download_done(self, song: Song, local_path: str, file_format: str) -> None:
        song.file_format = file_format
        self.download_ready.emit(song, local_path)
