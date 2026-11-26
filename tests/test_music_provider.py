"""Unit tests for online music provider helpers."""

from __future__ import annotations

import unittest

from app.services.music_provider import (
    AUTO_SITE,
    SOURCES,
    _build_song,
    _select_audio_format,
    candidate_sources,
)

_BASE = "https://m.imfang.net/"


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

    def test_build_song_leaves_format_empty(self) -> None:
        """Format is not determined at search time; it is detected at
        download/play time from the actual file content."""
        song = _build_song({
            "name": "Example",
            "artist": "Artist",
            "url": "api.php?get=url&id=1",
            "format": "flac",
        }, _BASE)

        self.assertIsNotNone(song)
        self.assertEqual(song.file_format, "")

    def test_relative_url_is_resolved_against_source(self) -> None:
        """A relative 'url' must be joined with the mirror that returned it."""
        song = _build_song({"name": "Test", "url": "api.php?get=url&id=xxx"}, _BASE)

        self.assertIsNotNone(song)
        self.assertEqual(song.file_path, "https://m.imfang.net/api.php?get=url&id=xxx")

    def test_maicong_fields_are_understood(self) -> None:
        """Mirrors of the same API use title/author/pic instead of name/artist."""
        song = _build_song({
            "title": "晴天",
            "author": "周杰伦",
            "url": "http://music.163.com/song/media/outer/url?id=1.mp3",
            "lrc": "[00:01.00]歌词",
        }, _BASE)

        self.assertIsNotNone(song)
        self.assertEqual(song.title, "晴天")
        self.assertEqual(song.artist, "周杰伦")
        self.assertEqual(song.lyrics_text, "[00:01.00]歌词")
        self.assertEqual(song.lrc_url, "")

    def test_build_song_captures_absolute_lrc_url(self) -> None:
        """A URL-shaped 'lrc' field is stored as an absolute URL."""
        song = _build_song({
            "name": "Example",
            "artist": "Artist",
            "url": "api.php?get=url&id=1",
            "lrc": "api.php?get=lrc&id=1",
        }, _BASE)

        self.assertIsNotNone(song)
        self.assertEqual(song.lrc_url, "https://m.imfang.net/api.php?get=lrc&id=1")
        self.assertEqual(song.lyrics_text, "")

    def test_build_song_lrc_url_stays_empty_when_missing(self) -> None:
        """Songs without a lyrics field must default to empty lyrics fields."""
        song = _build_song({
            "name": "Example",
            "artist": "Artist",
            "url": "api.php?get=url&id=1",
        }, _BASE)

        self.assertIsNotNone(song)
        self.assertEqual(song.lrc_url, "")
        self.assertEqual(song.lyrics_text, "")

    def test_build_song_skips_entry_without_title(self) -> None:
        self.assertIsNone(_build_song({"artist": "Artist", "url": "x.mp3"}, _BASE))


class TestMusicProviderSources(unittest.TestCase):
    def test_auto_mode_offers_every_mirror_supporting_the_platform(self) -> None:
        candidates = candidate_sources("netease", AUTO_SITE)

        self.assertEqual([source.id for source in candidates], [s.id for s in SOURCES])

    def test_selected_mirror_is_tried_first(self) -> None:
        candidates = candidate_sources("netease", "iqwq")

        self.assertEqual(candidates[0].id, "iqwq")
        self.assertIn("imfang", [source.id for source in candidates])

    def test_mirrors_without_platform_support_are_skipped(self) -> None:
        candidates = candidate_sources("qq", AUTO_SITE)

        self.assertEqual([source.id for source in candidates], ["imfang"])

    def test_selected_mirror_without_support_falls_back(self) -> None:
        candidates = candidate_sources("qq", "iqwq")

        self.assertEqual([source.id for source in candidates], ["imfang"])

    def test_unknown_platform_falls_back_to_all_mirrors(self) -> None:
        candidates = candidate_sources("kugou", AUTO_SITE)

        self.assertEqual([source.id for source in candidates], [s.id for s in SOURCES])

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


if __name__ == "__main__":
    unittest.main()
