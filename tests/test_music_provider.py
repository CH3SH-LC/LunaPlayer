"""Unit tests for online music provider helpers."""

from __future__ import annotations

import os
import unittest
from unittest import mock

from app.services import music_provider
from app.services.music_provider import (
    API_KEY_ENV,
    _SourceError,
    _api_get,
    _redact,
    _select_audio_format,
    _song_from_search_item,
    _split_remote_ref,
    get_api_key,
    remote_ref,
)


class TestMusicProviderFormatDetection(unittest.TestCase):
    def test_content_disposition_filename_is_used_when_no_magic(self) -> None:
        """Content-Disposition is used as a fallback when magic bytes and
        Content-Type are not available (but not preferred over magic)."""
        fmt = _select_audio_format(
            {"Content-Disposition": 'attachment; filename="track.flac"',
             "Content-Type": "application/octet-stream"},
            "https://example.com/download",
            b"",
            "mp3",
        )

        self.assertEqual(fmt, "flac")

    def test_content_type_detects_common_audio_format(self) -> None:
        fmt = _select_audio_format(
            {"content-type": "audio/x-ms-wma"},
            "https://example.com/download",
            b"",
            "",
        )

        self.assertEqual(fmt, "wma")

    def test_magic_bytes_are_preferred_over_content_type(self) -> None:
        fmt = _select_audio_format(
            {"Content-Type": "audio/mpeg"},
            "https://example.com/audio/song.mp3",
            b"fLaC\x00\x00",
            "",
        )

        self.assertEqual(fmt, "flac")

    def test_url_suffix_is_used_when_headers_are_generic(self) -> None:
        fmt = _select_audio_format(
            {"Content-Type": "application/octet-stream"},
            "https://example.com/audio/song.m4a?token=1",
            b"",
            "",
        )

        self.assertEqual(fmt, "m4a")

    def test_magic_bytes_are_preferred_over_url_suffix(self) -> None:
        fmt = _select_audio_format(
            {"Content-Type": "application/octet-stream"},
            "https://example.com/audio/song.mp3",
            b"fLaC\x00\x00",
            "",
        )

        self.assertEqual(fmt, "flac")

    def test_magic_bytes_are_used_when_metadata_is_missing(self) -> None:
        fmt = _select_audio_format({}, "https://example.com/download", b"fLaC\x00\x00", "")

        self.assertEqual(fmt, "flac")

    def test_fallback_format_is_used_last(self) -> None:
        fmt = _select_audio_format({}, "https://example.com/download", b"", "aac")

        self.assertEqual(fmt, "aac")

    def test_magic_bytes_beat_content_disposition(self) -> None:
        """Magic bytes detection must take priority over Content-Disposition."""
        fmt = _select_audio_format(
            {"Content-Disposition": 'attachment; filename="track.php"',
             "Content-Type": "application/octet-stream"},
            "https://example.com/download.php",
            b"ID3",
            "mp3",
        )
        self.assertEqual(fmt, "mp3")


class TestSearchItemMapping(unittest.TestCase):
    def test_search_item_becomes_unresolved_song(self) -> None:
        """Search only returns ids, so the address is resolved later."""
        song = _song_from_search_item(
            {"type": "qq", "id": "0039MnYb0qxYhV", "name": "晴天",
             "artist": "周杰伦", "album": "叶惠美"},
            "qq",
        )

        self.assertIsNotNone(song)
        self.assertEqual(song.title, "晴天")
        self.assertEqual(song.artist, "周杰伦")
        self.assertEqual(song.album, "叶惠美")
        self.assertEqual(song.remote_ref, "qq:0039MnYb0qxYhV")
        self.assertEqual(song.file_path, "")

    def test_artist_list_is_joined(self) -> None:
        song = _song_from_search_item(
            {"type": "netease", "id": 4875127, "name": "x",
             "artist": ["成龙", "金喜善"]},
            "netease",
        )

        self.assertIsNotNone(song)
        self.assertEqual(song.artist, "成龙/金喜善")

    def test_item_without_id_is_skipped(self) -> None:
        self.assertIsNone(_song_from_search_item({"name": "x"}, "qq"))

    def test_remote_ref_round_trip_uses_api_type_code(self) -> None:
        self.assertEqual(remote_ref("netease", "4875127"), "wy:4875127")
        self.assertEqual(_split_remote_ref("wy:4875127"), ("wy", "4875127"))


class TestApiKeyHandling(unittest.TestCase):
    def test_env_var_overrides_config_value(self) -> None:
        with mock.patch.dict(os.environ, {API_KEY_ENV: "  from-env  "}):
            self.assertEqual(get_api_key(), "from-env")

    def test_missing_key_fails_before_any_request(self) -> None:
        with mock.patch.dict(os.environ, {API_KEY_ENV: ""}), \
                mock.patch.object(music_provider.cfg, "get", return_value=""):
            with self.assertRaises(_SourceError) as ctx:
                _api_get("search", name="x")

        self.assertEqual(ctx.exception.category, "config")
        self.assertIn("API KEY", ctx.exception.detail)

    def test_redact_strips_key_from_message(self) -> None:
        self.assertEqual(_redact("GET /api?key=abc123&x=1 failed", "abc123"),
                         "GET /api?key=***&x=1 failed")


if __name__ == "__main__":
    unittest.main()
