"""
SettingsDialog – unified settings window for LunaPlayer.

Settings are persisted to ``~/.lunaplayer/config.json`` via
:mod:`app.services.config` and applied immediately on "OK".
"""

from __future__ import annotations

from typing import Optional

from PySide6.QtCore import Qt, QUrl, Slot
from PySide6.QtGui import QColor, QDesktopServices
from PySide6.QtWidgets import (
    QColorDialog,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QLineEdit,
    QPushButton,
    QSlider,
    QSpinBox,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from app.models.song import PlayMode
from app.paths import default_download_dir
from app.services.music_provider import API_KEY_SETTING
import app.services.config as cfg

# ---------------------------------------------------------------------------
# Setting keys (single source of truth)
# ---------------------------------------------------------------------------

KEY_DOWNLOAD_DIR = "download_dir"
KEY_DOWNLOAD_LYRICS = "download_lyrics"
KEY_LYRICS_FONT_SIZE = "lyrics_font_size"
KEY_LYRICS_OPACITY = "lyrics_opacity"
KEY_LYRICS_TEXT_COLOR = "lyrics_text_color"
KEY_DEFAULT_PLAY_MODE = "default_play_mode"
KEY_VOLUME = "volume"
KEY_CLOSE_TO_TRAY = "close_to_tray"

_DEFAULT_DOWNLOAD_DIR = str(default_download_dir())
_DEFAULT_DOWNLOAD_LYRICS = True
_DEFAULT_FONT_SIZE = 22
_DEFAULT_LYRICS_OPACITY = 40
_DEFAULT_LYRICS_TEXT_COLOR = "#EFF3FF"
_DEFAULT_VOLUME = 80


# ---------------------------------------------------------------------------
# Settings data container
# ---------------------------------------------------------------------------

class Settings:
    """Immutable snapshot of all settings values."""

    def __init__(
        self,
        download_dir: str = _DEFAULT_DOWNLOAD_DIR,
        download_lyrics: bool = _DEFAULT_DOWNLOAD_LYRICS,
        lyrics_font_size: int = _DEFAULT_FONT_SIZE,
        lyrics_opacity: int = _DEFAULT_LYRICS_OPACITY,
        lyrics_text_color: str = _DEFAULT_LYRICS_TEXT_COLOR,
        default_play_mode: PlayMode = PlayMode.SEQUENTIAL,
        volume: int = _DEFAULT_VOLUME,
        close_to_tray: bool = True,
        myhkw_api_key: str = "",
    ) -> None:
        self.download_dir = download_dir
        self.download_lyrics = download_lyrics
        self.lyrics_font_size = lyrics_font_size
        self.lyrics_opacity = lyrics_opacity
        self.lyrics_text_color = lyrics_text_color
        self.default_play_mode = default_play_mode
        self.volume = volume
        self.close_to_tray = close_to_tray
        self.myhkw_api_key = myhkw_api_key

    @classmethod
    def load(cls) -> Settings:
        """Load current settings from the config file."""
        return cls(
            download_dir=cfg.get(KEY_DOWNLOAD_DIR, _DEFAULT_DOWNLOAD_DIR),
            download_lyrics=cfg.get(KEY_DOWNLOAD_LYRICS, _DEFAULT_DOWNLOAD_LYRICS),
            lyrics_font_size=cfg.get(KEY_LYRICS_FONT_SIZE, _DEFAULT_FONT_SIZE),
            lyrics_opacity=cfg.get(KEY_LYRICS_OPACITY, _DEFAULT_LYRICS_OPACITY),
            lyrics_text_color=cfg.get(KEY_LYRICS_TEXT_COLOR, _DEFAULT_LYRICS_TEXT_COLOR),
            default_play_mode=PlayMode(cfg.get(KEY_DEFAULT_PLAY_MODE, PlayMode.SEQUENTIAL)),
            volume=cfg.get(KEY_VOLUME, _DEFAULT_VOLUME),
            close_to_tray=cfg.get(KEY_CLOSE_TO_TRAY, True),
            myhkw_api_key=cfg.get(API_KEY_SETTING, ""),
        )

    def save(self) -> None:
        """Persist all settings to the config file."""
        cfg.set(KEY_DOWNLOAD_DIR, self.download_dir)
        cfg.set(KEY_DOWNLOAD_LYRICS, self.download_lyrics)
        cfg.set(KEY_LYRICS_FONT_SIZE, self.lyrics_font_size)
        cfg.set(KEY_LYRICS_OPACITY, self.lyrics_opacity)
        cfg.set(KEY_LYRICS_TEXT_COLOR, self.lyrics_text_color)
        cfg.set(KEY_DEFAULT_PLAY_MODE, int(self.default_play_mode))
        cfg.set(KEY_VOLUME, self.volume)
        cfg.set(KEY_CLOSE_TO_TRAY, self.close_to_tray)
        cfg.set(API_KEY_SETTING, self.myhkw_api_key)


# ===================================================================
# SettingsDialog
# ===================================================================

class SettingsDialog(QDialog):
    """Modal settings window.

    Returns a :class:`Settings` instance via :meth:`settings` if the user
    pressed OK, or ``None`` if cancelled.
    """

    def __init__(self, current: Settings, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("设置")
        self.resize(720, 600)
        self.setMinimumWidth(640)
        self.setMinimumHeight(460)

        self._result: Optional[Settings] = None

        # ---- Build UI ----
        layout = QVBoxLayout(self)
        body_layout = QHBoxLayout()
        body_layout.setSpacing(16)
        layout.addLayout(body_layout, 1)

        self._section_list = QListWidget()
        self._section_list.setObjectName("settingsNav")
        self._section_list.setFixedWidth(170)
        self._section_list.setSpacing(4)
        body_layout.addWidget(self._section_list)

        self._section_stack = QStackedWidget()
        body_layout.addWidget(self._section_stack, 1)

        self._build_playback_page(current)
        self._build_online_download_page(current)
        self._build_interface_page(current)
        self._build_behavior_page(current)

        self._section_list.currentRowChanged.connect(self._section_stack.setCurrentIndex)
        self._section_list.setCurrentRow(0)

        # -- Buttons --
        buttons = QDialogButtonBox(
            QDialogButtonBox.Ok | QDialogButtonBox.Cancel,
        )
        buttons.accepted.connect(self._on_accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def settings(self) -> Optional[Settings]:
        """Return the settings snapshot if the dialog was accepted."""
        return self._result

    def _add_section(self, title: str, subtitle: str, page: QWidget) -> None:
        """Register one visible settings section."""
        item = QListWidgetItem(title)
        item.setToolTip(subtitle)
        self._section_list.addItem(item)
        self._section_stack.addWidget(page)

    def _create_section_page(self, title: str, subtitle: str="") -> tuple[QWidget, QVBoxLayout]:
        """Create a section page with a consistent title block."""
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)

        title_label = QLabel(title)
        title_label.setObjectName("settingsSectionTitle")
        layout.addWidget(title_label)

        # subtitle_label = QLabel(subtitle)
        # subtitle_label.setObjectName("settingsSectionSubtitle")
        # subtitle_label.setWordWrap(True)
        # layout.addWidget(subtitle_label)

        return page, layout

    def _build_playback_page(self, current: Settings) -> None:
        """Build the playback defaults section."""
        page, layout = self._create_section_page(
            "播放"
            # "设置默认播放行为，将覆盖现有设置。",
        )

        play_group = QGroupBox("播放默认值（将覆盖现有设置）")
        play_form = QFormLayout(play_group)

        self._play_mode_combo = QComboBox()
        self._play_mode_combo.addItem("顺序播放", PlayMode.SEQUENTIAL)
        self._play_mode_combo.addItem("列表循环", PlayMode.LOOP)
        self._play_mode_combo.addItem("单曲循环", PlayMode.SINGLE_LOOP)
        idx = self._play_mode_combo.findData(current.default_play_mode)
        if idx >= 0:
            self._play_mode_combo.setCurrentIndex(idx)
        play_form.addRow("默认播放模式:", self._play_mode_combo)

        self._volume_spin = QSpinBox()
        self._volume_spin.setRange(0, 100)
        self._volume_spin.setSuffix("%")
        self._volume_spin.setValue(current.volume)
        play_form.addRow("默认音量:", self._volume_spin)

        layout.addWidget(play_group)
        layout.addStretch(1)
        self._add_section("播放", "默认播放方式和音量", page)

    def _build_online_download_page(self, current: Settings) -> None:
        """Build the online music API + download section.

        The API key and the download location belong together: searching,
        playing and saving online songs all depend on the same provider.
        """
        page, layout = self._create_section_page("在线音乐与下载")

        api_group = QGroupBox("音乐 API 设置")
        api_layout = QVBoxLayout(api_group)

        key_form = QFormLayout()
        self._api_key_edit = QLineEdit(current.myhkw_api_key)
        self._api_key_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self._api_key_edit.setPlaceholderText("粘贴 API KEY，例如 5e47b…")
        key_form.addRow("API KEY:", self._api_key_edit)
        api_layout.addLayout(key_form)

        # hint = QLabel(
        #     "密钥只写入本机的配置文件，不会随程序分发或被提交到仓库；"
        #     "也可以设置环境变量 MYHKW_API_KEY 覆盖此处的值。"
        # )
        # hint.setWordWrap(True)
        # hint.setStyleSheet("color: #83909E; font-size: 12px;")
        # api_layout.addWidget(hint)

        site_btn = QPushButton("打开 myhkw.cn 查看/购买密钥")
        site_btn.clicked.connect(self._open_api_site)
        api_layout.addWidget(site_btn, 0, Qt.AlignmentFlag.AlignLeft)

        disclaimer = QLabel(
            "说明：在线音乐功能通过第三方付费接口myhkw.cn实现，"
            "本项目只用其实现在线搜索与下载等功能，<b>与其无任何关联</b>，也不随程序提供任何 API KEY。<br>"
            "密钥由使用者自行申请、自行保管并承担其费用；搜索到的音频、歌词、封面等内容"
            "版权归原平台及权利人所有，请遵守接口服务条款、平台规则与当地法律法规。<br>"
            "接口的可用性、稳定性与数据准确性由第三方决定，本项目不作任何担保。"
        )
        disclaimer.setObjectName("settingsDisclaimer")
        disclaimer.setWordWrap(True)
        disclaimer.setStyleSheet("color: #7F8C9A; font-size: 11px;")
        api_layout.addWidget(disclaimer)

        layout.addWidget(api_group)

        dl_group = QGroupBox("下载目录")
        dl_layout = QHBoxLayout(dl_group)

        self._dl_path = QLineEdit(current.download_dir)
        self._dl_path.setReadOnly(True)
        dl_layout.addWidget(self._dl_path)

        dl_browse = QPushButton("浏览…")
        dl_browse.clicked.connect(self._on_browse_download_dir)
        dl_layout.addWidget(dl_browse)

        layout.addWidget(dl_group)

        lrc_group = QGroupBox("下载选项")
        lrc_layout = QVBoxLayout(lrc_group)
        self._dl_lyrics_cb = QCheckBox("下载歌曲时同时下载歌词 (.lrc)")
        self._dl_lyrics_cb.setChecked(current.download_lyrics)
        lrc_layout.addWidget(self._dl_lyrics_cb)
        layout.addWidget(lrc_group)

        layout.addStretch(1)
        self._add_section("在线音乐与下载", "接口密钥、下载目录与歌词", page)

    @Slot()
    def _open_api_site(self) -> None:
        """Open the API provider's site in the browser."""
        QDesktopServices.openUrl(QUrl("https://s.myhkw.cn/"))

    def _build_interface_page(self, current: Settings) -> None:
        """Build the interface-related section."""
        page, layout = self._create_section_page(
            "界面"
            # "控制界面观感相关的选项。当前保留桌面歌词字体设置，后续可扩展主题与密度配置。",
        )

        lrc_group = QGroupBox("桌面歌词")
        lrc_form = QFormLayout(lrc_group)

        self._font_size_spin = QSpinBox()
        self._font_size_spin.setRange(12, 48)
        self._font_size_spin.setSuffix(" px")
        self._font_size_spin.setValue(current.lyrics_font_size)
        lrc_form.addRow("字体大小:", self._font_size_spin)

        self._opacity_slider = QSlider(Qt.Horizontal)
        self._opacity_slider.setRange(0, 80)
        self._opacity_slider.setValue(current.lyrics_opacity)
        self._opacity_slider.setTickInterval(5)
        self._opacity_slider.valueChanged.connect(self._update_opacity_label)

        self._opacity_value_label = QLabel(f"{current.lyrics_opacity}%")
        opacity_row = QWidget()
        opacity_row_layout = QHBoxLayout(opacity_row)
        opacity_row_layout.setContentsMargins(0, 0, 0, 0)
        opacity_row_layout.addWidget(self._opacity_slider)
        opacity_row_layout.addWidget(self._opacity_value_label)
        lrc_form.addRow("透明度:", opacity_row)

        self._color_button = QPushButton()
        self._lyrics_color_hex = current.lyrics_text_color
        self._color_button.clicked.connect(self._pick_lyrics_color)
        self._update_color_button_style()
        lrc_form.addRow("歌词颜色:", self._color_button)

        layout.addWidget(lrc_group)

        # preview_group = QGroupBox("界面说明")
        # preview_layout = QVBoxLayout(preview_group)
        # preview_text = QLabel("当前界面采用深色桌面工作台布局，后续可在这里扩展主题、列表密度和封面显示策略。")
        # preview_text.setWordWrap(True)
        # preview_layout.addWidget(preview_text)
        # layout.addWidget(preview_group)

        layout.addStretch(1)
        self._add_section("界面", "界面与歌词显示", page)

    @Slot(int)
    def _update_opacity_label(self, value: int) -> None:
        """Update the opacity label when the slider moves."""
        self._opacity_value_label.setText(f"{value}%")

    @Slot()
    def _pick_lyrics_color(self) -> None:
        """Open a color picker for lyrics text color."""
        color = QColorDialog.getColor(QColor(self._lyrics_color_hex), self, "选择歌词颜色")
        if color.isValid():
            self._lyrics_color_hex = color.name()
            self._update_color_button_style()

    def _update_color_button_style(self) -> None:
        """Update the color chooser button to reflect the selected color."""
        self._color_button.setText(self._lyrics_color_hex)
        self._color_button.setStyleSheet(
            f"background-color: {self._lyrics_color_hex}; color: #000000; border: 1px solid #999; padding: 6px;"
        )

    def _build_behavior_page(self, current: Settings) -> None:
        """Build the behavior section."""
        page, layout = self._create_section_page(
            "行为"
            # "控制窗口和托盘的交互方式。",
        )

        beh_group = QGroupBox("应用行为")
        beh_layout = QVBoxLayout(beh_group)

        self._tray_cb = QCheckBox("关闭窗口时最小化到系统托盘")
        self._tray_cb.setChecked(current.close_to_tray)
        beh_layout.addWidget(self._tray_cb)

        layout.addWidget(beh_group)
        layout.addStretch(1)
        self._add_section("行为", "窗口与托盘行为", page)

    # ------------------------------------------------------------------
    # Internal slots
    # ------------------------------------------------------------------

    @Slot()
    def _on_browse_download_dir(self) -> None:
        """Open a directory picker to change the download location."""
        new_dir = QFileDialog.getExistingDirectory(
            self, "选择下载目录", self._dl_path.text(),
        )
        if new_dir:
            self._dl_path.setText(new_dir)

    @Slot()
    def _on_accept(self) -> None:
        """Collect all values, persist, and close."""
        self._result = Settings(
            download_dir=self._dl_path.text(),
            download_lyrics=self._dl_lyrics_cb.isChecked(),
            lyrics_font_size=self._font_size_spin.value(),
            lyrics_opacity=self._opacity_slider.value(),
            lyrics_text_color=self._lyrics_color_hex,
            default_play_mode=self._play_mode_combo.currentData(),
            volume=self._volume_spin.value(),
            close_to_tray=self._tray_cb.isChecked(),
            myhkw_api_key=self._api_key_edit.text().strip(),
        )
        self._result.save()
        self.accept()
