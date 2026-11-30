"""Unit tests for SearchPanel result management."""

from __future__ import annotations

import unittest

from PySide6.QtCore import QEvent

from app.models.song import Song
from app.ui.widgets.search_panel import SearchPanel
from tests.test_base import SignalCapture, ensure_qapp


class TestSearchPanel(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._app = ensure_qapp()

    def test_clear_results_button_resets_result_state(self) -> None:
        panel = SearchPanel()
        songs = [
            Song(title="One", artist="Artist", duration=10, file_path="https://example.com/1.mp3"),
            Song(title="Two", artist="Artist", duration=12, file_path="https://example.com/2.mp3"),
        ]

        panel.display_results(songs)

        self.assertEqual(panel._results_list.count(), 2)
        self.assertTrue(panel._clear_btn.isEnabled())

        panel._clear_btn.click()

        self.assertEqual(panel._results, [])
        self.assertEqual(panel._results_list.count(), 0)
        self.assertEqual(panel._status_label.text(), "输入关键词，按回车搜索")
        self.assertFalse(panel._add_btn.isEnabled())
        self.assertFalse(panel._download_btn.isEnabled())
        self.assertFalse(panel._clear_btn.isEnabled())

    def test_download_button_tooltip_uses_current_download_dir(self) -> None:
        panel = SearchPanel()

        panel.set_download_dir("D:/Music/Downloads")
        self.assertEqual(panel._download_btn.toolTip(), "将下载到 D:/Music/Downloads")

        panel._download_dir = "E:/Changed"
        panel.eventFilter(panel._download_btn, QEvent(QEvent.Type.Enter))

        self.assertEqual(panel._download_btn.toolTip(), "将下载到 E:/Changed")

    def test_search_button_always_requests_first_page(self) -> None:
        """Regression: ``clicked`` passes its checked flag, which used to be
        forwarded as the page number and produced ``page=0`` (HTTP 500)."""

        class _RecordingProvider:
            def __init__(self) -> None:
                self.calls: list[tuple[str, int]] = []

            def search(self, keyword: str, page: int = 1, source: str = "netease") -> None:
                self.calls.append((keyword, page))

        panel = SearchPanel()
        provider = _RecordingProvider()
        panel.set_search_provider(provider)
        panel._search_input.setText("晴天")

        panel._search_btn.click()

        self.assertEqual(provider.calls, [("晴天", 1)])

    def test_display_results_emits_count_and_selection_signals(self) -> None:
        panel = SearchPanel()
        songs = [
            Song(title="One", artist="Artist", duration=10, file_path="https://example.com/1.mp3"),
            Song(title="Two", artist="Artist", duration=12, file_path="https://example.com/2.mp3"),
        ]

        with SignalCapture(panel.results_changed) as count_capture, SignalCapture(panel.selection_changed) as selection_capture:
            panel.display_results(songs)

        self.assertEqual(count_capture[0][0], 2)
        self.assertEqual(selection_capture[-1][0].title, "One")


if __name__ == "__main__":
    unittest.main()
