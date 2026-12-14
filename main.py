import ctypes
import json
import os
import shutil
import sys
import tempfile
import threading
import time
import webbrowser
from typing import List, Optional, Tuple

from i18n import tr, set_language, get_language, get_language_meta, list_languages, is_rtl

from PySide6.QtCore import (
    QByteArray,
    QEasingCurve,
    QEvent,
    QPoint,
    QPointF,
    QPropertyAnimation,
    QRect,
    QRectF,
    QSize,
    Qt,
    QTimer,
    Property,
    Signal,
    QObject,
)
from PySide6.QtGui import (
    QBrush,
    QColor,
    QFont,
    QFontDatabase,
    QFontMetricsF,
    QIcon,
    QLinearGradient,
    QPainter,
    QPen,
    QPixmap,
    QRadialGradient,
)
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QCheckBox,
    QDialog,
    QFileDialog,
    QFrame,
    QGraphicsDropShadowEffect,
    QGraphicsOpacityEffect,
    QGridLayout,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from flash_engine import (
    COMMON_DELETABLE_LOGICAL_PARTITIONS,
    COMMON_PARTITIONS,
    ExtraOverride,
    FlashPlanOptions,
    RomPartitionItem,
    auto_free_logical_space,
    detect_rom_script,
    execute_parsed_script,
    execute_rom_flash,
    guess_partition_from_filename,
    index_rom_folder,
    is_known_partition_filename,
    merge_rom_items_with_overrides,
    parse_rom_script,
    plan_rom_flash_steps,
)
import driver_check
import log_grabber
from payload_dumper import (
    ZipPartitionEntry,
    extract_full_rom_zip,
    extract_selected_partitions,
    inspect_rom_archive,
)
from pt_bridge import (
    adb_copy,
    adb_delete,
    adb_has_device,
    adb_list_dir,
    adb_mkdir,
    adb_move,
    adb_pull_file,
    adb_push_file,
    adb_rename,
    adb_shell_checked,
    adb_sideload_zip,
    detect_connected_device,
    fastboot_command,
    fastboot_flash_file,
    fastboot_getvars,
    fastboot_has_device,
    run_tool,
)
from usb_transport import (
    DeviceInfo,
    DeviceMode,
    find_android_usb_interface,
)


def resource_path(rel_path: str) -> str:
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, rel_path)


def format_bytes(n: int) -> str:
    if n >= 1024 * 1024 * 1024:
        return f"{n / (1024 * 1024 * 1024):.2f} GB"
    if n >= 1024 * 1024:
        return f"{n / (1024 * 1024):.2f} MB"
    if n >= 1024:
        return f"{n / 1024:.2f} KB"
    return f"{n} B"


def enable_windows_dark_titlebar(hwnd: int):
    if sys.platform != "win32":
        return
    try:
        dwmapi = ctypes.windll.dwmapi
        val = ctypes.c_int(1)
        dwmapi.DwmSetWindowAttribute(hwnd, 20, ctypes.byref(val), ctypes.sizeof(val))
    except Exception:
        pass


def lock_windows_fullscreen_no_max_btn(hwnd: int):
    """Removes the middle maximize/snap button and disables split-screen resizing cleanly."""
    if sys.platform != "win32":
        return
    try:
        user32 = ctypes.windll.user32
        GWL_STYLE = -16
        WS_MAXIMIZEBOX = 0x00010000
        WS_THICKFRAME = 0x00040000
        get_wl = getattr(user32, "GetWindowLongPtrW", user32.GetWindowLongW)
        set_wl = getattr(user32, "SetWindowLongPtrW", user32.SetWindowLongW)
        style = get_wl(hwnd, GWL_STYLE)
        new_style = style & ~(WS_MAXIMIZEBOX | WS_THICKFRAME)
        if new_style != style:
            set_wl(hwnd, GWL_STYLE, new_style)
            user32.SetWindowPos(hwnd, 0, 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0004 | 0x0020)
    except Exception:
        pass


APP_FONT_FAMILY = "Nunito ExtraLight SemiBold"
APP_TITLE_FONT_FAMILY = "Nunito ExtraLight ExtraBold"


def load_app_fonts(app: QApplication):
    global APP_FONT_FAMILY, APP_TITLE_FONT_FAMILY
    loaded_semi = ""
    loaded_extra = ""
    for fn in ("nunito_semibold.ttf", "nunito_bold.ttf", "nunito_extrabold.ttf"):
        fp = resource_path(os.path.join("assets", fn))
        if os.path.exists(fp):
            fid = QFontDatabase.addApplicationFont(fp)
            for fam in QFontDatabase.applicationFontFamilies(fid):
                if "SemiBold" in fam and not loaded_semi:
                    loaded_semi = fam
                if "ExtraBold" in fam and not loaded_extra:
                    loaded_extra = fam
                if not loaded_semi:
                    loaded_semi = fam
    if loaded_semi:
        APP_FONT_FAMILY = loaded_semi
    if loaded_extra:
        APP_TITLE_FONT_FAMILY = loaded_extra
    f = QFont(APP_FONT_FAMILY, 10)
    f.setWeight(QFont.DemiBold)
    f.setHintingPreference(QFont.HintingPreference.PreferNoHinting)
    f.setStyleStrategy(QFont.StyleStrategy(QFont.PreferAntialias | QFont.PreferQuality))
    app.setFont(f)


ONEUI_STYLESHEET = """
*:focus {
    outline: none;
}
QMainWindow, QDialog {
    background-color: #020504;
    color: #F3F8F5;
}
QWidget {
    color: #F3F8F5;
    background-color: transparent;
    font-family: "Nunito ExtraLight SemiBold", "Nunito ExtraLight", "Nunito", sans-serif;
}
QScrollArea, QScrollArea > QWidget, QScrollArea > QWidget > QWidget, QWidget#ScrollContent {
    background-color: transparent;
    border: none;
}
QScrollBar:vertical {
    background: transparent;
    width: 7px;
    margin: 4px 1px 4px 1px;
}
QScrollBar::handle:vertical {
    background: #243830;
    border-radius: 3px;
    min-height: 28px;
}
QScrollBar::handle:vertical:hover {
    background: #365749;
}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical,
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {
    background: transparent;
    height: 0px;
}
QScrollBar:horizontal {
    background: transparent;
    height: 6px;
    margin: 1px 4px 1px 4px;
}
QScrollBar::handle:horizontal {
    background: #243830;
    border-radius: 3px;
    min-width: 28px;
}
QScrollBar::handle:horizontal:hover {
    background: #365749;
}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal,
QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal {
    background: transparent;
    width: 0px;
}
QFrame#OneUiCard, QFrame#OneUiCardAlt, QFrame#StatusCardGreen, QFrame#StatusCardCyan,
QFrame#StatusCardAmber, QFrame#StatusCardRed, QFrame#InnerTile, QFrame#DangerCard {
    background-color: transparent;
    border: none;
}
QPushButton {
    background-color: transparent;
    border: none;
    color: #E7F2EC;
    border-radius: 20px;
    min-height: 18px;
    padding: 9px 16px;
    font-weight: 700;
    font-size: 13px;
}
QPushButton:hover {
    background-color: #23332C;
    border: 1px solid #1ED484;
}
QPushButton:pressed {
    background-color: #12211B;
}
QPushButton:disabled {
    background-color: #0E1512;
    color: #54695F;
    border: 1px solid rgba(255, 255, 255, 10);
}
QPushButton#PillPrimary {
    background-color: #1ED484;
    color: #042218;
    border: none;
    border-radius: 22px;
    min-height: 22px;
    padding: 11px 22px;
    font-weight: 800;
    font-size: 14px;
}
QPushButton#PillPrimary:hover {
    background-color: #34E296;
}
QPushButton#PillPrimary:pressed {
    background-color: #16B972;
}
QPushButton#PillPrimary:disabled {
    background-color: #14362A;
    color: #5E8777;
}
QPushButton#PillCyan {
    background-color: #38BDF8;
    color: #041E2B;
    border: none;
    border-radius: 22px;
    min-height: 22px;
    padding: 11px 22px;
    font-weight: 800;
    font-size: 14px;
}
QPushButton#PillCyan:hover {
    background-color: #67D0FC;
}
QPushButton#PillDanger {
    background-color: #EF4444;
    color: #FFFFFF;
    border: none;
    border-radius: 22px;
    min-height: 22px;
    padding: 11px 20px;
    font-weight: 800;
    font-size: 13px;
}
QPushButton#PillDanger:hover {
    background-color: #F87171;
}
QPushButton#HeaderCircleBtn {
    background-color: #131B17;
    color: #8BD8B5;
    border: 1px solid rgba(255, 255, 255, 22);
    border-radius: 17px;
    min-width: 34px;
    max-width: 34px;
    min-height: 34px;
    max-height: 34px;
    padding: 0px;
    font-weight: 800;
    font-size: 15px;
}
QPushButton#HeaderCircleBtn:hover {
    background-color: #1C2B24;
    border-color: #1ED484;
}
QPushButton#InfoBtn {
    background-color: #222F28;
    color: #8BD8B5;
    border: 1px solid rgba(255, 255, 255, 28);
    border-radius: 14px;
    padding: 0px;
    min-width: 28px;
    max-width: 28px;
    min-height: 28px;
    max-height: 28px;
    font-weight: 800;
    font-size: 13px;
}
QPushButton#InfoBtn:hover {
    background-color: #2A3B32;
    border-color: #1ED484;
}
QPushButton#ChoiceBtn {
    background-color: #1B2520;
    color: #D6E6DE;
    border: 1px solid rgba(255, 255, 255, 20);
    border-radius: 18px;
    padding: 13px 16px;
    font-weight: 700;
    font-size: 13px;
}
QPushButton#ChoiceBtn:hover {
    background-color: #223029;
    border-color: rgba(30, 212, 132, 110);
}
QPushButton#ChoiceBtn[selected="true"] {
    background-color: #123022;
    color: #8BD8B5;
    border: 2px solid #1ED484;
}
QPushButton#ChoiceBtn[selected_danger="true"] {
    background-color: #261116;
    color: #FCA5A5;
    border: 2px solid #EF4444;
}
QPushButton#ChoiceBtn[selected_amber="true"] {
    background-color: #291E0B;
    color: #FCD34D;
    border: 2px solid #F59E0B;
}
QPushButton#NavRailBtn {
    background-color: #16201B;
    color: #9BB0A5;
    border: 1px solid rgba(255, 255, 255, 16);
    border-radius: 20px;
    padding: 13px 16px;
    text-align: left;
    font-weight: 800;
    font-size: 15px;
}
QPushButton#NavRailBtn:hover {
    background-color: #1F2D27;
    color: #F2F7F4;
    border-color: rgba(30, 212, 132, 95);
}
QPushButton#NavRailBtn[active="true"] {
    background-color: #1ED484;
    color: #042218;
    border: none;
}
QPushButton#NavRailBtn:disabled {
    background-color: #0F1713;
    color: #4D6257;
    border-color: rgba(255, 255, 255, 8);
}
QPushButton#NavRailBtnCyan {
    background-color: #132129;
    color: #9BB0A5;
    border: 1px solid rgba(56, 189, 248, 28);
    border-radius: 20px;
    padding: 13px 16px;
    text-align: left;
    font-weight: 800;
    font-size: 15px;
}
QPushButton#NavRailBtnCyan:hover {
    background-color: #1A2E3A;
    color: #F2F7F4;
    border-color: rgba(56, 189, 248, 105);
}
QPushButton#NavRailBtnCyan[active="true"] {
    background-color: #38BDF8;
    color: #041E2B;
    border: none;
}
QPushButton#NavRailBtnCyan:disabled {
    background-color: #0F1713;
    color: #4D6257;
    border-color: rgba(255, 255, 255, 8);
}
QLineEdit {
    background-color: #0B120F;
    color: #F2F7F4;
    border: 1px solid #23362E;
    border-radius: 16px;
    padding: 11px 15px;
    font-size: 13px;
    font-weight: 600;
}
QLineEdit:focus {
    border-color: #1ED484;
}
QProgressBar {
    background-color: #223129;
    border: none;
    border-radius: 7px;
    height: 12px;
    text-align: center;
    color: transparent;
}
QProgressBar::chunk {
    background-color: #1ED484;
    border-radius: 7px;
}
QProgressBar[failed="true"]::chunk {
    background-color: #EF4444;
    border-radius: 7px;
}
QPlainTextEdit#LogConsole {
    background-color: #090F0C;
    color: #7CE8B7;
    border: 1px solid #222F28;
    border-radius: 18px;
    font-family: "Cascadia Mono", "Consolas", monospace;
    font-size: 12px;
    padding: 10px;
}
QListWidget {
    background-color: #090F0C;
    border: 1px solid #1F3029;
    border-radius: 20px;
    padding: 8px;
    outline: none;
}
QListWidget::item {
    padding: 10px 14px;
    margin: 2px 0px;
    border-radius: 14px;
    border: 1px solid transparent;
    color: #E7F2EC;
}
QListWidget::item:hover {
    background-color: #1D2B24;
    border: 1px solid rgba(30, 212, 132, 105);
    color: #F2F7F4;
}
QListWidget::item:selected {
    background-color: #123022;
    border: 1.5px solid #1ED484;
    color: #7CE8B7;
}
QListWidget::item:selected:hover {
    background-color: #163B2A;
    border: 1.5px solid #34E296;
}
QCheckBox {
    spacing: 8px;
    font-weight: 700;
    color: #D6E6DE;
}
QCheckBox::indicator {
    width: 18px;
    height: 18px;
    border-radius: 6px;
    border: 1px solid #2D473D;
    background-color: #1B2520;
}
QCheckBox::indicator:checked {
    background-color: #1ED484;
    border-color: #1ED484;
}
QListWidget::indicator {
    width: 18px;
    height: 18px;
    border-radius: 6px;
    border: 1.5px solid #2D473D;
    background-color: #151E19;
}
QListWidget::indicator:hover {
    border-color: #1ED484;
    background-color: #1C2B24;
}
QListWidget::indicator:checked {
    background-color: #1ED484;
    border-color: #1ED484;
}
QPushButton#SmallChipBtn {
    background-color: #1B2520;
    color: #C7DCD0;
    border: 1px solid rgba(255, 255, 255, 18);
    border-radius: 14px;
    padding: 6px 13px;
    font-weight: 700;
    font-size: 11px;
}
QPushButton#SmallChipBtn:hover {
    background-color: #21342B;
    color: #F2F7F4;
    border: 1.5px solid #1ED484;
}
QPushButton#SmallChipBtn[selected="true"] {
    background-color: #1ED484;
    color: #042218;
    border: none;
    font-weight: 800;
}
QPushButton#SmallChipBtn[selected="true"]:hover {
    background-color: #34E296;
}
QPushButton#WizStepChip {
    background-color: #16201B;
    color: #7E9A8B;
    border: 1px solid rgba(255, 255, 255, 16);
    border-radius: 14px;
    padding: 7px 10px;
    font-weight: 700;
    font-size: 11px;
}
QPushButton#WizStepChip:hover {
    background-color: #1E2E26;
    color: #F2F7F4;
    border: 1.5px solid #1ED484;
}
QPushButton#WizStepChip[state="done"] {
    background-color: #132C20;
    color: #7CE8B7;
    border: 1px solid rgba(30, 212, 132, 85);
    font-weight: 800;
}
QPushButton#WizStepChip[state="done"]:hover {
    background-color: #183829;
    border: 1.5px solid #1ED484;
}
QPushButton#WizStepChip[state="current"] {
    background-color: #1ED484;
    color: #042218;
    border: none;
    font-weight: 800;
}
QPushButton#PartTileBtn {
    background-color: #17211C;
    color: #E5F2EB;
    border: 1px solid rgba(255, 255, 255, 16);
    border-radius: 14px;
    padding: 9px 10px;
    font-weight: 700;
    font-size: 12px;
    text-align: center;
}
QPushButton#PartTileBtn:hover {
    background-color: #1E3228;
    color: #FFFFFF;
    border: 1.5px solid #1ED484;
}
QPushButton#PartTileBtn[selected="true"] {
    background-color: #1ED484;
    color: #042218;
    border: none;
    font-weight: 800;
}
QPushButton#PartTileBtn[selected="true"]:hover {
    background-color: #34E296;
}
QScrollArea#PartScroll {
    background-color: #090F0C;
    border: 1px solid #1F3029;
    border-radius: 20px;
}
QWidget#PartGridHost {
    background: transparent;
}
QPushButton#RomFilesBtn {
    background-color: #16201B;
    color: #8CA398;
    border: 1px solid rgba(255, 255, 255, 18);
    border-radius: 16px;
    padding: 8px 14px;
    font-weight: 800;
    font-size: 12px;
}
QPushButton#RomFilesBtn[ready="true"] {
    background-color: #1ED484;
    color: #042218;
    border: none;
}
QPushButton#RomFilesBtn[ready="true"]:hover {
    background-color: #34E296;
}
"""


class LeafLogoWidget(QWidget):
    """High-DPI crisp Swirling Leaves emblem with Android-matching emerald halo."""
    def __init__(self, size_px: int = 50, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self._size = size_px
        self.setFixedSize(size_px, size_px)
        emb_path = resource_path(os.path.join("assets", "leaf_emblem.png"))
        if not os.path.exists(emb_path):
            emb_path = resource_path(os.path.join("assets", "icon.png"))
        self._pixmap = None
        if os.path.exists(emb_path):
            raw = QPixmap(emb_path)
            dpr = 2
            scaled = raw.scaled(
                int((size_px - 6) * dpr),
                int((size_px - 6) * dpr),
                Qt.KeepAspectRatio,
                Qt.SmoothTransformation,
            )
            scaled.setDevicePixelRatio(dpr)
            self._pixmap = scaled

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        cx, cy = self.width() / 2.0, self.height() / 2.0
        halo = QRadialGradient(QPointF(cx, cy), self.width() * 0.56)
        halo.setColorAt(0.0, QColor(30, 212, 132, 95))
        halo.setColorAt(0.55, QColor(25, 169, 116, 42))
        halo.setColorAt(1.0, QColor(25, 169, 116, 0))
        p.setBrush(QBrush(halo))
        p.setPen(Qt.NoPen)
        p.drawEllipse(self.rect())
        if self._pixmap is not None:
            pw = self._pixmap.width() / self._pixmap.devicePixelRatio()
            ph = self._pixmap.height() / self._pixmap.devicePixelRatio()
            p.drawPixmap(QPointF(cx - pw / 2.0, cy - ph / 2.0), self._pixmap)


class PillProgressBar(QWidget):
    """Smooth anti-aliased stadium-pill progress bar (never renders rectangular corners)."""
    def __init__(self, height_px: int = 10, fill_color: str = "#1ED484", parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self._value = 0.0
        self._target = 0.0
        self._failed = False
        self._fill_color = QColor("#1ED484") if fill_color == "#1ED484" else QColor(fill_color)
        self._failed_color = QColor("#EF4444")
        self._track_color = QColor("#223129")
        self.setFixedHeight(height_px)
        self._anim = QPropertyAnimation(self, b"displayValue", self)
        self._anim.setDuration(110)
        self._anim.setEasingCurve(QEasingCurve.OutCubic)

    def _get_display_val(self) -> float:
        return self._value

    def _set_display_val(self, val: float):
        self._value = max(0.0, min(100.0, float(val)))
        self.update()

    displayValue = Property(float, _get_display_val, _set_display_val)

    def setValue(self, val: int):
        v = max(0.0, min(100.0, float(val)))
        if abs(v - self._target) < 0.01:
            return
        self._target = v
        if v == 0.0 or not self.isVisible() or abs(v - self._value) <= 2.5:
            self._anim.stop()
            self._value = v
            self.update()
        else:
            self._anim.stop()
            self._anim.setStartValue(self._value)
            self._anim.setEndValue(v)
            self._anim.start()

    def setFailed(self, failed: bool):
        self._failed = failed
        self.update()

    def setColor(self, hex_color: str):
        self._fill_color = QColor(hex_color)
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w, h = float(self.width()), float(self.height())
        if w <= 0 or h <= 0:
            return
        r = h / 2.0
        p.setPen(Qt.NoPen)
        p.setBrush(self._track_color)
        p.drawRoundedRect(QRectF(0.0, 0.0, w, h), r, r)

        if self._value > 0.0:
            frac = max(0.0, min(1.0, self._value / 100.0))
            fw = max(h, w * frac)
            fill = self._failed_color if self._failed else self._fill_color
            p.setBrush(fill)
            p.drawRoundedRect(QRectF(0.0, 0.0, min(w, fw), h), r, r)


class GradientTextLabel(QWidget):
    """Paints Android-matching rounded gradient typography cleanly with high-DPI AA."""
    def __init__(self, text: str, font_px: int, colors: List[str], bold: bool = True, letter_spacing: float = 0.25, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self._text = text
        self._colors = colors
        self._font = QFont(APP_TITLE_FONT_FAMILY if bold else APP_FONT_FAMILY, font_px)
        self._font.setPixelSize(font_px)
        self._font.setWeight(QFont.ExtraBold if bold else QFont.Bold)
        self._font.setHintingPreference(QFont.HintingPreference.PreferNoHinting)
        self._font.setStyleStrategy(QFont.StyleStrategy(QFont.PreferAntialias | QFont.PreferQuality))
        self._font.setLetterSpacing(QFont.AbsoluteSpacing, letter_spacing)
        self.setFixedHeight(font_px + 10)
        self.setMinimumWidth(len(text) * (font_px // 2 + 5))

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.TextAntialiasing)
        p.setFont(self._font)
        grad = QLinearGradient(0, 0, max(140, self.width()), 0)
        n = len(self._colors)
        for idx, c in enumerate(self._colors):
            grad.setColorAt(idx / max(1, n - 1), QColor(c))
        pen = p.pen()
        pen.setBrush(QBrush(grad))
        p.setPen(pen)
        p.drawText(self.rect(), Qt.AlignLeft | Qt.AlignVCenter, self._text)


def compute_popup_size(parent: Optional[QWidget], min_w: int = 720, min_h: int = 620, tall: bool = False) -> Tuple[int, int]:
    """Covers ~68% width and expands tall (up to ~86% height) when listing partitions."""
    screen = (parent.screen() if parent is not None else None) or QApplication.primaryScreen()
    avail = screen.availableGeometry() if screen else QRect(0, 0, 1280, 800)
    h_ratio = 0.85 if tall else 0.72
    w_ratio = 0.68 if tall else 0.62
    if parent is not None and parent.width() > 400 and parent.height() > 400:
        w = max(min_w, min(avail.width() - 48, int(parent.width() * w_ratio)))
        h = max(min_h, min(avail.height() - 48, int(max(parent.height(), avail.height() * 0.90) * h_ratio)))
        return w, h
    return max(min_w, int(avail.width() * w_ratio)), max(min_h, int(avail.height() * h_ratio))


class _OutsideClickDismissFilter(QObject):
    """Closes a popup dialog when the user clicks anywhere outside its card."""

    def __init__(self, dlg: QDialog, card: QWidget):
        super().__init__(dlg)
        self._dlg = dlg
        self._card = card

    def eventFilter(self, obj, event):
        if event.type() == QEvent.MouseButtonPress and self._dlg.isVisible():
            active_modal = QApplication.activeModalWidget()
            if active_modal is not None and active_modal is not self._dlg:
                return False
            try:
                gpos = event.globalPosition().toPoint()
            except Exception:
                gpos = event.globalPos()
            top_left = self._card.mapToGlobal(QPoint(0, 0))
            card_rect = QRect(top_left, self._card.size())
            if not card_rect.contains(gpos):
                self._dlg.reject()
                return True
        return False


def enable_click_outside_dismiss(dlg: QDialog, card: QWidget):
    app = QApplication.instance()
    if app is None:
        return
    flt = _OutsideClickDismissFilter(dlg, card)
    app.installEventFilter(flt)
    dlg.finished.connect(lambda _res=0: app.removeEventFilter(flt))


def animate_dialog_entrance(dlg: QDialog, anchor: Optional[QWidget] = None, parent: Optional[QWidget] = None, keep_size: bool = False):
    dlg.setWindowOpacity(0.0)
    if not keep_size:
        dlg.adjustSize()
    ref = anchor if anchor is not None else parent
    if ref is not None:
        g = ref.mapToGlobal(QPoint(ref.width() // 2, ref.height() // 2))
    else:
        g = QApplication.primaryScreen().availableGeometry().center()
    screen = QApplication.screenAt(g) or QApplication.primaryScreen()
    avail = screen.availableGeometry()
    end_x = max(avail.left() + 16, min(g.x() - dlg.width() // 2, avail.right() - dlg.width() - 16))
    end_y = max(avail.top() + 16, min(g.y() - dlg.height() // 2, avail.bottom() - dlg.height() - 16))
    start_pos = QPoint(end_x, end_y + 18)
    end_pos = QPoint(end_x, end_y)
    dlg.move(start_pos)

    op_anim = QPropertyAnimation(dlg, b"windowOpacity", dlg)
    op_anim.setDuration(210)
    op_anim.setStartValue(0.0)
    op_anim.setEndValue(1.0)
    op_anim.setEasingCurve(QEasingCurve.OutCubic)

    pos_anim = QPropertyAnimation(dlg, b"pos", dlg)
    pos_anim.setDuration(230)
    pos_anim.setStartValue(start_pos)
    pos_anim.setEndValue(end_pos)
    pos_anim.setEasingCurve(QEasingCurve.OutCubic)

    QTimer.singleShot(0, lambda: (op_anim.start(), pos_anim.start()))


def _lerp_color(c1: QColor, c2: QColor, t: float) -> QColor:
    t = max(0.0, min(1.0, float(t)))
    return QColor(
        int(round(c1.red() + (c2.red() - c1.red()) * t)),
        int(round(c1.green() + (c2.green() - c1.green()) * t)),
        int(round(c1.blue() + (c2.blue() - c1.blue()) * t)),
        int(round(c1.alpha() + (c2.alpha() - c1.alpha()) * t)),
    )


class OneUiBubbleFrame(QFrame):
    """Anti-aliased rounded container with 1px inset so corners never clip on Windows DPI."""
    _PALETTES = {
        "OneUiCard": (QColor("#131B17"), QColor(255, 255, 255, 20), 28.0),
        "OneUiCardAlt": (QColor("#16201B"), QColor(255, 255, 255, 22), 28.0),
        "InnerTile": (QColor("#1B2520"), QColor(255, 255, 255, 20), 20.0),
        "StatusCardGreen": (QColor("#123022"), QColor(30, 212, 132, 82), 24.0),
        "StatusCardCyan": (QColor("#102530"), QColor(56, 189, 248, 77), 24.0),
        "StatusCardAmber": (QColor("#281D0D"), QColor(245, 158, 11, 95), 24.0),
        "StatusCardRed": (QColor("#211313"), QColor(239, 68, 68, 102), 24.0),
        "DangerCard": (QColor("#211313"), QColor(239, 68, 68, 102), 28.0),
        "BannerOk": (QColor(30, 212, 132, 38), QColor(30, 212, 132, 125), 18.0),
        "BannerErr": (QColor(239, 68, 68, 42), QColor(239, 68, 68, 125), 18.0),
    }

    def __init__(self, obj_name: str = "OneUiCard", radius: float = None, parent=None):
        super().__init__(parent)
        self.setObjectName(obj_name)
        self._custom_radius = radius
        self.setAttribute(Qt.WA_TranslucentBackground)

    def paintEvent(self, event):
        w, h = float(self.width()), float(self.height())
        if w <= 2 or h <= 2:
            return
        bg, bd, def_r = self._PALETTES.get(
            self.objectName(),
            (QColor(19, 27, 23, 240), QColor(255, 255, 255, 20), 20.0),
        )
        r = min(self._custom_radius if self._custom_radius is not None else def_r, (min(w, h) - 2.0) / 2.0)
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        rect = QRectF(1.0, 1.0, w - 2.0, h - 2.0)
        p.setBrush(bg)
        p.setPen(QPen(bd, 1.15))
        p.drawRoundedRect(rect, r, r)


class GlowButton(QPushButton):
    """Anti-aliased OneUI pill / circle button with animated hover/press & zero clipped corners."""
    def __init__(self, text: str = "", glow_color: str = "#1ED484", parent=None):
        super().__init__(text, parent)
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.NoFocus)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self._glow = QColor(glow_color)
        self._hover_t = 0.0
        self._press_t = 0.0
        self._hover_anim = QPropertyAnimation(self, b"hoverT", self)
        self._hover_anim.setDuration(120)
        self._hover_anim.setEasingCurve(QEasingCurve.OutCubic)
        self._press_anim = QPropertyAnimation(self, b"pressT", self)
        self._press_anim.setDuration(75)
        self._press_anim.setEasingCurve(QEasingCurve.OutCubic)

    def _get_hover_t(self) -> float:
        return self._hover_t

    def _set_hover_t(self, val: float):
        self._hover_t = float(val)
        self.update()

    hoverT = Property(float, _get_hover_t, _set_hover_t)

    def _get_press_t(self) -> float:
        return self._press_t

    def _set_press_t(self, val: float):
        self._press_t = float(val)
        self.update()

    pressT = Property(float, _get_press_t, _set_press_t)

    def enterEvent(self, event):
        if self.isEnabled():
            self._hover_anim.stop()
            self._hover_anim.setStartValue(self._hover_t)
            self._hover_anim.setEndValue(1.0)
            self._hover_anim.start()
        super().enterEvent(event)

    def leaveEvent(self, event):
        self._hover_anim.stop()
        self._hover_anim.setStartValue(self._hover_t)
        self._hover_anim.setEndValue(0.0)
        self._hover_anim.start()
        super().leaveEvent(event)

    def mousePressEvent(self, event):
        if self.isEnabled():
            self._press_anim.stop()
            self._press_anim.setStartValue(self._press_t)
            self._press_anim.setEndValue(1.0)
            self._press_anim.start()
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event):
        self._press_anim.stop()
        self._press_anim.setStartValue(self._press_t)
        self._press_anim.setEndValue(0.0)
        self._press_anim.start()
        super().mouseReleaseEvent(event)

    def _resolve_style(self, h: float):
        obj = self.objectName()
        en = self.isEnabled()
        ht = self._hover_t if en else 0.0
        pt = self._press_t if en else 0.0
        sel = bool(self.property("selected"))
        sel_d = bool(self.property("selected_danger"))
        sel_a = bool(self.property("selected_amber"))
        act = bool(self.property("active"))
        ready = bool(self.property("ready"))
        st = self.property("state")

        if obj == "InfoBtn":
            bg = _lerp_color(QColor("#222F28"), QColor("#2D4237"), ht)
            bd = _lerp_color(QColor(255, 255, 255, 34), QColor("#1ED484"), ht)
            fg = QColor("#8BD8B5") if en else QColor("#54695F")
            return bg, bd, fg, (h - 2.0) / 2.0, 1.15
        if obj == "HeaderCircleBtn":
            bg = _lerp_color(QColor("#141E19"), QColor("#1E3128"), ht)
            bd = _lerp_color(QColor(255, 255, 255, 28), self._glow, ht)
            fg = QColor("#E7F2EC") if en else QColor("#54695F")
            return bg, bd, fg, (h - 2.0) / 2.0, 1.15
        if obj == "PillPrimary":
            if not en:
                return QColor("#14362A"), QColor(30, 212, 132, 35), QColor("#5E8777"), (h - 2.0) / 2.0, 1.0
            bg = _lerp_color(_lerp_color(QColor("#1ED484"), QColor("#36E498"), ht), QColor("#16B972"), pt)
            return bg, QColor(0, 0, 0, 0), QColor("#042218"), (h - 2.0) / 2.0, 0.0
        if obj == "PillCyan":
            if not en:
                return QColor("#112836"), QColor(56, 189, 248, 35), QColor("#547B8E"), (h - 2.0) / 2.0, 1.0
            bg = _lerp_color(_lerp_color(QColor("#38BDF8"), QColor("#67D0FC"), ht), QColor("#1FA5E0"), pt)
            return bg, QColor(0, 0, 0, 0), QColor("#041E2B"), (h - 2.0) / 2.0, 0.0
        if obj == "PillDanger":
            if not en:
                return QColor("#2D1419"), QColor(239, 68, 68, 35), QColor("#8C555E"), (h - 2.0) / 2.0, 1.0
            bg = _lerp_color(_lerp_color(QColor("#EF4444"), QColor("#F87171"), ht), QColor("#DC2626"), pt)
            return bg, QColor(0, 0, 0, 0), QColor("#FFFFFF"), (h - 2.0) / 2.0, 0.0
        if obj in ("NavRailBtn", "NavRailBtnCyan"):
            is_c = (obj == "NavRailBtnCyan")
            accent = QColor("#38BDF8") if is_c else QColor("#1ED484")
            dark_fg = QColor("#041E2B") if is_c else QColor("#042218")
            if not en:
                return (accent if act else QColor("#0F1713")), QColor(255, 255, 255, 10), (dark_fg if act else QColor("#4D6257")), 18.0, 1.0
            if act:
                bg = _lerp_color(accent, accent.lighter(110), ht * 0.4)
                return bg, QColor(0, 0, 0, 0), dark_fg, 18.0, 0.0
            base_bg = QColor("#132129") if is_c else QColor("#16201B")
            hov_bg = QColor("#1A2E3A") if is_c else QColor("#1F2E27")
            bg = _lerp_color(base_bg, hov_bg, ht)
            bd = _lerp_color(QColor(56, 189, 248, 34) if is_c else QColor(255, 255, 255, 18), accent, ht)
            fg = _lerp_color(QColor("#A3B8AE"), QColor("#F2F7F4"), ht)
            return bg, bd, fg, 18.0, 1.15
        if obj == "WizStepChip":
            if st == "current":
                bg = _lerp_color(QColor("#1ED484"), QColor("#34E296"), ht * 0.5)
                return bg, QColor(0, 0, 0, 0), QColor("#042218"), 13.0, 0.0
            if st == "done":
                bg = _lerp_color(QColor("#132C20"), QColor("#193B2B"), ht)
                bd = _lerp_color(QColor(30, 212, 132, 95), QColor("#1ED484"), ht)
                return bg, bd, QColor("#7CE8B7"), 13.0, 1.2
            bg = _lerp_color(QColor("#16201B"), QColor("#1F2F27"), ht)
            bd = _lerp_color(QColor(255, 255, 255, 18), QColor("#1ED484"), ht)
            fg = _lerp_color(QColor("#809C8D"), QColor("#F2F7F4"), ht)
            return bg, bd, fg, 13.0, 1.15
        if obj in ("SmallChipBtn", "PartTileBtn"):
            rad = 13.0
            if sel:
                bg = _lerp_color(QColor("#1ED484"), QColor("#34E296"), ht)
                return bg, QColor(0, 0, 0, 0), QColor("#042218"), rad, 0.0
            bg = _lerp_color(QColor("#18221D"), QColor("#20342A"), ht)
            bd = _lerp_color(QColor(255, 255, 255, 20), QColor("#1ED484"), ht)
            fg = _lerp_color(QColor("#D2E5DB"), QColor("#FFFFFF"), ht) if en else QColor("#54695F")
            return bg, bd, fg, rad, 1.15
        if obj == "RomFilesBtn":
            rad = (h - 2.0) / 2.0
            if ready:
                bg = _lerp_color(QColor("#1ED484"), QColor("#34E296"), ht)
                return bg, QColor(0, 0, 0, 0), QColor("#042218"), rad, 0.0
            bg = _lerp_color(QColor("#16201B"), QColor("#1F2E27"), ht)
            return bg, QColor(255, 255, 255, 20), (QColor("#8CA398") if en else QColor("#4D6257")), rad, 1.0

        # ChoiceBtn & Default
        rad = 16.0 if obj == "ChoiceBtn" else min(17.0, (h - 2.0) / 2.0)
        if not en:
            return QColor("#0E1512"), QColor(255, 255, 255, 12), QColor("#54695F"), rad, 1.0
        if sel_d:
            return _lerp_color(QColor("#261116"), QColor("#31171D"), ht), QColor("#EF4444"), QColor("#FCA5A5"), rad, 1.6
        if sel_a:
            return _lerp_color(QColor("#291E0B"), QColor("#352810"), ht), QColor("#F59E0B"), QColor("#FCD34D"), rad, 1.6
        if sel:
            return _lerp_color(QColor("#123022"), QColor("#173D2B"), ht), QColor("#1ED484"), QColor("#8BD8B5"), rad, 1.6
        base_glow = self._glow if obj == "ChoiceBtn" else QColor("#1ED484")
        bg = _lerp_color(_lerp_color(QColor("#1B2520"), QColor("#23332C"), ht), QColor("#12211B"), pt)
        bd = _lerp_color(QColor(255, 255, 255, 24), base_glow, ht)
        return bg, bd, QColor("#E7F2EC"), rad, 1.15

    def paintEvent(self, event):
        w, h = float(self.width()), float(self.height())
        if w <= 2 or h <= 2:
            return
        bg, bd, fg, rad, bd_w = self._resolve_style(h)
        rad = min(rad, (min(w, h) - 2.0) / 2.0)
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.TextAntialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)

        rect = QRectF(1.0, 1.0, w - 2.0, h - 2.0)
        p.setBrush(bg)
        p.setPen(QPen(bd, bd_w) if bd_w > 0 and bd.alpha() > 0 else Qt.NoPen)
        p.drawRoundedRect(rect, rad, rad)

        ic = self.icon()
        txt = self.text().strip()
        p.setFont(self.font())
        p.setPen(fg)
        obj = self.objectName()

        if obj in ("NavRailBtn", "NavRailBtnCyan"):
            ic_sz = self.iconSize().width() or 20
            if not ic.isNull():
                pm = ic.pixmap(ic_sz, ic_sz)
                p.drawPixmap(QPointF(16.0, (h - ic_sz) / 2.0), pm)
            p.drawText(QRectF(48.0, 0.0, max(10.0, w - 60.0), h), Qt.AlignLeft | Qt.AlignVCenter, txt)
            return

        if not ic.isNull() and not txt:
            ic_sz = self.iconSize().width() or 18
            pm = ic.pixmap(ic_sz, ic_sz)
            p.drawPixmap(QPointF((w - ic_sz) / 2.0, (h - ic_sz) / 2.0), pm)
            return

        if not ic.isNull() and txt:
            ic_sz = self.iconSize().width() or 16
            fm = QFontMetricsF(self.font())
            tw = fm.horizontalAdvance(txt)
            gap = 7.0
            total_w = ic_sz + gap + tw
            start_x = max(10.0, (w - total_w) / 2.0)
            pm = ic.pixmap(ic_sz, ic_sz)
            p.drawPixmap(QPointF(start_x, (h - ic_sz) / 2.0), pm)
            p.drawText(QRectF(start_x + ic_sz + gap, 0.0, tw + 6.0, h), Qt.AlignLeft | Qt.AlignVCenter, txt)
            return

        p.drawText(rect, Qt.AlignCenter, txt)


class OneUiRichChoiceCard(QFrame):
    """Anti-aliased OneUI choice bubble with animated hover & clean icon medallion."""
    clicked = Signal()

    def __init__(
        self,
        icon_name: str,
        title: str,
        subtitle: str = "",
        tag: str = "",
        accent_hex: str = "#1ED484",
        badge_bg_hex: str = "#123022",
        compact: bool = False,
        parent=None,
    ):
        super().__init__(parent)
        self.setCursor(Qt.PointingHandCursor)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self._icon_name = icon_name
        self._accent = accent_hex
        self._badge_bg = badge_bg_hex
        self._selected = False
        self._hover_t = 0.0
        self._compact = compact
        self._hover_anim = QPropertyAnimation(self, b"hoverT", self)
        self._hover_anim.setDuration(120)
        self._hover_anim.setEasingCurve(QEasingCurve.OutCubic)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(13 if compact else 14, 9 if compact else 11, 13 if compact else 14, 9 if compact else 11)
        lay.setSpacing(3 if compact else 5)

        top = QHBoxLayout()
        top.setSpacing(8)
        b_sz = 28 if compact else 32
        ic_sz = 14 if compact else 16
        self._badge = QLabel()
        self._badge.setFixedSize(b_sz, b_sz)
        self._badge.setAlignment(Qt.AlignCenter)
        self._badge.setStyleSheet(f"background-color: {badge_bg_hex}; border-radius: {b_sz // 2}px; border: none;")
        self._badge.setPixmap(svg_icon(icon_name, accent_hex, ic_sz).pixmap(ic_sz, ic_sz))
        self._ic_sz = ic_sz
        self._b_sz = b_sz
        top.addWidget(self._badge)
        top.addStretch(1)
        if tag:
            self._tag = QLabel(tag)
            tag_bg, tag_fg = {
                "#EF4444": ("rgba(239,68,68,0.18)", "#FCA5A5"),
                "#F59E0B": ("rgba(245,158,11,0.18)", "#FCD34D"),
                "#38BDF8": ("rgba(56,189,248,0.18)", "#7DD3FC"),
            }.get(accent_hex.upper(), ("rgba(30,212,132,0.16)", "#4ADE80"))
            self._tag.setStyleSheet(
                f"background-color: {tag_bg}; color: {tag_fg}; "
                "font-size: 10px; font-weight: 800; padding: 3px 9px; border-radius: 10px; border: none;"
            )
            top.addWidget(self._tag)
        else:
            self._tag = None
        lay.addLayout(top)

        self._title_lbl = QLabel(title)
        self._title_lbl.setWordWrap(True)
        self._title_lbl.setStyleSheet("color: #F3F8F5; font-size: 13px; font-weight: 800; background: transparent; border: none;")
        lay.addWidget(self._title_lbl)

        if subtitle:
            self._sub_lbl = QLabel(subtitle)
            self._sub_lbl.setWordWrap(True)
            self._sub_lbl.setStyleSheet("color: #B4CDC0; font-size: 11px; font-weight: 600; background: transparent; border: none;")
            lay.addWidget(self._sub_lbl)
        else:
            self._sub_lbl = None
        lay.addStretch(1)
        self.setSelected(False)

    def _get_hover_t(self) -> float:
        return self._hover_t

    def _set_hover_t(self, val: float):
        self._hover_t = float(val)
        self.update()

    hoverT = Property(float, _get_hover_t, _set_hover_t)

    def enterEvent(self, event):
        if self.isEnabled():
            self._hover_anim.stop()
            self._hover_anim.setStartValue(self._hover_t)
            self._hover_anim.setEndValue(1.0)
            self._hover_anim.start()
        super().enterEvent(event)

    def leaveEvent(self, event):
        self._hover_anim.stop()
        self._hover_anim.setStartValue(self._hover_t)
        self._hover_anim.setEndValue(0.0)
        self._hover_anim.start()
        super().leaveEvent(event)

    def setTitle(self, t: str):
        self._title_lbl.setText(t)

    def setSubtitle(self, s: str):
        if self._sub_lbl is not None:
            self._sub_lbl.setText(s)

    def setTag(self, tag_text: str):
        if self._tag is not None:
            self._tag.setText(tag_text)

    def setTheme(self, accent_hex: str, badge_bg_hex: str):
        self._accent = accent_hex
        self._badge_bg = badge_bg_hex
        if self._tag is not None:
            tag_bg, tag_fg = {
                "#EF4444": ("rgba(239,68,68,0.18)", "#FCA5A5"),
                "#F59E0B": ("rgba(245,158,11,0.18)", "#FCD34D"),
                "#38BDF8": ("rgba(56,189,248,0.18)", "#7DD3FC"),
            }.get(accent_hex.upper(), ("rgba(30,212,132,0.16)", "#4ADE80"))
            self._tag.setStyleSheet(
                f"background-color: {tag_bg}; color: {tag_fg}; "
                "font-size: 10px; font-weight: 800; padding: 3px 9px; border-radius: 10px; border: none;"
            )
        self.setSelected(self._selected)

    def setSelected(self, selected: bool):
        self._selected = selected
        title_col = "#EF4444" if self._accent.upper() == "#EF4444" else (
            "#F59E0B" if self._accent.upper() == "#F59E0B" else self._accent
        )
        badge_sel_bg = {
            "#EF4444": "#351919",
            "#F59E0B": "#281D0D",
            "#38BDF8": "#102530",
        }.get(self._accent.upper(), "#123022")
        if selected:
            self._badge.setStyleSheet(f"background-color: {badge_sel_bg}; border-radius: {self._b_sz // 2}px; border: none;")
            self._badge.setPixmap(svg_icon(self._icon_name, title_col, self._ic_sz).pixmap(self._ic_sz, self._ic_sz))
            self._title_lbl.setStyleSheet(f"color: {title_col}; font-size: 13px; font-weight: 800; background: transparent; border: none;")
            if self._sub_lbl is not None:
                self._sub_lbl.setStyleSheet("color: #B3DFC9; font-size: 11px; font-weight: 600; background: transparent; border: none;")
        else:
            self._badge.setStyleSheet(f"background-color: {self._badge_bg}; border-radius: {self._b_sz // 2}px; border: none;")
            self._badge.setPixmap(svg_icon(self._icon_name, self._accent, self._ic_sz).pixmap(self._ic_sz, self._ic_sz))
            self._title_lbl.setStyleSheet("color: #F3F8F5; font-size: 13px; font-weight: 800; background: transparent; border: none;")
            if self._sub_lbl is not None:
                self._sub_lbl.setStyleSheet("color: #A5C2B3; font-size: 11px; font-weight: 600; background: transparent; border: none;")
        self.update()

    def paintEvent(self, event):
        w, h = float(self.width()), float(self.height())
        if w <= 2 or h <= 2:
            return
        acc = QColor(self._accent)
        ht = self._hover_t if self.isEnabled() else 0.0
        if self._selected:
            sel_surface = QColor("#211313") if self._accent.upper() == "#EF4444" else (
                QColor("#281D0D") if self._accent.upper() == "#F59E0B" else QColor(self._badge_bg)
            )
            bg = _lerp_color(sel_surface, sel_surface.lighter(114), ht)
            bd = acc
            bw = 1.65
        else:
            bg = _lerp_color(QColor("#1B2520"), QColor("#222F28"), ht)
            bd = _lerp_color(QColor(255, 255, 255, 20), acc, ht)
            bw = 1.0 + 0.55 * ht
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setBrush(bg)
        p.setPen(QPen(bd, bw))
        p.drawRoundedRect(QRectF(1.0, 1.0, w - 2.0, h - 2.0), 18.0, 18.0)

    def mouseReleaseEvent(self, event):
        if self.isEnabled() and event.button() == Qt.LeftButton and self.rect().contains(event.pos()):
            self.clicked.emit()
        super().mouseReleaseEvent(event)


SVG_PATHS = {
    "home": "M10 20v-6h4v6h5v-8h3L12 3 2 12h3v8z",
    "layers": "M11.99 18.54l-7.37-5.73L3 14.07l9 7 9-7-1.63-1.27-7.38 5.74zM12 16l7.36-5.73L21 9l-9-7-9 7 1.63 1.27L12 16z",
    "sideload": "M17 1.01L7 1c-1.1 0-2 .9-2 2v18c0 1.1.9 2 2 2h10c1.1 0 2-.9 2-2V3c0-1.1-.9-1.99-2-1.99zM17 19H7V5h10v14zm-1-6h-3V8h-2v5H8l4 4 4-4z",
    "terminal": "M20 4H4c-1.1 0-2 .9-2 2v12c0 1.1.9 2 2 2h16c1.1 0 2-.9 2-2V6c0-1.1-.9-2-2-2zm0 14H4V8h16v10zm-2-1h-6v-2h6v2zM7.5 17l-1.41-1.41L8.67 13l-2.59-2.59L7.5 9l4 4-4 4z",
    "folder": "M10 4H4c-1.1 0-1.99.9-1.99 2L2 18c0 1.1.9 2 2 2h16c1.1 0 2-.9 2-2V8c0-1.1-.9-2-2-2h-8l-2-2z",
    "archive": "M20 6h-8l-2-2H4c-1.1 0-2 .9-2 2v12c0 1.1.9 2 2 2h16c1.1 0 2-.9 2-2V8c0-1.1-.9-2-2-2zm-2 6h-2v2h2v2h-2v2h-2v-2h2v-2h-2v-2h2v-2h2v2z",
    "attach": "M16.5 6v11.5c0 2.21-1.79 4-4 4s-4-1.79-4-4V5a2.5 2.5 0 0 1 5 0v10.5c0 .55-.45 1-1 1s-1-.45-1-1V6H10v9.5a2.5 2.5 0 0 0 5 0V5c0-2.21-1.79-4-4-4S7 2.79 7 5v12.5c0 3.04 2.46 5.5 5.5 5.5s5.5-2.46 5.5-5.5V6h-1.5z",
    "play": "M8 5v14l11-7z",
    "refresh": "M17.65 6.35A7.958 7.958 0 0 0 12 4c-4.42 0-7.99 3.58-7.99 8s3.57 8 7.99 8c3.73 0 6.84-2.55 7.73-6h-2.08A5.99 5.99 0 0 1 12 18c-3.31 0-6-2.69-6-6s2.69-6 6-6c1.66 0 3.14.69 4.22 1.78L13 11h7V4l-2.35 2.35z",
    "help": "M11 18h2v-2h-2v2zm1-16C6.48 2 2 6.48 2 12s4.48 10 10 10 10-4.48 10-10S17.52 2 12 2zm0 18c-4.41 0-8-3.59-8-8s3.59-8 8-8 8 3.59 8 8-3.59 8-8 8zm0-14c-2.21 0-4 1.79-4 4h2c0-1.1.9-2 2-2s2 .9 2 2c0 2-3 1.75-3 5h2c0-2.25 3-2.5 3-5 0-2.21-1.79-4-4-4z",
    "copy": "M16 1H4c-1.1 0-2 .9-2 2v14h2V3h12V1zm3 4H8c-1.1 0-2 .9-2 2v14c0 1.1.9 2 2 2h11c1.1 0 2-.9 2-2V7c0-1.1-.9-2-2-2zm0 16H8V7h11v14z",
    "clear": "M6 19c0 1.1.9 2 2 2h8c1.1 0 2-.9 2-2V7H6v12zM19 4h-3.5l-1-1h-5l-1 1H5v2h14V4z",
    "check": "M12 2C6.48 2 2 6.48 2 12s4.48 10 10 10 10-4.48 10-10S17.52 2 12 2zm-2 15l-5-5 1.41-1.41L10 14.17l7.59-7.59L19 8l-9 9z",
    "error": "M12 2C6.48 2 2 6.48 2 12s4.48 10 10 10 10-4.48 10-10S17.52 2 12 2zm1 15h-2v-2h2v2zm0-4h-2V7h2v6z",
    "swap": "M6.99 11L3 15l3.99 4v-3H14v-2H6.99v-3zM21 9l-3.99-4v3H10v2h7.01v3L21 9z",
    "reboot": "M12 5V1L7 6l5 5V7c3.31 0 6 2.69 6 6s-2.69 6-6 6-6-2.69-6-6H4c0 4.42 3.58 8 8 8s8-3.58 8-8-3.58-8-8-8z",
    "warning": "M1 21h22L12 2 1 21zm12-3h-2v-2h2v2zm0-4h-2v-4h2v4z",
    "bolt": "M11 21h-1l1-7H7.5c-.58 0-.57-.32-.38-.66.19-.34.05-.08.07-.12C8.48 10.94 10.42 7.54 13 3h1l-1 7h3.5c.49 0 .56.33.47.51l-.07.15C12.96 17.55 11 21 11 21z",
    "shield": "M12 1L3 5v6c0 5.55 3.84 10.74 9 12 5.16-1.26 9-6.45 9-12V5l-9-4zm0 10.99h7c-.53 4.12-3.28 7.79-7 8.94V12H5V6.3l7-3.11v8.8z",
    "save": "M17 3H5c-1.11 0-2 .9-2 2v14c0 1.1.89 2 2 2h14c1.1 0 2-.9 2-2V7l-4-4zm-5 16c-1.66 0-3-1.34-3-3s1.34-3 3-3 3 1.34 3 3-1.34 3-3 3zm3-10H5V5h10v4z",
    "note_add": "M14 2H6c-1.1 0-1.99.9-1.99 2L4 20c0 1.1.89 2 1.99 2H18c1.1 0 2-.9 2-2V8l-6-6zm2 14h-3v3h-2v-3H8v-2h3v-3h2v3h3v2zm-3-7V3.5L18.5 9H13z",
    "factcheck": "M20 3H4c-1.1 0-2 .9-2 2v14c0 1.1.9 2 2 2h16c1.1 0 2-.9 2-2V5c0-1.1-.9-2-2-2zm-9 14H5v-2h6v2zm0-4H5v-2h6v2zm0-4H5V7h6v2zm4.82 6L12 12.16l1.41-1.41 2.41 2.42 4.24-4.24 1.41 1.41L15.82 15z",
    "delete_sweep": "M15 16h4v2h-4zm0-8h7v2h-7zm0 4h6v2h-6zM3 18c0 1.1.9 2 2 2h6c1.1 0 2-.9 2-2V8H3v10zM14 5h-3l-1-1H6L5 5H2v2h12z",
    "tune": "M3 17v2h6v-2H3zM3 5v2h10V5H3zm10 16v-2h8v-2h-8v-2h-2v6h2zM7 9v2H3v2h4v2h2V9H7zm14 4v-2H11v2h10zm-6-4h2V7h4V5h-4V3h-2v6z",
    "power": "M13 3h-2v10h2V3zm4.83 2.17l-1.42 1.42C17.99 7.86 19 9.81 19 12c0 3.87-3.13 7-7 7s-7-3.13-7-7c0-2.19 1.01-4.14 2.58-5.42L6.17 5.17C4.23 6.82 3 9.26 3 12c0 4.97 4.03 9 9 9s9-4.03 9-9c0-2.74-1.23-5.18-3.17-6.83z",
    "phone": "M17 1.01L7 1c-1.1 0-1.99.9-1.99 2v18c0 1.1.89 2 1.99 2h10c1.1 0 2-.9 2-2V3c0-1.1-.9-1.99-2-1.99zM17 19H7V5h10v14z",
    "pause_circle": "M9 16h2V8H9v8zm3-14C6.48 2 2 6.48 2 12s4.48 10 10 10 10-4.48 10-10S17.52 2 12 2zm0 18c-4.41 0-8-3.59-8-8s3.59-8 8-8 8 3.59 8 8-3.59 8-8 8zm1-4h2V8h-2v8z",
    "verified_user": "M12 1L3 5v6c0 5.55 3.84 10.74 9 12 5.16-1.26 9-6.45 9-12V5l-9-4zm-2 16l-4-4 1.41-1.41L10 14.17l6.59-6.59L18 9l-8 8z",
    "globe": "M11.99 2C6.47 2 2 6.48 2 12s4.47 10 9.99 10C17.52 22 22 17.52 22 12S17.52 2 11.99 2zm6.93 6h-2.95a15.65 15.65 0 0 0-1.38-3.56A8.03 8.03 0 0 1 18.92 8zM12 4.04c.83 1.2 1.48 2.53 1.91 3.96h-3.82c.43-1.43 1.08-2.76 1.91-3.96zM4.26 14C4.1 13.36 4 12.69 4 12s.1-1.36.26-2h3.38c-.08.66-.14 1.32-.14 2s.06 1.34.14 2H4.26zm.82 2h2.95c.32 1.25.78 2.45 1.38 3.56A7.987 7.987 0 0 1 5.08 16zm2.95-8H5.08a7.987 7.987 0 0 1 4.33-3.56A15.65 15.65 0 0 0 8.03 8zM12 19.96c-.83-1.2-1.48-2.53-1.91-3.96h3.82c-.43 1.43-1.08 2.76-1.91 3.96zM14.34 14H9.66c-.09-.66-.16-1.32-.16-2s.07-1.35.16-2h4.68c.09.65.16 1.32.16 2s-.07 1.34-.16 2zm.25 5.56c.6-1.11 1.06-2.31 1.38-3.56h2.95a8.03 8.03 0 0 1-4.33 3.56zM16.36 14c.08-.66.14-1.32.14-2s-.06-1.34-.14-2h3.38c.16.64.26 1.31.26 2s-.1 1.36-.26 2h-3.38z",
}


def dir_size_bytes(path: str) -> int:
    total = 0
    if not path or not os.path.isdir(path):
        return 0
    for root, _, files in os.walk(path):
        for fn in files:
            try:
                total += os.path.getsize(os.path.join(root, fn))
            except OSError:
                pass
    return total


def svg_icon(name: str, color: str = "#8BD8B5", size: int = 18) -> QIcon:
    path_d = SVG_PATHS.get(name, SVG_PATHS["check"])
    svg = f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><path fill="{color}" d="{path_d}"/></svg>'
    renderer = QSvgRenderer(QByteArray(svg.encode("utf-8")))
    dpr = 2
    pm = QPixmap(size * dpr, size * dpr)
    pm.setDevicePixelRatio(dpr)
    pm.fill(Qt.transparent)
    painter = QPainter(pm)
    renderer.render(painter, QRectF(0, 0, size, size))
    painter.end()
    return QIcon(pm)


class UiSignals(QObject):
    log = Signal(str)
    status_changed = Signal(object, object)
    driver_health = Signal(object)
    logs_progress = Signal(str, int)
    extract_progress = Signal(object, object, float, str)
    flash_progress = Signal(int, int, str, object, object, float)
    single_progress = Signal(object, object, float)
    sideload_progress = Signal(object, object, float)
    rom_indexed = Signal(str, list)
    task_finished = Signal(str, bool, str)
    zip_inspected = Signal(str, list, str)
    selective_done = Signal(list, str)
    cmd_line = Signal(str)
    cmd_status = Signal(str, str)
    files_loaded = Signal(bool, list, str)
    files_op_done = Signal(bool, str)


def make_info_btn(tooltip: str, on_click) -> GlowButton:
    b = GlowButton("i", glow_color="#8BD8B5")
    b.setObjectName("InfoBtn")
    b.setToolTip(tooltip)
    b.clicked.connect(lambda: on_click(b))
    return b


def make_prog_header(left_text: str, accent_hex: str = "#4ADE80", left_color: str = "#8BD8B5", left_px: int = 12) -> Tuple[QHBoxLayout, QLabel, QLabel]:
    row = QHBoxLayout()
    row.setContentsMargins(0, 0, 0, 0)
    row.setSpacing(8)
    lbl_left = QLabel(left_text)
    lbl_left.setStyleSheet(f"color: {left_color}; font-size: {left_px}px; font-weight: 700; background: transparent; border: none;")
    lbl_pct = QLabel("0%")
    lbl_pct.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
    lbl_pct.setMinimumWidth(46)
    lbl_pct.setStyleSheet(f"color: {accent_hex}; font-size: {left_px + 1}px; font-weight: 800; background: transparent; border: none;")
    row.addWidget(lbl_left, 1)
    row.addWidget(lbl_pct)
    return row, lbl_left, lbl_pct


def show_info_popup(parent: QWidget, title: str, body: str, tip: str = "", caution: bool = False, anchor: Optional[QWidget] = None):
    dlg = QDialog(parent)
    dlg.setWindowTitle(title)
    dlg.setWindowFlags(Qt.Dialog | Qt.FramelessWindowHint)
    dlg.setAttribute(Qt.WA_TranslucentBackground)
    dlg.setMinimumWidth(500)
    dlg.setMaximumWidth(640)

    lay = QVBoxLayout(dlg)
    lay.setContentsMargins(16, 16, 16, 16)

    card = OneUiBubbleFrame("OneUiCardAlt")
    glow = QGraphicsDropShadowEffect(card)
    glow.setBlurRadius(34)
    glow.setOffset(0, 6)
    glow.setColor(QColor(239, 68, 68, 70) if caution else QColor(30, 212, 132, 70))
    card.setGraphicsEffect(glow)

    cl = QVBoxLayout(card)
    cl.setSpacing(14)
    cl.setContentsMargins(22, 22, 22, 22)

    top_row = QHBoxLayout()
    lbl_t = QLabel(title)
    lbl_t.setStyleSheet(f"font-size: 17px; font-weight: 800; color: {'#FCA5A5' if caution else '#F2F7F4'};")
    btn_x = GlowButton("✕", glow_color="#8CA398")
    btn_x.setObjectName("InfoBtn")
    btn_x.clicked.connect(dlg.accept)
    top_row.addWidget(lbl_t, 1)
    top_row.addWidget(btn_x)
    cl.addLayout(top_row)

    lbl_b = QLabel(body)
    lbl_b.setWordWrap(True)
    lbl_b.setStyleSheet("font-size: 13px; color: #D6E6DE; font-weight: 600;")
    cl.addWidget(lbl_b)

    if tip:
        tip_box = OneUiBubbleFrame("InnerTile")
        tl = QVBoxLayout(tip_box)
        tl.setContentsMargins(14, 12, 14, 12)
        lbl_tip = QLabel(f"💡  {tip}")
        lbl_tip.setWordWrap(True)
        lbl_tip.setStyleSheet("font-size: 12px; color: #8BD8B5; font-weight: 600;")
        tl.addWidget(lbl_tip)
        cl.addWidget(tip_box)

    btn = GlowButton(tr("ui_got_it", "Got It"), glow_color="#1ED484")
    btn.setObjectName("PillPrimary")
    btn.clicked.connect(dlg.accept)
    cl.addWidget(btn)
    lay.addWidget(card)

    # Android AnchoredDialog-style smooth fade + slide-up + click-outside dismissal
    enable_click_outside_dismiss(dlg, card)
    animate_dialog_entrance(dlg, anchor=anchor, parent=parent)
    dlg.exec()


def show_confirm_popup(
    parent: QWidget,
    title: str,
    body: str,
    yes_text: str,
    no_text: str,
    caution: bool = False,
    yes_glow: str = "#1ED484",
    anchor: Optional[QWidget] = None,
) -> bool:
    """Styled OneUI confirmation dialog returning True only on explicit confirm."""
    dlg = QDialog(parent)
    dlg.setWindowTitle(title)
    dlg.setWindowFlags(Qt.Dialog | Qt.FramelessWindowHint)
    dlg.setAttribute(Qt.WA_TranslucentBackground)
    dlg.setMinimumWidth(520)
    dlg.setMaximumWidth(640)

    lay = QVBoxLayout(dlg)
    lay.setContentsMargins(16, 16, 16, 16)

    card = OneUiBubbleFrame("OneUiCardAlt")
    glow = QGraphicsDropShadowEffect(card)
    glow.setBlurRadius(34)
    glow.setOffset(0, 6)
    glow.setColor(QColor(239, 68, 68, 70) if caution else QColor(30, 212, 132, 70))
    card.setGraphicsEffect(glow)

    cl = QVBoxLayout(card)
    cl.setSpacing(14)
    cl.setContentsMargins(22, 22, 22, 22)

    top_row = QHBoxLayout()
    lbl_t = QLabel(title)
    lbl_t.setStyleSheet(f"font-size: 17px; font-weight: 800; color: {'#FCA5A5' if caution else '#F2F7F4'};")
    btn_x = GlowButton("✕", glow_color="#8CA398")
    btn_x.setObjectName("InfoBtn")
    btn_x.clicked.connect(dlg.reject)
    top_row.addWidget(lbl_t, 1)
    top_row.addWidget(btn_x)
    cl.addLayout(top_row)

    lbl_b = QLabel(body)
    lbl_b.setWordWrap(True)
    lbl_b.setStyleSheet("font-size: 13px; color: #D6E6DE; font-weight: 600;")
    cl.addWidget(lbl_b)

    brow = QHBoxLayout()
    brow.setSpacing(10)
    btn_no = GlowButton(no_text, glow_color="#8CA398")
    btn_no.setObjectName("ChoiceBtn")
    btn_no.clicked.connect(dlg.reject)
    btn_yes = GlowButton(yes_text, glow_color=yes_glow)
    btn_yes.setObjectName("PillDanger" if caution else "PillPrimary")
    btn_yes.clicked.connect(dlg.accept)
    brow.addWidget(btn_no, 1)
    brow.addWidget(btn_yes, 1)
    cl.addLayout(brow)

    lay.addWidget(card)
    animate_dialog_entrance(dlg, anchor=anchor, parent=parent)
    return dlg.exec() == QDialog.Accepted


def show_language_picker(parent: QWidget, anchor: Optional[QWidget] = None) -> Optional[str]:
    """OneUI searchable language picker across all 35 supported languages."""
    dlg = QDialog(parent)
    dlg.setWindowTitle(tr("pc_select_language", "Choose App Language"))
    dlg.setWindowFlags(Qt.Dialog | Qt.FramelessWindowHint)
    dlg.setAttribute(Qt.WA_TranslucentBackground)
    pw, ph = compute_popup_size(parent, min_w=520, min_h=560, tall=True)
    dlg.resize(pw, ph)

    lay = QVBoxLayout(dlg)
    lay.setContentsMargins(16, 16, 16, 16)
    card = OneUiBubbleFrame("OneUiCardAlt")
    glow = QGraphicsDropShadowEffect(card)
    glow.setBlurRadius(34)
    glow.setOffset(0, 6)
    glow.setColor(QColor(30, 212, 132, 70))
    card.setGraphicsEffect(glow)
    lay.addWidget(card)

    cl = QVBoxLayout(card)
    cl.setSpacing(10)
    cl.setContentsMargins(20, 18, 20, 18)

    top_row = QHBoxLayout()
    lbl_t = QLabel(tr("pc_select_language", "Choose App Language"))
    lbl_t.setStyleSheet("font-size: 17px; font-weight: 800; color: #F2F7F4;")
    btn_x = GlowButton("✕", glow_color="#8CA398")
    btn_x.setObjectName("InfoBtn")
    btn_x.clicked.connect(dlg.reject)
    top_row.addWidget(lbl_t, 1)
    top_row.addWidget(btn_x)
    cl.addLayout(top_row)

    lbl_sub = QLabel(tr("pc_lang_hint", "Updates tabs, controls, and dialogs live across all 35 supported languages."))
    lbl_sub.setWordWrap(True)
    lbl_sub.setStyleSheet("color: #8CA398; font-size: 12px; font-weight: 600;")
    cl.addWidget(lbl_sub)

    search = QLineEdit()
    search.setPlaceholderText(tr("pc_lang_search", "Search language…"))
    cl.addWidget(search)

    scroll = QScrollArea()
    scroll.setWidgetResizable(True)
    scroll.setFrameShape(QFrame.NoFrame)
    inner = QWidget()
    ilay = QVBoxLayout(inner)
    ilay.setContentsMargins(0, 0, 4, 0)
    ilay.setSpacing(6)
    scroll.setWidget(inner)
    cl.addWidget(scroll, 1)
    enable_click_outside_dismiss(dlg, card)

    chosen = [None]
    cur_code = get_language()
    lang_btns = []

    for meta in list_languages():
        code = meta["code"]
        is_cur = (code == cur_code)
        prefix = "✓  " if is_cur else ""
        b = GlowButton(f"{prefix}{meta['native']}   •   {meta['name']}  ({code})", glow_color="#1ED484")
        b.setObjectName("ChoiceBtn")
        b.setProperty("selected", is_cur)
        b.setFixedHeight(42)

        def pick(_checked=False, c=code):
            chosen[0] = c
            dlg.accept()

        b.clicked.connect(pick)
        ilay.addWidget(b)
        lang_btns.append((meta, b))
    ilay.addStretch(1)

    def _filter(txt: str):
        q = txt.strip().lower()
        for meta, btn in lang_btns:
            vis = (not q) or (q in meta["name"].lower()) or (q in meta["native"].lower()) or (q in meta["code"].lower())
            btn.setVisible(vis)

    search.textChanged.connect(_filter)
    animate_dialog_entrance(dlg, anchor=anchor, parent=parent)
    if dlg.exec() == QDialog.Accepted:
        return chosen[0]
    return None


class ZipExtractorDialog(QDialog):
    def __init__(self, parent: QWidget, archive_path: str, signals: UiSignals):
        super().__init__(parent)
        self.archive_path = archive_path
        self.signals = signals
        self._cancelled = False
        self.entries: List[ZipPartitionEntry] = []
        self.selected_files: List[str] = []
        self.checked_ids = set()
        self.active_cat = "All"
        base_arch = os.path.basename(archive_path)
        for multi_ext in (".tar.gz", ".tar.xz", ".tar.bz2", ".tar.zst"):
            if base_arch.lower().endswith(multi_ext):
                base_arch = base_arch[:-len(multi_ext)]
                break
        else:
            base_arch = os.path.splitext(base_arch)[0]
        self.out_dir = os.path.join(
            os.path.expanduser("~"), "Downloads", "LeafFlasher",
            base_arch[:48]
        )

        self.setWindowTitle("Leaf Flasher — by sid_imp")
        self.setWindowFlags(Qt.Dialog | Qt.FramelessWindowHint)
        self.setAttribute(Qt.WA_TranslucentBackground)
        pw, ph = compute_popup_size(parent, min_w=740, min_h=660, tall=True)
        self.resize(pw, ph)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(16, 16, 16, 16)
        card = OneUiBubbleFrame("OneUiCardAlt")
        glow = QGraphicsDropShadowEffect(card)
        glow.setBlurRadius(34)
        glow.setOffset(0, 6)
        glow.setColor(QColor(30, 212, 132, 70))
        card.setGraphicsEffect(glow)
        outer.addWidget(card)

        root = QVBoxLayout(card)
        root.setSpacing(10)
        root.setContentsMargins(20, 18, 20, 18)

        enable_click_outside_dismiss(self, card)

        # Header
        top_hdr = QHBoxLayout()
        top_hdr.setSpacing(10)
        ic_badge = QLabel()
        ic_badge.setFixedSize(36, 36)
        ic_badge.setAlignment(Qt.AlignCenter)
        ic_badge.setStyleSheet("background-color: #123022; border-radius: 18px;")
        ic_badge.setPixmap(svg_icon("archive", "#1ED484", 18).pixmap(18, 18))
        title_col = QVBoxLayout()
        title_col.setSpacing(1)
        hdr = QLabel("Extract .img Partitions")
        hdr.setStyleSheet("font-size: 16px; font-weight: 800; color: #F2F7F4;")
        sub = QLabel(os.path.basename(archive_path))
        sub.setStyleSheet("font-size: 12px; font-weight: 700; color: #8BD8B5;")
        title_col.addWidget(hdr)
        title_col.addWidget(sub)
        btn_x = GlowButton("✕", glow_color="#8CA398")
        btn_x.setObjectName("InfoBtn")
        btn_x.clicked.connect(self.reject)
        top_hdr.addWidget(ic_badge)
        top_hdr.addLayout(title_col, 1)
        top_hdr.addWidget(btn_x)
        root.addLayout(top_hdr)

        # Save folder row
        folder_tile = OneUiBubbleFrame("InnerTile")
        folder_row = QHBoxLayout(folder_tile)
        folder_row.setContentsMargins(12, 8, 10, 8)
        folder_row.setSpacing(10)
        self.lbl_folder = QLabel(f"Save to: {self.out_dir}")
        self.lbl_folder.setStyleSheet("color: #9BB0A5; font-size: 12px; font-weight: 600;")
        btn_folder = GlowButton("Change")
        btn_folder.setObjectName("SmallChipBtn")
        btn_folder.clicked.connect(self._pick_folder)
        folder_row.addWidget(self.lbl_folder, 1)
        folder_row.addWidget(btn_folder)
        root.addWidget(folder_tile)

        # Search + preset row
        ctl_row = QHBoxLayout()
        ctl_row.setSpacing(8)
        self.search_box = QLineEdit()
        self.search_box.setPlaceholderText("Search partition (boot, init_boot, dtbo...)")
        self.search_box.textChanged.connect(self._refresh_list)
        btn_boot = GlowButton("boot / init_boot")
        btn_boot.setObjectName("ChoiceBtn")
        btn_boot.setStyleSheet("padding: 8px 14px;")
        btn_boot.clicked.connect(self._select_root_preset)
        btn_all = GlowButton("Select All")
        btn_all.setObjectName("ChoiceBtn")
        btn_all.setStyleSheet("padding: 8px 14px;")
        btn_all.clicked.connect(self._select_all)
        ctl_row.addWidget(self.search_box, 1)
        ctl_row.addWidget(btn_boot)
        ctl_row.addWidget(btn_all)
        root.addLayout(ctl_row)

        # Category filter chips
        self.cat_btns = {}
        cat_row = QHBoxLayout()
        cat_row.setSpacing(8)
        for cat in ("All", "Core", "VBMeta", "Firmware", "Logical"):
            cb = GlowButton(cat)
            cb.setObjectName("SmallChipBtn")
            cb.setProperty("selected", cat == "All")
            cb.clicked.connect(lambda _, c=cat: self._set_cat(c))
            cat_row.addWidget(cb)
            self.cat_btns[cat] = cb
        cat_row.addStretch(1)
        root.addLayout(cat_row)

        self.lbl_status = QLabel("Inspecting ROM archive…")
        self.lbl_status.setStyleSheet("color: #8BD8B5; font-size: 12px; font-weight: 700;")
        root.addWidget(self.lbl_status)

        self.list_widget = QListWidget()
        self.list_widget.setFocusPolicy(Qt.NoFocus)
        self.list_widget.setSelectionMode(QAbstractItemView.NoSelection)
        self.list_widget.itemChanged.connect(self._on_item_changed)
        self.list_widget.itemClicked.connect(self._on_item_clicked)
        self._last_toggled_by_checkbox = False
        root.addWidget(self.list_widget, 1)

        # Main progress + active sub-bars
        self.ex_prog_box = OneUiBubbleFrame("InnerTile")
        self.ex_prog_box.setVisible(False)
        epl = QVBoxLayout(self.ex_prog_box)
        epl.setContentsMargins(12, 10, 12, 10)
        epl.setSpacing(6)
        ex_hdr, self.lbl_ex_main, self.lbl_ex_pct = make_prog_header("Extracting ROM", "#4ADE80", "#8BD8B5")
        self.pbar = PillProgressBar(height_px=10)
        epl.addLayout(ex_hdr)
        epl.addWidget(self.pbar)
        self.ex_sub_rows = []
        for _ in range(4):
            rw = QWidget()
            rw.setVisible(False)
            rl = QHBoxLayout(rw)
            rl.setContentsMargins(0, 2, 0, 0)
            rl.setSpacing(8)
            ln = QLabel("")
            ln.setFixedWidth(120)
            ln.setStyleSheet("color: #A7C4B5; font-size: 11px; font-weight: 700;")
            pw_b = PillProgressBar(height_px=6)
            lp = QLabel("0%")
            lp.setFixedWidth(36)
            lp.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
            lp.setStyleSheet("color: #8BD8B5; font-size: 11px; font-weight: 700;")
            rl.addWidget(ln)
            rl.addWidget(pw_b, 1)
            rl.addWidget(lp)
            epl.addWidget(rw)
            self.ex_sub_rows.append((rw, ln, pw_b, lp))
        root.addWidget(self.ex_prog_box)

        btm = QHBoxLayout()
        btm.setSpacing(12)
        btn_close = GlowButton("Cancel", glow_color="#8CA398")
        btn_close.clicked.connect(self._cancel_and_close)
        self.btn_extract = GlowButton("Extract Selected")
        self.btn_extract.setObjectName("PillPrimary")
        self.btn_extract.setEnabled(False)
        self.btn_extract.clicked.connect(self._start_extract)
        btm.addWidget(btn_close)
        btm.addStretch(1)
        btm.addWidget(self.btn_extract)
        root.addLayout(btm)

        signals.zip_inspected.connect(self._on_inspected)
        signals.selective_done.connect(self._on_extract_done)
        signals.extract_progress.connect(self._on_progress)
        self.finished.connect(self._cleanup_signals)

        animate_dialog_entrance(self, parent=parent, keep_size=True)
        QTimer.singleShot(0, lambda: threading.Thread(target=self._inspect_worker, daemon=True).start())

    def _cancel_and_close(self):
        self._cancelled = True
        self.reject()

    def _cleanup_signals(self, _res: int = 0):
        self._cancelled = True
        for sig, slot in (
            (self.signals.zip_inspected, self._on_inspected),
            (self.signals.selective_done, self._on_extract_done),
            (self.signals.extract_progress, self._on_progress),
        ):
            try:
                sig.disconnect(slot)
            except Exception:
                pass

    def _set_cat(self, cat: str):
        self.active_cat = cat
        for c, b in self.cat_btns.items():
            b.setProperty("selected", c == cat)
            b.style().unpolish(b)
            b.style().polish(b)
        self._refresh_list()

    def _inspect_worker(self):
        try:
            items = inspect_rom_archive(self.archive_path)
            self.signals.zip_inspected.emit(self.archive_path, items, "")
        except Exception as e:
            self.signals.zip_inspected.emit(self.archive_path, [], str(e))

    def _on_inspected(self, path: str, items: list, err: str):
        if path != self.archive_path:
            return
        if err:
            self.lbl_status.setText(f"Error: {err}")
            self.lbl_status.setStyleSheet("color: #F87171;")
            return
        self.entries = items
        self.lbl_status.setText(f"Found {len(items)} extractable partitions")
        self.btn_extract.setEnabled(len(items) > 0)
        self._refresh_list()

    def _on_item_changed(self, item: QListWidgetItem):
        e = item.data(Qt.UserRole)
        if e is None:
            return
        self._last_toggled_by_checkbox = True
        if item.checkState() == Qt.Checked:
            self.checked_ids.add(e.id)
        else:
            self.checked_ids.discard(e.id)

    def _on_item_clicked(self, item: QListWidgetItem):
        if self._last_toggled_by_checkbox:
            self._last_toggled_by_checkbox = False
            return
        e = item.data(Qt.UserRole)
        new_state = Qt.Unchecked if item.checkState() == Qt.Checked else Qt.Checked
        self.list_widget.blockSignals(True)
        item.setCheckState(new_state)
        self.list_widget.blockSignals(False)
        self.list_widget.setUpdatesEnabled(True)
        if e is not None:
            if new_state == Qt.Checked:
                self.checked_ids.add(e.id)
            else:
                self.checked_ids.discard(e.id)

    def _refresh_list(self):
        q = self.search_box.text().strip().lower()
        self.list_widget.setUpdatesEnabled(False)
        self.list_widget.blockSignals(True)
        self.list_widget.clear()
        for e in self.entries:
            if self.active_cat != "All" and e.category != self.active_cat:
                continue
            if q and q not in e.name.lower() and q not in e.output_file_name.lower():
                continue
            it = QListWidgetItem(f"{e.output_file_name}   •   {e.category}   •   {format_bytes(e.size_bytes)}")
            it.setData(Qt.UserRole, e)
            it.setFlags(it.flags() | Qt.ItemIsUserCheckable)
            it.setCheckState(Qt.Checked if e.id in self.checked_ids else Qt.Unchecked)
            self.list_widget.addItem(it)
        self.list_widget.blockSignals(False)
        self.list_widget.setUpdatesEnabled(True)

    def _select_root_preset(self):
        self.list_widget.blockSignals(True)
        for i in range(self.list_widget.count()):
            it = self.list_widget.item(i)
            e: ZipPartitionEntry = it.data(Qt.UserRole)
            if e.name.lower() in ("boot", "init_boot", "boot_a", "init_boot_a"):
                it.setCheckState(Qt.Checked)
                self.checked_ids.add(e.id)
        self.list_widget.blockSignals(False)
        self.list_widget.setUpdatesEnabled(True)

    def _select_all(self):
        self.list_widget.blockSignals(True)
        for i in range(self.list_widget.count()):
            it = self.list_widget.item(i)
            e: ZipPartitionEntry = it.data(Qt.UserRole)
            it.setCheckState(Qt.Checked)
            if e is not None:
                self.checked_ids.add(e.id)
        self.list_widget.blockSignals(False)
        self.list_widget.setUpdatesEnabled(True)

    def _pick_folder(self):
        d = QFileDialog.getExistingDirectory(self, "Choose Output Folder", self.out_dir)
        if d:
            self.out_dir = d
            self.lbl_folder.setText(f"Save to: {d}")

    def _on_progress(self, done: int, total: int, speed: float, label: str):
        if not self.ex_prog_box.isVisible():
            return
        pct = max(0, min(100, int((done * 100) / max(1, total))))
        self.pbar.setValue(pct)
        self.lbl_ex_main.setText(f"Extracting ROM  •  {speed:.1f} MB/s" if speed > 0.05 else "Extracting ROM")
        self.lbl_ex_pct.setText(f"{pct}%")
        workers_str = ""
        if "|" in label:
            parts = label.split("|")
            workers_str = parts[2].strip() if len(parts) > 2 else ""
        elif label:
            workers_str = f"{label.replace('.img', '')}:{pct}"
        worker_items = [w.strip() for w in workers_str.split(";") if ":" in w] if workers_str else []
        for i, (rw, ln, pw_b, lp) in enumerate(self.ex_sub_rows):
            if i < len(worker_items):
                wn, wp = worker_items[i].rsplit(":", 1)
                try:
                    w_pct = max(0, min(100, int(wp)))
                except ValueError:
                    w_pct = 0
                ln.setText(f"{wn}.img")
                pw_b.setValue(w_pct)
                lp.setText(f"{w_pct}%")
                rw.setVisible(True)
            else:
                rw.setVisible(False)

    def _start_extract(self):
        chosen = [e for e in self.entries if e.id in self.checked_ids]
        if not chosen:
            show_info_popup(self, "Select Partitions", "Check at least one .img partition to extract.")
            return
        self.btn_extract.setEnabled(False)
        self.ex_prog_box.setVisible(True)
        self.pbar.setValue(0)
        self.lbl_ex_main.setText("Extracting ROM")
        self.lbl_ex_pct.setText("0%")

        def run():
            try:
                files = extract_selected_partitions(
                    self.archive_path, chosen, self.out_dir,
                    progress_cb=lambda d, t, s, l: self.signals.extract_progress.emit(d, t, s, l),
                    cancel_flag=lambda: self._cancelled,
                )
                self.signals.selective_done.emit(files, "")
            except Exception as ex:
                self.signals.selective_done.emit([], str(ex))

        threading.Thread(target=run, daemon=True).start()

    def _on_extract_done(self, files: list, err: str):
        self.btn_extract.setEnabled(True)
        self.ex_prog_box.setVisible(False)
        if err:
            self.lbl_status.setText(f"Error: {err}")
            self.lbl_status.setStyleSheet("color: #FCA5A5; font-weight: 700;")
            return
        self.selected_files = files
        self.accept()


class LeafFlasherMainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Leaf Flasher — by sid_imp")
        self.setWindowFlags(Qt.Window)
        screen = QApplication.primaryScreen()
        avail = screen.availableGeometry() if screen else QRect(0, 0, 1280, 800)
        self.setMinimumSize(min(920, avail.width()), min(620, avail.height()))
        self.resize(avail.width(), avail.height())
        self.move(avail.topLeft())
        ico_path = resource_path(os.path.join("assets", "icon.ico"))
        png_path = resource_path(os.path.join("assets", "icon.png"))
        primary_icon = ico_path if sys.platform == "win32" else png_path
        fallback_icon = png_path if sys.platform == "win32" else ico_path
        if os.path.exists(primary_icon):
            self.setWindowIcon(QIcon(primary_icon))
        elif os.path.exists(fallback_icon):
            self.setWindowIcon(QIcon(fallback_icon))

        self.signals = UiSignals()
        self.current_mode = DeviceMode.DISCONNECTED
        self.current_info: Optional[DeviceInfo] = None
        self.busy_usb = False
        self._poll_in_flight = False
        self._busy_disconnect_misses = 0
        self._active_proc = [None]

        self.rom_source_path = ""
        self.rom_unpacked_dir = ""
        self.rom_items: List[RomPartitionItem] = []
        self.detected_script_path = ""
        self.script_steps = []
        self.script_caps = {}
        self.use_provided_script = False
        self.adb_dir = "/sdcard"
        self.adb_entries = []
        self.adb_clipboard = None
        self.wizard_step = 0
        self.plan_opts = FlashPlanOptions()
        self.is_paused = False
        self.is_cancelled = False
        self.flash_start_ts = 0.0
        self.last_failure_diag = {}
        self._wb_auto_timer = QTimer(self)
        self._wb_auto_timer.setSingleShot(True)
        self._wb_auto_timer.timeout.connect(self._dismiss_workspace_banner)

        self.single_img_path = ""
        self.single_target_part = "boot"
        self.sideload_zip_path = ""
        self._last_driver_report = None
        self._last_log_file = ""
        self._has_user_logs = False
        self._did_startup_fade = False

        self._dot_phase = False
        self.setWindowOpacity(0.0)
        self._build_ui()
        self._retranslate_ui()
        self._connect_signals()

        # Subtle device status dot pulse animation
        self._dot_timer = QTimer(self)
        self._dot_timer.timeout.connect(self._pulse_status_dot)
        self._dot_timer.start(850)

        self.usb_timer = QTimer(self)
        self.usb_timer.timeout.connect(self._poll_usb_async)
        self.usb_timer.start(2200)
        QTimer.singleShot(140, self._poll_usb_async)

    def showEvent(self, event):
        super().showEvent(event)
        hwnd = int(self.winId())
        enable_windows_dark_titlebar(hwnd)
        if not self._did_startup_fade:
            self._did_startup_fade = True
            self._fade_anim = QPropertyAnimation(self, b"windowOpacity", self)
            self._fade_anim.setDuration(180)
            self._fade_anim.setStartValue(0.0)
            self._fade_anim.setEndValue(1.0)
            self._fade_anim.setEasingCurve(QEasingCurve.OutCubic)
            self._fade_anim.start()
            QTimer.singleShot(450, self._maybe_show_startup_update_reminder)
            self._fade_anim.start()

    def closeEvent(self, event):
        self.is_cancelled = True
        try:
            self._dot_timer.stop()
            self.usb_timer.stop()
        except Exception:
            pass
        p = self._active_proc[0] if self._active_proc else None
        if p is not None and p.poll() is None:
            try:
                p.terminate()
            except Exception:
                pass
        super().closeEvent(event)

    def paintEvent(self, event):
        # Multi-stop AMOLED gradient matching Android Leaf Flasher Color.kt
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w, h = self.width(), self.height()

        diag = QLinearGradient(0, 0, w * 0.25, h)
        diag.setColorAt(0.0, QColor("#0A2218"))   # OneUiBgTop
        diag.setColorAt(0.26, QColor("#04110B"))  # OneUiBgUpperMid
        diag.setColorAt(0.62, QColor("#020504"))  # OneUiBgMid
        diag.setColorAt(1.0, QColor("#051114"))   # OneUiBgBottom
        p.fillRect(0, 0, w, h, QBrush(diag))

        top_glow = QRadialGradient(QPointF(w * 0.14, h * 0.08), max(w, h) * 0.55)
        top_glow.setColorAt(0.0, QColor(30, 212, 132, 34))   # OneUiTopGlow
        top_glow.setColorAt(1.0, QColor(30, 212, 132, 0))
        p.fillRect(0, 0, w, h, QBrush(top_glow))

        bot_glow = QRadialGradient(QPointF(w * 0.88, h * 0.92), max(w, h) * 0.55)
        bot_glow.setColorAt(0.0, QColor(56, 189, 248, 22))   # OneUiBottomGlow
        bot_glow.setColorAt(1.0, QColor(56, 189, 248, 0))
        p.fillRect(0, 0, w, h, QBrush(bot_glow))

    def _pulse_status_dot(self):
        self._dot_phase = not self._dot_phase
        if self.current_mode == DeviceMode.DISCONNECTED:
            self.status_dot.setStyleSheet(f"font-size: 14px; color: {'#EF4444' if self._dot_phase else '#7F1D1D'};")
        elif self.current_mode in (DeviceMode.RECONNECTING, DeviceMode.ADB_UNAUTHORIZED):
            self.status_dot.setStyleSheet(f"font-size: 14px; color: {'#F59E0B' if self._dot_phase else '#FCD34D'};")
        elif self.current_mode == DeviceMode.ADB_SIDELOAD:
            self.status_dot.setStyleSheet(f"font-size: 14px; color: {'#38BDF8' if self._dot_phase else '#7DD3FC'};")
        else:
            self.status_dot.setStyleSheet(f"font-size: 14px; color: {'#1ED484' if self._dot_phase else '#8BD8B5'};")

    def _build_ui(self):
        central = QWidget()
        self.setCentralWidget(central)
        outer_lay = QHBoxLayout(central)
        outer_lay.setSpacing(16)
        outer_lay.setContentsMargins(16, 14, 16, 14)

        # LEFT SIDEBAR (~30%): Exact Android Leaf Flasher Header + Status Card + Nav Panel + Leaves Log
        sidebar_frame = OneUiBubbleFrame("OneUiCard")
        sidebar_frame.setMinimumWidth(320)
        sidebar_frame.setMaximumWidth(400)
        sidebar_lay = QVBoxLayout(sidebar_frame)
        sidebar_lay.setSpacing(12)
        sidebar_lay.setContentsMargins(15, 14, 15, 14)

        # Exact Android Header: Clickable LeafLogo + Rounded Gradient "Leaf Flasher" + "by sid_imp" pill + 🌐 / ? / ↻ buttons
        hdr = QHBoxLayout()
        hdr.setSpacing(6)

        brand_wrap = QWidget()
        brand_wrap.setCursor(Qt.PointingHandCursor)
        brand_wrap.setToolTip("Click to check Leaf Flasher updates & release links")
        bw_lay = QHBoxLayout(brand_wrap)
        bw_lay.setContentsMargins(0, 0, 0, 0)
        bw_lay.setSpacing(6)
        bw_lay.addWidget(LeafLogoWidget(44))

        title_col = QVBoxLayout()
        title_col.setSpacing(3)
        lbl_app = GradientTextLabel(
            "Leaf Flasher",
            20,
            ["#DDF0E5", "#8BD8B5", "#34C488", "#47BDAD"],
            bold=True,
            letter_spacing=0.3,
        )
        title_col.addWidget(lbl_app)

        author_pill = QFrame()
        author_pill.setStyleSheet("background-color: #123022; border: none; border-radius: 10px;")
        ap_lay = QHBoxLayout(author_pill)
        ap_lay.setContentsMargins(9, 3, 10, 3)
        ap_lay.setSpacing(5)
        ap_dot = QLabel("●")
        ap_dot.setStyleSheet("font-size: 8px; color: #1ED484; background: transparent; border: none;")
        ap_txt = GradientTextLabel("by sid_imp", 11, ["#A2E3C4", "#33BF85", "#52C99A"], bold=True, letter_spacing=0.3)
        ap_txt.setFixedHeight(14)
        ap_txt.setMinimumWidth(68)
        ap_lay.addWidget(ap_dot)
        ap_lay.addWidget(ap_txt)
        ap_row = QHBoxLayout()
        ap_row.setContentsMargins(0, 0, 0, 0)
        ap_row.addWidget(author_pill)
        ap_row.addStretch(1)
        title_col.addLayout(ap_row)

        bw_lay.addLayout(title_col, 1)
        brand_wrap.mousePressEvent = lambda _e: self._show_update_reminder(manual=True)
        hdr.addWidget(brand_wrap, 1)

        self.btn_lang = GlowButton("", glow_color="#8BD8B5")
        self.btn_lang.setObjectName("HeaderCircleBtn")
        self.btn_lang.setIcon(svg_icon("globe", "#8BD8B5", 17))
        self.btn_lang.setIconSize(QSize(17, 17))
        self.btn_lang.setToolTip(tr("pc_select_language", "Choose App Language"))
        self.btn_lang.clicked.connect(lambda: self._open_language_picker(self.btn_lang))

        self.btn_tour = GlowButton("", glow_color="#8BD8B5")
        self.btn_tour.setObjectName("HeaderCircleBtn")
        self.btn_tour.setIcon(svg_icon("help", "#8BD8B5", 17))
        self.btn_tour.setIconSize(QSize(17, 17))
        self.btn_tour.setToolTip("Open App Guide")
        self.btn_tour.clicked.connect(lambda: self._show_tour(self.btn_tour))

        self.btn_refresh = GlowButton("", glow_color="#1ED484")
        self.btn_refresh.setObjectName("HeaderCircleBtn")
        self.btn_refresh.setIcon(svg_icon("refresh", "#1ED484", 17))
        self.btn_refresh.setIconSize(QSize(17, 17))
        self.btn_refresh.setToolTip("Refresh USB Connection")
        self.btn_refresh.clicked.connect(self._poll_usb_async)

        hdr.addWidget(self.btn_lang)
        hdr.addWidget(self.btn_tour)
        hdr.addWidget(self.btn_refresh)
        sidebar_lay.addLayout(hdr)

        # Device Status Card
        self.status_card = OneUiBubbleFrame("StatusCardRed")
        sc_lay = QHBoxLayout(self.status_card)
        sc_lay.setContentsMargins(15, 12, 15, 12)
        sc_lay.setSpacing(10)

        self.status_dot = QLabel("●")
        self.status_dot.setStyleSheet("font-size: 14px; color: #EF4444;")
        sc_lay.addWidget(self.status_dot)

        sc_txt = QVBoxLayout()
        sc_txt.setSpacing(2)
        self.lbl_dev_title = QLabel("No Phone Connected")
        self.lbl_dev_title.setStyleSheet("font-size: 14px; font-weight: 800; color: #F2F7F4;")
        self.lbl_dev_sub = QLabel("Plug in Fastboot or Sideload cable")
        self.lbl_dev_sub.setWordWrap(True)
        self.lbl_dev_sub.setStyleSheet("font-size: 11px; font-weight: 600; color: #9BB0A5;")
        sc_txt.addWidget(self.lbl_dev_title)
        sc_txt.addWidget(self.lbl_dev_sub)
        sc_lay.addLayout(sc_txt, 1)
        sidebar_lay.addWidget(self.status_card)

        self.btn_fix_driver = GlowButton("Fix USB Driver", glow_color="#F59E0B")
        self.btn_fix_driver.setObjectName("ChoiceBtn")
        self.btn_fix_driver.setIcon(svg_icon("warning", "#FCD34D", 16))
        self.btn_fix_driver.setIconSize(QSize(16, 16))
        self.btn_fix_driver.setVisible(False)
        self.btn_fix_driver.clicked.connect(self._fix_usb_driver)
        sidebar_lay.addWidget(self.btn_fix_driver)

        # OneUI Navigation Bubbles (crisp larger icons + clean tab names)
        nd_lay = QVBoxLayout()
        nd_lay.setContentsMargins(0, 0, 0, 0)
        nd_lay.setSpacing(10)

        self.nav_btns: List[GlowButton] = []
        nav_items = [
            ("Flasher", "home", False),
            ("Partition", "layers", False),
            ("Sideload", "sideload", True),
            ("Tools", "terminal", False),
            ("Files", "folder", False),
        ]
        for idx, (label, icon_name, is_cyan) in enumerate(nav_items):
            b = GlowButton(f"   {label}", glow_color="#38BDF8" if is_cyan else "#1ED484")
            b.setObjectName("NavRailBtnCyan" if is_cyan else "NavRailBtn")
            b.setProperty("active", idx == 0)
            b.setProperty("nav_icon_name", icon_name)
            b.setProperty("nav_is_cyan", is_cyan)
            init_color = "#042218" if idx == 0 else ("#38BDF8" if is_cyan else "#8BD8B5")
            b.setIcon(svg_icon(icon_name, init_color, 22))
            b.setIconSize(QSize(22, 22))
            b.clicked.connect(lambda _, i=idx: self._switch_tab(i))
            if idx == 4:
                b.setVisible(False)
            nd_lay.addWidget(b)
            self.nav_btns.append(b)
        sidebar_lay.addLayout(nd_lay)

        # Leaves Log Console directly below Navigation
        log_hdr = QHBoxLayout()
        log_hdr.setSpacing(6)
        self.lbl_log_title = QLabel("Leaves Log")
        self.lbl_log_title.setStyleSheet("font-weight: 800; color: #8BD8B5; font-size: 13px;")
        self.btn_copy_log = GlowButton("Copy", glow_color="#8BD8B5")
        self.btn_copy_log.setObjectName("SmallChipBtn")
        self.btn_copy_log.setIcon(svg_icon("copy", "#8BD8B5", 13))
        self.btn_copy_log.setIconSize(QSize(13, 13))
        self.btn_copy_log.clicked.connect(self._copy_log_to_clipboard)
        self.btn_clr_log = GlowButton("Clear", glow_color="#8CA398")
        self.btn_clr_log.setObjectName("SmallChipBtn")
        self.btn_clr_log.setIcon(svg_icon("clear", "#8CA398", 13))
        self.btn_clr_log.setIconSize(QSize(13, 13))
        self.btn_clr_log.clicked.connect(lambda: self.log_box.clear())
        log_hdr.addWidget(self.lbl_log_title)
        log_hdr.addStretch(1)
        log_hdr.addWidget(self.btn_copy_log)
        log_hdr.addWidget(self.btn_clr_log)
        sidebar_lay.addLayout(log_hdr)

        self.log_box = QPlainTextEdit()
        self.log_box.setObjectName("LogConsole")
        self.log_box.setReadOnly(True)
        self.log_box.setLineWrapMode(QPlainTextEdit.NoWrap)
        self.log_box.setPlainText(tr("pc_ready_log", "🍃 Ready — connect phone in Fastboot, Recovery, OS ADB, or Sideload mode."))
        sidebar_lay.addWidget(self.log_box, 1)

        outer_lay.addWidget(sidebar_frame, 3)

        # RIGHT WORKSPACE (~70%): Animated top completion banner + OneUI Workspace
        right_col = QVBoxLayout()
        right_col.setContentsMargins(0, 0, 0, 0)
        right_col.setSpacing(0)

        self.wb_wrap = QWidget()
        self.wb_wrap.setMaximumHeight(0)
        self.wb_wrap.setMinimumHeight(0)
        wb_wrap_lay = QVBoxLayout(self.wb_wrap)
        wb_wrap_lay.setContentsMargins(0, 0, 0, 8)
        wb_wrap_lay.setSpacing(0)

        self.workspace_banner = OneUiBubbleFrame("BannerOk")
        wb_lay = QHBoxLayout(self.workspace_banner)
        wb_lay.setContentsMargins(16, 10, 12, 10)
        wb_lay.setSpacing(12)
        self.wb_icon = QLabel()
        self.wb_icon.setStyleSheet("background: transparent; border: none;")
        self.wb_text = QLabel("")
        self.wb_text.setStyleSheet("font-size: 14px; font-weight: 800; background: transparent; border: none;")
        btn_wb_close = GlowButton("✕", glow_color="#8CA398")
        btn_wb_close.setObjectName("InfoBtn")
        btn_wb_close.clicked.connect(self._dismiss_workspace_banner)
        wb_lay.addWidget(self.wb_icon)
        wb_lay.addWidget(self.wb_text, 1)
        wb_lay.addWidget(btn_wb_close)
        wb_wrap_lay.addWidget(self.workspace_banner)
        right_col.addWidget(self.wb_wrap)

        self.stack = QStackedWidget()
        self.stack.addWidget(self._build_flasher_tab())
        self.stack.addWidget(self._build_partition_tab())
        self.stack.addWidget(self._build_sideload_tab())
        self.stack.addWidget(self._build_tools_tab())
        self.stack.addWidget(self._build_files_tab())
        right_col.addWidget(self.stack, 1)
        outer_lay.addLayout(right_col, 7)

    def _switch_tab(self, idx: int):
        prev = self.stack.currentIndex()
        self.stack.setCurrentIndex(idx)
        for i, b in enumerate(self.nav_btns):
            is_active = (i == idx)
            b.setProperty("active", is_active)
            icon_name = b.property("nav_icon_name")
            is_cyan = bool(b.property("nav_is_cyan"))
            if is_active:
                ic_col = "#041E2B" if is_cyan else "#042218"
            else:
                ic_col = "#38BDF8" if is_cyan else "#8BD8B5"
            b.setIcon(svg_icon(icon_name, ic_col, 22))
            b.update()
        w = self.stack.currentWidget()
        if w is not None and prev != idx:
            eff = QGraphicsOpacityEffect(w)
            w.setGraphicsEffect(eff)
            anim = QPropertyAnimation(eff, b"opacity", w)
            anim.setDuration(115)
            anim.setStartValue(0.82)
            anim.setEndValue(1.0)
            anim.setEasingCurve(QEasingCurve.OutCubic)
            anim.finished.connect(lambda: w.setGraphicsEffect(None))
            anim.start()

    def _show_workspace_banner(self, ok: bool, text: str):
        self._wb_auto_timer.stop()
        self.workspace_banner.setObjectName("BannerOk" if ok else "BannerErr")
        self.workspace_banner.update()
        if ok:
            self.wb_icon.setPixmap(svg_icon("check", "#1ED484", 22).pixmap(22, 22))
            self.wb_text.setStyleSheet("color: #4ADE80; font-size: 14px; font-weight: 800; background: transparent; border: none;")
            self.wb_text.setText(f"Success  •  {text}")
        else:
            self.wb_icon.setPixmap(svg_icon("error", "#EF4444", 22).pixmap(22, 22))
            self.wb_text.setStyleSheet("color: #FCA5A5; font-size: 14px; font-weight: 800; background: transparent; border: none;")
            self.wb_text.setText(f"Failed  •  {text}")
        cur_h = self.wb_wrap.maximumHeight()
        if cur_h != 64:
            self._wb_anim = QPropertyAnimation(self.wb_wrap, b"maximumHeight", self)
            self._wb_anim.setDuration(220)
            self._wb_anim.setStartValue(cur_h)
            self._wb_anim.setEndValue(64)
            self._wb_anim.setEasingCurve(QEasingCurve.OutCubic)
            self._wb_anim.start()
        self._wb_auto_timer.start(5000)

    def _dismiss_workspace_banner(self):
        self._wb_auto_timer.stop()
        cur_h = self.wb_wrap.maximumHeight()
        if cur_h <= 0:
            return
        self._wb_anim = QPropertyAnimation(self.wb_wrap, b"maximumHeight", self)
        self._wb_anim.setDuration(260)
        self._wb_anim.setStartValue(cur_h)
        self._wb_anim.setEndValue(0)
        self._wb_anim.setEasingCurve(QEasingCurve.OutCubic)
        self._wb_anim.start()

    def _make_scroll(self, inner: QWidget) -> QScrollArea:
        inner.setObjectName("ScrollContent")
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.viewport().setAutoFillBackground(False)
        scroll.setWidget(inner)
        return scroll

    # ---------------- FLASHER TAB ----------------
    def _build_flasher_tab(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setSpacing(10)
        lay.setContentsMargins(0, 0, 4, 0)

        # ROM Card
        rom_card = OneUiBubbleFrame("OneUiCard")
        rl = QVBoxLayout(rom_card)
        rl.setContentsMargins(16, 12, 16, 12)
        rl.setSpacing(8)

        rtop = QHBoxLayout()
        self.lbl_rom_card_title = QLabel("Choose ROM File or Folder")
        self.lbl_rom_card_title.setStyleSheet("font-size: 15px; font-weight: 800;")
        rtop.addWidget(self.lbl_rom_card_title)
        rtop.addStretch(1)
        self.btn_rom_files = GlowButton("Files (0)")
        self.btn_rom_files.setObjectName("RomFilesBtn")
        self.btn_rom_files.setProperty("ready", False)
        self.btn_rom_files.setIcon(svg_icon("factcheck", "#8CA398", 15))
        self.btn_rom_files.setIconSize(QSize(15, 15))
        self.btn_rom_files.setEnabled(False)
        self.btn_rom_files.clicked.connect(self._show_rom_files_dialog)
        rtop.addWidget(self.btn_rom_files)
        rl.addLayout(rtop)

        self.lbl_rom_path = QLabel("Pick a ROM .zip, payload.bin, or an extracted folder")
        self.lbl_rom_path.setStyleSheet("color: #8CA398; font-size: 12px; font-weight: 600;")
        rl.addWidget(self.lbl_rom_path)

        self.lbl_rom_verified = QLabel("")
        self.lbl_rom_verified.setVisible(False)
        self.lbl_rom_verified.setStyleSheet(
            "background-color: rgba(30, 212, 132, 0.14); "
            "border: 1px solid rgba(30, 212, 132, 0.42); "
            "border-radius: 12px; padding: 5px 11px; "
            "color: #4ADE80; font-size: 12px; font-weight: 800;"
        )
        rl.addWidget(self.lbl_rom_verified)

        rbtns = QHBoxLayout()
        rbtns.setSpacing(10)
        self.btn_pick_rom_zip = GlowButton("ROM .zip / payload.bin")
        self.btn_pick_rom_zip.setObjectName("ChoiceBtn")
        self.btn_pick_rom_zip.setIcon(svg_icon("archive", "#8BD8B5", 17))
        self.btn_pick_rom_zip.setIconSize(QSize(17, 17))
        self.btn_pick_rom_zip.clicked.connect(self._pick_rom_zip)
        self.btn_pick_rom_dir = GlowButton("ROM Folder")
        self.btn_pick_rom_dir.setObjectName("ChoiceBtn")
        self.btn_pick_rom_dir.setIcon(svg_icon("folder", "#8BD8B5", 17))
        self.btn_pick_rom_dir.setIconSize(QSize(17, 17))
        self.btn_pick_rom_dir.clicked.connect(self._pick_rom_folder)
        rbtns.addWidget(self.btn_pick_rom_zip, 1)
        rbtns.addWidget(self.btn_pick_rom_dir, 1)
        rl.addLayout(rbtns)

        # Unpacking live card (Main speed + right-aligned % + 2x2 sub-bars so everything fits)
        self.unpack_box = OneUiBubbleFrame("InnerTile")
        self.unpack_box.setVisible(False)
        ubl = QVBoxLayout(self.unpack_box)
        ubl.setContentsMargins(12, 9, 12, 9)
        ubl.setSpacing(6)
        unpack_hdr, self.lbl_unpack_detail, self.lbl_unpack_pct = make_prog_header(
            "Unpacking ROM", "#4ADE80", "#8BD8B5"
        )
        self.pbar_rom_extract = PillProgressBar(height_px=9)
        ubl.addLayout(unpack_hdr)
        ubl.addWidget(self.pbar_rom_extract)

        ugrid = QGridLayout()
        ugrid.setContentsMargins(0, 2, 0, 0)
        ugrid.setHorizontalSpacing(14)
        ugrid.setVerticalSpacing(4)
        self.unpack_worker_rows = []
        for idx in range(4):
            row_w = QWidget()
            row_w.setVisible(False)
            rl_w = QHBoxLayout(row_w)
            rl_w.setContentsMargins(0, 0, 0, 0)
            rl_w.setSpacing(7)
            lbl_n = QLabel("")
            lbl_n.setFixedWidth(104)
            lbl_n.setStyleSheet("color: #A7C4B5; font-size: 11px; font-weight: 700;")
            pbar_w = PillProgressBar(height_px=6)
            lbl_p = QLabel("0%")
            lbl_p.setFixedWidth(34)
            lbl_p.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
            lbl_p.setStyleSheet("color: #4ADE80; font-size: 11px; font-weight: 800;")
            rl_w.addWidget(lbl_n)
            rl_w.addWidget(pbar_w, 1)
            rl_w.addWidget(lbl_p)
            ugrid.addWidget(row_w, idx // 2, idx % 2)
            self.unpack_worker_rows.append((row_w, lbl_n, pbar_w, lbl_p))
        ubl.addLayout(ugrid)

        rl.addWidget(self.unpack_box)

        lay.addWidget(rom_card)

        # 4-Step Wizard Card
        wiz_card = OneUiBubbleFrame("OneUiCard")
        wl = QVBoxLayout(wiz_card)
        wl.setContentsMargins(16, 12, 16, 12)
        wl.setSpacing(9)

        # Provided Script Ready banner (shown instead of 4-way wizard when dev .bat/.sh handles slot & wipe)
        self.script_ready_card = OneUiBubbleFrame("StatusCardGreen")
        self.script_ready_card.setVisible(False)
        srl = QHBoxLayout(self.script_ready_card)
        srl.setContentsMargins(14, 12, 14, 12)
        srl.setSpacing(10)
        sr_col = QVBoxLayout()
        sr_col.setSpacing(3)
        self.lbl_script_ready_title = QLabel("Provided Flashing Script Ready")
        self.lbl_script_ready_title.setStyleSheet("color: #1ED484; font-size: 14px; font-weight: 800; background: transparent; border: none;")
        self.lbl_script_ready_sub = QLabel("")
        self.lbl_script_ready_sub.setWordWrap(True)
        self.lbl_script_ready_sub.setStyleSheet("color: #D6E6DE; font-size: 12px; font-weight: 600; background: transparent; border: none;")
        sr_col.addWidget(self.lbl_script_ready_title)
        sr_col.addWidget(self.lbl_script_ready_sub)
        self.btn_switch_to_4way = GlowButton("Use 4-Way Instead")
        self.btn_switch_to_4way.setObjectName("SmallChipBtn")
        self.btn_switch_to_4way.clicked.connect(lambda: self._set_use_provided_script(False))
        srl.addLayout(sr_col, 1)
        srl.addWidget(self.btn_switch_to_4way)
        wl.addWidget(self.script_ready_card)

        self.wiz_body_wrap = QWidget()
        wbl = QVBoxLayout(self.wiz_body_wrap)
        wbl.setContentsMargins(0, 0, 0, 0)
        wbl.setSpacing(9)

        # 5-step pill strip (1 Boot • 2 Wipe • 3 Files • 4 Verity • 5 Summary)
        strip_row = QHBoxLayout()
        strip_row.setSpacing(8)
        self.wiz_step_btns: List[GlowButton] = []
        for st_idx, st_lbl in enumerate(("Boot", "Wipe", "Files", "Verity", "Summary")):
            sb = GlowButton(f"{st_idx + 1}  {st_lbl}")
            sb.setObjectName("WizStepChip")
            sb.setProperty("state", "current" if st_idx == 0 else "future")
            sb.clicked.connect(lambda _, idx=st_idx: self._jump_wizard(idx))
            strip_row.addWidget(sb, 1)
            self.wiz_step_btns.append(sb)
        wbl.addLayout(strip_row)

        wh = QHBoxLayout()
        wh.setSpacing(10)
        self.lbl_wiz_badge = QLabel("STEP 1 OF 4  •  BOOT & RESTART")
        self.lbl_wiz_badge.setStyleSheet(
            "background-color: #123022; color: #1ED484; font-size: 10px; font-weight: 800; "
            "padding: 4px 10px; border-radius: 10px; border: 1px solid rgba(30,212,132,75);"
        )
        wh.addWidget(self.lbl_wiz_badge)
        self.lbl_wiz_title = QLabel("Where to install & restart")
        self.lbl_wiz_title.setStyleSheet("font-size: 16px; font-weight: 800;")
        wh.addWidget(self.lbl_wiz_title)
        wh.addStretch(1)
        wh.addWidget(make_info_btn("Explain this step", self._show_current_wizard_info))
        wbl.addLayout(wh)

        self.wiz_stack = QStackedWidget()

        # Step 0: Boot & Restart (Rich Choice Cards)
        s0 = QWidget()
        s0l = QVBoxLayout(s0)
        s0l.setContentsMargins(0, 0, 0, 0)
        s0l.setSpacing(8)
        self.lbl_slot_hdr = QLabel("Target Slot")
        self.lbl_slot_hdr.setStyleSheet("color: #A5C2B3; font-size: 12px; font-weight: 800;")
        s0l.addWidget(self.lbl_slot_hdr)
        slot_row = QHBoxLayout()
        slot_row.setSpacing(10)
        self.btn_wiz_slot_a = OneUiRichChoiceCard(
            "tune", "Slot A", "Flash onto active A partitions", tag="Recommended", accent_hex="#1ED484", badge_bg_hex="#123022"
        )
        self.btn_wiz_slot_b = OneUiRichChoiceCard(
            "layers", "Slot B", "Flash onto standby B partitions", tag="Secondary", accent_hex="#7CE8B7", badge_bg_hex="#123022"
        )
        self.btn_wiz_slot_ab = OneUiRichChoiceCard(
            "swap", "A + B", "Mirror critical images on both", tag="Dual Slot", accent_hex="#38BDF8", badge_bg_hex="#102530"
        )
        for mode, card_btn in (("a", self.btn_wiz_slot_a), ("b", self.btn_wiz_slot_b), ("ab", self.btn_wiz_slot_ab)):
            card_btn.clicked.connect(lambda m=mode: self._set_plan_slot(m))
            slot_row.addWidget(card_btn, 1)
        s0l.addLayout(slot_row)

        self.lbl_reb_hdr = QLabel("When Flashing Finishes")
        self.lbl_reb_hdr.setStyleSheet("color: #A5C2B3; font-size: 12px; font-weight: 800; margin-top: 2px;")
        s0l.addWidget(self.lbl_reb_hdr)
        reb_row = QHBoxLayout()
        reb_row.setSpacing(10)
        self.btn_reb_sys = OneUiRichChoiceCard(
            "power", "Restart Phone", "Boot straight into Android", tag="Recommended", accent_hex="#1ED484", badge_bg_hex="#123022"
        )
        self.btn_reb_bl = OneUiRichChoiceCard(
            "phone", "Bootloader", "Reboot back into fastboot", tag="Manual", accent_hex="#38BDF8", badge_bg_hex="#102530"
        )
        self.btn_reb_stay = OneUiRichChoiceCard(
            "reboot", "Reboot Recovery", "Boot straight into Recovery", tag="Recovery", accent_hex="#F59E0B", badge_bg_hex="#281D0D"
        )
        for rmode, card_btn in (("system", self.btn_reb_sys), ("bootloader", self.btn_reb_bl), ("recovery", self.btn_reb_stay)):
            card_btn.clicked.connect(lambda m=rmode: self._set_plan_reboot(m))
            reb_row.addWidget(card_btn, 1)
        s0l.addLayout(reb_row)
        self.lbl_wiz_preview_s0 = QLabel("")
        self.lbl_wiz_preview_s0.setStyleSheet(
            "background-color: #131E18; color: #8BD8B5; font-size: 11px; font-weight: 700; "
            "padding: 6px 12px; border-radius: 11px; border: 1px solid rgba(30,212,132,45);"
        )
        s0l.addWidget(self.lbl_wiz_preview_s0)
        self.wiz_stack.addWidget(s0)

        # Step 1: Wipe User Data (Rich Choice Cards)
        s1 = QWidget()
        s1l = QVBoxLayout(s1)
        s1l.setContentsMargins(0, 0, 0, 0)
        s1l.setSpacing(10)
        self.lbl_wipe_prompt = QLabel("Erase your old apps & data? Pick Yes when switching ROMs, or No when dirty-flashing an update.")
        self.lbl_wipe_prompt.setWordWrap(True)
        self.lbl_wipe_prompt.setStyleSheet("color: #9BB0A5; font-size: 12px; font-weight: 600;")
        s1l.addWidget(self.lbl_wipe_prompt)
        wrow = QHBoxLayout()
        wrow.setSpacing(12)
        self.btn_wipe_yes = OneUiRichChoiceCard(
            "delete_sweep", "Yes • Clean Flash",
            "Formats userdata & metadata cleanly for a new ROM install",
            tag="Wipe Data", accent_hex="#EF4444", badge_bg_hex="#281217",
        )
        self.btn_wipe_no = OneUiRichChoiceCard(
            "save", "No • Dirty Flash",
            "Keeps installed apps, photos, and settings intact",
            tag="Keep Data", accent_hex="#1ED484", badge_bg_hex="#123022",
        )
        self.btn_wipe_yes.clicked.connect(lambda: self._set_plan_wipe(True))
        self.btn_wipe_no.clicked.connect(lambda: self._set_plan_wipe(False))
        wrow.addWidget(self.btn_wipe_yes, 1)
        wrow.addWidget(self.btn_wipe_no, 1)
        s1l.addLayout(wrow)
        self.lbl_wiz_preview_s1 = QLabel("")
        self.lbl_wiz_preview_s1.setStyleSheet(
            "background-color: #131E18; color: #8BD8B5; font-size: 11px; font-weight: 700; "
            "padding: 6px 12px; border-radius: 11px; border: 1px solid rgba(30,212,132,45);"
        )
        s1l.addWidget(self.lbl_wiz_preview_s1)
        s1l.addStretch(1)
        self.wiz_stack.addWidget(s1)

        # Step 2: Extra Image Overrides (Rich Choice Cards)
        s2 = QWidget()
        s2l = QVBoxLayout(s2)
        s2l.setContentsMargins(0, 0, 0, 0)
        s2l.setSpacing(10)
        self.lbl_extra_prompt = QLabel("Attach super_empty.img, or a Magisk / KernelSU patched boot.img or init_boot.img:")
        self.lbl_extra_prompt.setWordWrap(True)
        self.lbl_extra_prompt.setStyleSheet("color: #9BB0A5; font-size: 12px; font-weight: 600;")
        s2l.addWidget(self.lbl_extra_prompt)
        ex_row = QHBoxLayout()
        ex_row.setSpacing(12)
        self.btn_add_extra_ex = OneUiRichChoiceCard(
            "note_add", "+ Pick .img Files",
            "Attach custom boot, init_boot, dtbo, or super_empty overrides",
            tag="Custom Override", accent_hex="#1ED484", badge_bg_hex="#123022",
        )
        self.btn_add_extra_ex.clicked.connect(self._add_extra_imgs)
        self.btn_clr_extra_ex = OneUiRichChoiceCard(
            "check", "Keep Default ROM",
            "Use verified stock images from the selected ROM package",
            tag="ROM Stock", accent_hex="#38BDF8", badge_bg_hex="#112430",
        )
        self.btn_clr_extra_ex.clicked.connect(self._clear_extra_imgs)
        ex_row.addWidget(self.btn_add_extra_ex, 1)
        ex_row.addWidget(self.btn_clr_extra_ex, 1)
        s2l.addLayout(ex_row)
        self.lbl_extra_list = QLabel("Selected right now: No extra files added yet")
        self.lbl_extra_list.setWordWrap(True)
        self.lbl_extra_list.setStyleSheet(
            "background-color: #131E18; color: #8BD8B5; font-size: 11px; font-weight: 700; "
            "padding: 6px 12px; border-radius: 11px; border: 1px solid rgba(30,212,132,45);"
        )
        s2l.addWidget(self.lbl_extra_list)

        # Port ROM cleanup: optional user-selected logical partition deletions in FastbootD
        del_wrap = OneUiBubbleFrame("InnerTile")
        dw_lay = QVBoxLayout(del_wrap)
        dw_lay.setContentsMargins(12, 8, 12, 8)
        dw_lay.setSpacing(6)
        self.lbl_del_logical_hdr = QLabel("Delete Unused Logical Partitions (Port ROMs Only):")
        self.lbl_del_logical_hdr.setStyleSheet("color: #F59E0B; font-size: 11px; font-weight: 800;")
        dw_lay.addWidget(self.lbl_del_logical_hdr)
        del_grid = QGridLayout()
        del_grid.setContentsMargins(0, 0, 0, 0)
        del_grid.setSpacing(5)
        self.logical_del_btns = {}
        for idx, lpart in enumerate(COMMON_DELETABLE_LOGICAL_PARTITIONS):
            db = GlowButton(lpart, glow_color="#F59E0B")
            db.setObjectName("SmallChipBtn")
            db.setProperty("selected", False)
            db.clicked.connect(lambda _, p=lpart: self._toggle_logical_delete(p))
            del_grid.addWidget(db, idx // 5, idx % 5)
            self.logical_del_btns[lpart] = db
        dw_lay.addLayout(del_grid)
        s2l.addWidget(del_wrap)
        s2l.addStretch(1)
        self.wiz_stack.addWidget(s2)

        # Step 3: dm-verity Verification (Rich Choice Cards)
        s3 = QWidget()
        s3l = QVBoxLayout(s3)
        s3l.setContentsMargins(0, 0, 0, 0)
        s3l.setSpacing(10)
        self.lbl_verity_prompt = QLabel("Disable dm-verity Verification? Pick Yes for Port ROMs or GSIs, Keep Default for official ROMs.")
        self.lbl_verity_prompt.setWordWrap(True)
        self.lbl_verity_prompt.setStyleSheet("color: #9BB0A5; font-size: 12px; font-weight: 600;")
        s3l.addWidget(self.lbl_verity_prompt)
        vrow = QHBoxLayout()
        vrow.setSpacing(12)
        self.btn_verity_yes = OneUiRichChoiceCard(
            "verified_user", "Yes • Disable Verity",
            "Adds --disable-verity --disable-verification on vbmeta partitions",
            tag="Port / GSI", accent_hex="#F59E0B", badge_bg_hex="#281D0D",
        )
        self.btn_verity_no = OneUiRichChoiceCard(
            "verified_user", "Keep Default Security",
            "Keeps standard Android Verified Boot checks enabled",
            tag="Official ROM", accent_hex="#1ED484", badge_bg_hex="#123022",
        )
        self.btn_verity_yes.clicked.connect(lambda: self._set_plan_verity(True))
        self.btn_verity_no.clicked.connect(lambda: self._set_plan_verity(False))
        vrow.addWidget(self.btn_verity_yes, 1)
        vrow.addWidget(self.btn_verity_no, 1)
        s3l.addLayout(vrow)
        self.lbl_wiz_preview_s3 = QLabel("")
        self.lbl_wiz_preview_s3.setStyleSheet(
            "background-color: #131E18; color: #8BD8B5; font-size: 11px; font-weight: 700; "
            "padding: 6px 12px; border-radius: 11px; border: 1px solid rgba(30,212,132,45);"
        )
        s3l.addWidget(self.lbl_wiz_preview_s3)
        s3l.addStretch(1)
        self.wiz_stack.addWidget(s3)

        # Step 4: Summary 2x2 Rich Tiles
        s4 = QWidget()
        s4g = QGridLayout(s4)
        s4g.setContentsMargins(0, 0, 0, 0)
        s4g.setSpacing(8)
        self.sum_btns: List[OneUiRichChoiceCard] = []
        sum_specs = [
            ("tune", "Boot & Restart", "#7CE8B7", "#123022"),
            ("delete_sweep", "Erase Data", "#1ED484", "#123022"),
            ("note_add", "Extra Files", "#7CE8B7", "#131B17"),
            ("verified_user", "dm-verity", "#1ED484", "#123022"),
        ]
        for idx, (s_ic, s_title, s_acc, s_bg) in enumerate(sum_specs):
            sb = OneUiRichChoiceCard(s_ic, s_title, "Tap to edit", tag="EDIT", accent_hex=s_acc, badge_bg_hex=s_bg, compact=True)
            sb.setSelected(True)
            sb.clicked.connect(lambda st=idx: self._jump_wizard(st))
            s4g.addWidget(sb, idx // 2, idx % 2)
            self.sum_btns.append(sb)
        self.wiz_stack.addWidget(s4)

        wbl.addWidget(self.wiz_stack)
        wl.addWidget(self.wiz_body_wrap)

        # Live non-panic flashing hints banner above progress bar
        self.flash_hints_box = OneUiBubbleFrame("StatusCardCyan")
        self.flash_hints_box.setVisible(False)
        fhl = QVBoxLayout(self.flash_hints_box)
        fhl.setContentsMargins(14, 9, 14, 9)
        fhl.setSpacing(3)
        self.lbl_flash_hint_title = QLabel("Keep USB Plugged In  •  Flashing Active")
        self.lbl_flash_hint_title.setStyleSheet("color: #38BDF8; font-size: 12px; font-weight: 800; background: transparent; border: none;")
        self.lbl_flash_hint_body = QLabel(
            "Do NOT unplug the USB cable or touch the phone power button. Screen restarts into FastbootD to flash system/vendor/product are 100% normal."
        )
        self.lbl_flash_hint_body.setWordWrap(True)
        self.lbl_flash_hint_body.setStyleSheet("color: #D6E6DE; font-size: 11px; font-weight: 600; background: transparent; border: none;")
        fhl.addWidget(self.lbl_flash_hint_title)
        fhl.addWidget(self.lbl_flash_hint_body)
        wl.addWidget(self.flash_hints_box)

        # Android-style dual progress box (Phase + Current % right + Sequence % right + MB/s)
        self.flash_prog_box = OneUiBubbleFrame("InnerTile")
        self.flash_prog_box.setVisible(False)
        fpl = QVBoxLayout(self.flash_prog_box)
        fpl.setContentsMargins(12, 9, 12, 9)
        fpl.setSpacing(5)
        self.lbl_flash_phase = QLabel("Phase: Bootloader  •  Preparing…")
        self.lbl_flash_phase.setStyleSheet("color: #4ADE80; font-size: 12px; font-weight: 800;")
        ff_hdr, self.lbl_flash_file, self.lbl_flash_file_pct = make_prog_header("This File", "#4ADE80", "#F2F7F4", left_px=12)
        self.pbar_flash_file = PillProgressBar(height_px=9)
        fo_hdr, self.lbl_flash_overall, self.lbl_flash_pct = make_prog_header("Overall Progress", "#1ED484", "#8BD8B5", left_px=12)
        self.pbar_flash = PillProgressBar(height_px=11)
        fpl.addWidget(self.lbl_flash_phase)
        fpl.addLayout(ff_hdr)
        fpl.addWidget(self.pbar_flash_file)
        fpl.addLayout(fo_hdr)
        fpl.addWidget(self.pbar_flash)
        wl.addWidget(self.flash_prog_box)

        # Interactive Fix-This-Error & Safe Same-Phase Continue card when interrupted/failed
        self.flash_fix_card = OneUiBubbleFrame("StatusCardAmber")
        self.flash_fix_card.setVisible(False)
        ffl = QVBoxLayout(self.flash_fix_card)
        ffl.setContentsMargins(14, 10, 14, 10)
        ffl.setSpacing(6)
        self.lbl_fix_title = QLabel("Flashing Interrupted")
        self.lbl_fix_title.setStyleSheet("color: #F59E0B; font-size: 13px; font-weight: 800; background: transparent; border: none;")
        self.lbl_fix_body = QLabel("")
        self.lbl_fix_body.setWordWrap(True)
        self.lbl_fix_body.setStyleSheet("color: #F2F7F4; font-size: 11px; font-weight: 600; background: transparent; border: none;")
        ffl.addWidget(self.lbl_fix_title)
        ffl.addWidget(self.lbl_fix_body)
        fix_btns = QHBoxLayout()
        fix_btns.setSpacing(8)
        self.btn_fix_auto_space = GlowButton("Fix Error: Auto-Free Logical Space", glow_color="#1ED484")
        self.btn_fix_auto_space.setObjectName("PillPrimary")
        self.btn_fix_auto_space.setVisible(False)
        self.btn_fix_auto_space.clicked.connect(self._auto_free_space)
        self.btn_fix_switch_fd = GlowButton("Fix Error: Switch to FastbootD", glow_color="#1ED484")
        self.btn_fix_switch_fd.setObjectName("PillPrimary")
        self.btn_fix_switch_fd.setVisible(False)
        self.btn_fix_switch_fd.clicked.connect(self._switch_fastbootd)
        self.btn_dismiss_fix = GlowButton("Dismiss")
        self.btn_dismiss_fix.clicked.connect(lambda: self.flash_fix_card.setVisible(False))
        fix_btns.addWidget(self.btn_fix_auto_space, 1)
        fix_btns.addWidget(self.btn_fix_switch_fd, 1)
        fix_btns.addWidget(self.btn_dismiss_fix)
        ffl.addLayout(fix_btns)
        wl.addWidget(self.flash_fix_card)

        wnav = QHBoxLayout()
        wnav.setSpacing(12)
        self.btn_wiz_back = GlowButton("Back")
        self.btn_wiz_back.clicked.connect(self._wiz_prev)
        self.btn_wiz_next = GlowButton("Continue")
        self.btn_wiz_next.setObjectName("PillPrimary")
        self.btn_wiz_next.clicked.connect(self._wiz_next)
        self.btn_start_flash = GlowButton("Start Flashing")
        self.btn_start_flash.setObjectName("PillPrimary")
        self.btn_start_flash.clicked.connect(self._start_rom_flash)
        self.btn_pause_flash = GlowButton("Pause")
        self.btn_pause_flash.setVisible(False)
        self.btn_pause_flash.clicked.connect(self._toggle_pause_flash)
        self.btn_cancel_flash = GlowButton("Cancel", glow_color="#EF4444")
        self.btn_cancel_flash.setObjectName("PillDanger")
        self.btn_cancel_flash.setVisible(False)
        self.btn_cancel_flash.clicked.connect(self._cancel_active_task)
        wnav.addWidget(self.btn_wiz_back)
        wnav.addStretch(1)
        wnav.addWidget(self.btn_wiz_next)
        wnav.addWidget(self.btn_start_flash)
        wnav.addWidget(self.btn_pause_flash)
        wnav.addWidget(self.btn_cancel_flash)
        wl.addLayout(wnav)

        lay.addWidget(wiz_card)
        lay.addStretch(1)
        self._refresh_wizard_ui()
        return self._make_scroll(w)

    # ---------------- PARTITION TAB ----------------
    def _build_partition_tab(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setSpacing(14)
        lay.setContentsMargins(0, 0, 6, 0)

        c1 = OneUiBubbleFrame("OneUiCard")
        l1 = QVBoxLayout(c1)
        l1.setContentsMargins(20, 18, 20, 18)
        l1.setSpacing(12)

        h1 = QHBoxLayout()
        self.lbl_single_title = QLabel("Flash One Image")
        self.lbl_single_title.setStyleSheet("font-size: 16px; font-weight: 800;")
        h1.addWidget(self.lbl_single_title)
        h1.addStretch(1)
        h1.addWidget(make_info_btn("Flash One File (.img)", lambda anchor: show_info_popup(
            self,
            tr("fg_flash_one_file_img", "Flash One File (.img)"),
            tr("fg_installs_just_one_img_file_like_boot_img_f", "Installs just one .img file—like boot.img for root or recovery.img—without touching the rest of your phone."),
            tr("fg_the_app_reads_the_filename_to_guess_the_ri", "The app reads the filename to guess the right place. Click Change to pick another."),
            anchor=anchor
        )))
        l1.addLayout(h1)

        self.lbl_single_file = QLabel("No .img file selected")
        self.lbl_single_file.setStyleSheet("color: #8CA398; font-size: 12px; font-weight: 600;")
        l1.addWidget(self.lbl_single_file)

        row_pick = QHBoxLayout()
        row_pick.setSpacing(12)
        self.btn_pick_img = GlowButton("  Pick .img File")
        self.btn_pick_img.setObjectName("ChoiceBtn")
        self.btn_pick_img.setIcon(svg_icon("folder", "#8BD8B5", 17))
        self.btn_pick_img.setIconSize(QSize(17, 17))
        self.btn_pick_img.clicked.connect(self._pick_single_img)
        self.lbl_single_target = QLabel("Target: boot")
        self.lbl_single_target.setStyleSheet("color: #8BD8B5; font-weight: 800; font-size: 13px;")
        self.btn_chg_part = GlowButton("Change")
        self.btn_chg_part.clicked.connect(self._change_single_partition)
        row_pick.addWidget(self.btn_pick_img)
        row_pick.addWidget(self.lbl_single_target)
        row_pick.addWidget(self.btn_chg_part)
        row_pick.addStretch(1)
        l1.addLayout(row_pick)

        self.chk_disable_avb = QCheckBox("Disable AVB (patch vbmeta flags)")
        self.chk_disable_avb.setVisible(False)
        l1.addWidget(self.chk_disable_avb)

        self.single_prog_wrap = QWidget()
        self.single_prog_wrap.setVisible(False)
        sp_lay = QVBoxLayout(self.single_prog_wrap)
        sp_lay.setContentsMargins(0, 0, 0, 0)
        sp_lay.setSpacing(5)
        sp_hdr, self.lbl_single_prog, self.lbl_single_pct = make_prog_header("Flashing", "#4ADE80", "#8BD8B5")
        self.pbar_single = PillProgressBar(height_px=10)
        sp_lay.addLayout(sp_hdr)
        sp_lay.addWidget(self.pbar_single)
        l1.addWidget(self.single_prog_wrap)

        single_act_row = QHBoxLayout()
        single_act_row.setSpacing(10)
        self.btn_flash_single = GlowButton("Flash Partition")
        self.btn_flash_single.setObjectName("PillPrimary")
        self.btn_flash_single.clicked.connect(self._start_single_flash)
        self.btn_cancel_single = GlowButton("Cancel", glow_color="#EF4444")
        self.btn_cancel_single.setObjectName("PillDanger")
        self.btn_cancel_single.setVisible(False)
        self.btn_cancel_single.clicked.connect(self._cancel_active_task)
        single_act_row.addWidget(self.btn_flash_single, 1)
        single_act_row.addWidget(self.btn_cancel_single)
        l1.addLayout(single_act_row)
        lay.addWidget(c1)

        c2 = OneUiBubbleFrame("OneUiCard")
        l2 = QVBoxLayout(c2)
        l2.setContentsMargins(20, 18, 20, 18)
        l2.setSpacing(12)

        h2 = QHBoxLayout()
        self.lbl_extract_title = QLabel("Extract 1 or more img from zip")
        self.lbl_extract_title.setStyleSheet("font-size: 16px; font-weight: 800;")
        h2.addWidget(self.lbl_extract_title)
        h2.addStretch(1)
        h2.addWidget(make_info_btn("Extract 1 or More .img from ZIP", lambda anchor: show_info_popup(
            self,
            tr("fg_extract_1_or_more_img_from_zip", "Extract 1 or More .img from ZIP"),
            tr("fg_reads_a_rom_zip_both_a_b_payload_bin_and_f", "Reads a ROM .zip (payload.bin or Fastboot) and pulls out only the .img files you check straight into Downloads/LeafFlasher."),
            tr("fg_tap_the_boot_init_boot_quick_button_inside", "Tap boot / init_boot inside the picker to grab root images in one click."),
            anchor=anchor
        )))
        l2.addLayout(h2)

        self.lbl_extract_sub = QLabel("Save boot, init_boot, dtbo… to Downloads/LeafFlasher for KernelSU / Magisk patching")
        self.lbl_extract_sub.setStyleSheet("color: #8CA398; font-size: 12px; font-weight: 600;")
        l2.addWidget(self.lbl_extract_sub)

        self.btn_pick_zip_ex = GlowButton("  Pick ROM .zip Archive")
        self.btn_pick_zip_ex.setObjectName("ChoiceBtn")
        self.btn_pick_zip_ex.setIcon(svg_icon("archive", "#8BD8B5", 17))
        self.btn_pick_zip_ex.setIconSize(QSize(17, 17))
        self.btn_pick_zip_ex.clicked.connect(self._open_zip_extractor)
        l2.addWidget(self.btn_pick_zip_ex)

        self.extracted_box = QVBoxLayout()
        self.extracted_box.setSpacing(8)
        l2.addLayout(self.extracted_box)
        lay.addWidget(c2)
        lay.addStretch(1)
        return self._make_scroll(w)

    # ---------------- ADB FILE MANAGER HANDLERS ----------------
    def _refresh_adb_files(self, path: Optional[str] = None):
        target = (path if path is not None else self.adb_dir).strip() or "/"
        target = "/" if target == "/" else target.rstrip("/")
        self.adb_dir = target
        self.files_path_input.setText(target)
        self.lbl_files_status.setText(f"Loading {target}…")

        def run():
            ok, entries, err = adb_list_dir(target)
            self.signals.files_loaded.emit(ok, entries, err)

        threading.Thread(target=run, daemon=True).start()

    def _on_adb_files_loaded(self, ok: bool, entries: list, err: str):
        self.files_list.setUpdatesEnabled(False)
        self.files_list.clear()
        if not ok:
            self.adb_entries = []
            self.files_list.setUpdatesEnabled(True)
            self.lbl_files_status.setText(f"✗ {err or 'Unable to list directory'}")
            return
        self.adb_entries = entries
        for ent in entries:
            is_dir = bool(ent["is_dir"])
            sz_txt = "Folder" if is_dir else format_bytes(int(ent["size"]))
            prefix = "📁" if is_dir else "📄"
            it = QListWidgetItem(f"{prefix}  {ent['name']}   ({sz_txt})")
            it.setData(Qt.UserRole, ent)
            it.setFlags(it.flags() | Qt.ItemIsUserCheckable)
            it.setCheckState(Qt.Unchecked)
            self.files_list.addItem(it)
        self.files_list.setUpdatesEnabled(True)
        self.lbl_files_status.setText(f"{len(entries)} item(s) in {self.adb_dir}")

    def _on_adb_files_op_done(self, ok: bool, msg: str):
        self._show_workspace_banner(ok, msg)
        self.signals.log.emit(("✓ " if ok else "✗ ") + msg)
        if ok and self.adb_clipboard and self.adb_clipboard[0] == "cut" and "Moved" in msg:
            self._adb_clear_clipboard()
        self._refresh_adb_files(self.adb_dir)

    def _adb_selected_entries(self) -> List[dict]:
        out = []
        for idx in range(self.files_list.count()):
            it = self.files_list.item(idx)
            if it.checkState() == Qt.Checked or it.isSelected():
                out.append(it.data(Qt.UserRole))
        return out

    def _adb_navigate_up(self):
        if self.adb_dir == "/":
            return
        parent = self.adb_dir.rsplit("/", 1)[0] or "/"
        self._refresh_adb_files(parent)

    def _on_adb_file_double_clicked(self, item: QListWidgetItem):
        ent = item.data(Qt.UserRole)
        if ent and ent.get("is_dir"):
            self._refresh_adb_files(str(ent["full_path"]))

    def _adb_select_all(self):
        for idx in range(self.files_list.count()):
            self.files_list.item(idx).setCheckState(Qt.Checked)

    def _adb_copy_selected(self):
        sel = self._adb_selected_entries()
        if not sel:
            return
        self.adb_clipboard = ("copy", [str(e["full_path"]) for e in sel])
        self.lbl_files_clip.setText(f"Copy {len(sel)} item(s) — open target folder and click Paste Here")
        self.files_clip_bar.setVisible(True)

    def _adb_cut_selected(self):
        sel = self._adb_selected_entries()
        if not sel:
            return
        self.adb_clipboard = ("cut", [str(e["full_path"]) for e in sel])
        self.lbl_files_clip.setText(f"Move {len(sel)} item(s) — open target folder and click Paste Here")
        self.files_clip_bar.setVisible(True)

    def _adb_clear_clipboard(self):
        self.adb_clipboard = None
        self.files_clip_bar.setVisible(False)

    def _adb_paste_here(self):
        if not self.adb_clipboard:
            return
        op, paths = self.adb_clipboard
        dest = self.adb_dir

        def run():
            ok_cnt = 0
            last_err = ""
            for p in paths:
                ok, msg = adb_copy(p, dest) if op == "copy" else adb_move(p, dest)
                if ok:
                    ok_cnt += 1
                else:
                    last_err = msg
            verb = "Copied" if op == "copy" else "Moved"
            if ok_cnt == len(paths):
                self.signals.files_op_done.emit(True, f"{verb} {ok_cnt} item(s) to {dest}")
            else:
                self.signals.files_op_done.emit(False, last_err or f"{verb} {ok_cnt}/{len(paths)} item(s)")

        threading.Thread(target=run, daemon=True).start()

    def _adb_new_folder(self):
        name, ok = QInputDialog.getText(self, "New Folder", "Folder name:")
        if not ok or not name.strip():
            return
        clean = name.strip().replace("/", "")
        target = f"/{clean}" if self.adb_dir == "/" else f"{self.adb_dir}/{clean}"

        def run():
            res_ok, msg = adb_mkdir(target)
            self.signals.files_op_done.emit(res_ok, f"Created {clean}" if res_ok else msg)

        threading.Thread(target=run, daemon=True).start()

    def _adb_write_file(self):
        name, ok = QInputDialog.getText(self, "Write New File", "Filename (e.g. notes.txt):")
        if not ok or not name.strip():
            return
        content, ok2 = QInputDialog.getMultiLineText(self, "Write File", f"Contents for {name.strip()}:")
        if not ok2:
            return
        clean = name.strip().replace("/", "")
        remote = f"/{clean}" if self.adb_dir == "/" else f"{self.adb_dir}/{clean}"

        def run():
            fd, tmp_p = tempfile.mkstemp(prefix="leaf_adb_write_")
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as fh:
                    fh.write(content)
                res_ok, msg = adb_push_file(tmp_p, remote)
                self.signals.files_op_done.emit(res_ok, f"Saved {clean}" if res_ok else msg)
            finally:
                try:
                    os.remove(tmp_p)
                except Exception:
                    pass

        threading.Thread(target=run, daemon=True).start()

    def _adb_rename_selected(self):
        sel = self._adb_selected_entries()
        if not sel:
            return
        ent = sel[0]
        new_name, ok = QInputDialog.getText(self, "Rename", "New name:", text=str(ent["name"]))
        if not ok or not new_name.strip():
            return
        clean = new_name.strip().replace("/", "")
        new_path = f"/{clean}" if self.adb_dir == "/" else f"{self.adb_dir}/{clean}"

        def run():
            res_ok, msg = adb_rename(str(ent["full_path"]), new_path)
            self.signals.files_op_done.emit(res_ok, f"Renamed to {clean}" if res_ok else msg)

        threading.Thread(target=run, daemon=True).start()

    def _adb_delete_selected(self):
        sel = self._adb_selected_entries()
        if not sel:
            return
        paths = [str(e["full_path"]) for e in sel]
        if not show_confirm_popup(
            self,
            f"Delete {len(paths)} item(s)?",
            "\n".join(paths[:8]),
            "Delete",
            "Cancel",
            caution=True,
        ):
            return

        def run():
            res_ok, msg = adb_delete(paths)
            self.signals.files_op_done.emit(res_ok, f"Deleted {len(paths)} item(s)" if res_ok else msg)

        threading.Thread(target=run, daemon=True).start()

    def _adb_upload_files(self):
        files, _ = QFileDialog.getOpenFileNames(self, "Upload Files to Device", "", "All Files (*.*)")
        if not files:
            return
        dest = self.adb_dir

        def run():
            ok_cnt = 0
            last_err = ""
            for fp in files:
                remote = f"/{os.path.basename(fp)}" if dest == "/" else f"{dest}/{os.path.basename(fp)}"
                res_ok, msg = adb_push_file(fp, remote)
                if res_ok:
                    ok_cnt += 1
                else:
                    last_err = msg
            self.signals.files_op_done.emit(ok_cnt == len(files), f"Uploaded {ok_cnt} file(s)" if ok_cnt == len(files) else last_err)

        threading.Thread(target=run, daemon=True).start()

    def _adb_download_selected(self):
        sel = [e for e in self._adb_selected_entries() if not e.get("is_dir")]
        if not sel:
            return
        ent = sel[0]
        save_to, _ = QFileDialog.getSaveFileName(self, "Download File", str(ent["name"]), "All Files (*.*)")
        if not save_to:
            return

        def run():
            res_ok, msg = adb_pull_file(str(ent["full_path"]), save_to)
            self.signals.files_op_done.emit(res_ok, f"Downloaded {ent['name']}" if res_ok else msg)

        threading.Thread(target=run, daemon=True).start()

    # ---------------- ADB FILES TAB (ZArchiver-Style Explorer) ----------------
    def _build_files_tab(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setSpacing(12)
        lay.setContentsMargins(0, 0, 6, 0)

        c1 = OneUiBubbleFrame("OneUiCard")
        l1 = QVBoxLayout(c1)
        l1.setContentsMargins(18, 16, 18, 16)
        l1.setSpacing(10)

        hdr = QHBoxLayout()
        lbl_t = QLabel("Device File Manager (ADB / Recovery)")
        lbl_t.setStyleSheet("font-size: 16px; font-weight: 800; color: #F2F7F4;")
        hdr.addWidget(lbl_t, 1)
        btn_up = GlowButton("Up")
        btn_up.setObjectName("SmallChipBtn")
        btn_up.clicked.connect(self._adb_navigate_up)
        btn_ref = GlowButton("Refresh", glow_color="#1ED484")
        btn_ref.setObjectName("SmallChipBtn")
        btn_ref.clicked.connect(lambda: self._refresh_adb_files(self.files_path_input.text()))
        hdr.addWidget(btn_up)
        hdr.addWidget(btn_ref)
        l1.addLayout(hdr)

        # Quick storage chips
        qrow = QHBoxLayout()
        qrow.setSpacing(6)
        for qp in ("/sdcard", "/sdcard/Download", "/", "/tmp", "/data/local/tmp"):
            qb = GlowButton(qp)
            qb.setObjectName("SmallChipBtn")
            qb.clicked.connect(lambda _, p=qp: self._refresh_adb_files(p))
            qrow.addWidget(qb)
        qrow.addStretch(1)
        l1.addLayout(qrow)

        # Path bar
        prow = QHBoxLayout()
        prow.setSpacing(8)
        self.files_path_input = QLineEdit("/sdcard")
        self.files_path_input.returnPressed.connect(lambda: self._refresh_adb_files(self.files_path_input.text()))
        btn_go = GlowButton("Go", glow_color="#1ED484")
        btn_go.setObjectName("SmallChipBtn")
        btn_go.clicked.connect(lambda: self._refresh_adb_files(self.files_path_input.text()))
        prow.addWidget(self.files_path_input, 1)
        prow.addWidget(btn_go)
        l1.addLayout(prow)

        # Sticky ZArchiver-style Clipboard Banner
        self.files_clip_bar = OneUiBubbleFrame("StatusCardGreen")
        self.files_clip_bar.setVisible(False)
        fcl = QHBoxLayout(self.files_clip_bar)
        fcl.setContentsMargins(12, 8, 12, 8)
        fcl.setSpacing(8)
        self.lbl_files_clip = QLabel("")
        self.lbl_files_clip.setStyleSheet("color: #F2F7F4; font-size: 12px; font-weight: 800; background: transparent; border: none;")
        btn_paste = GlowButton("Paste Here", glow_color="#1ED484")
        btn_paste.setObjectName("PillPrimary")
        btn_paste.clicked.connect(self._adb_paste_here)
        btn_clip_clr = GlowButton("Clear")
        btn_clip_clr.setObjectName("SmallChipBtn")
        btn_clip_clr.clicked.connect(self._adb_clear_clipboard)
        fcl.addWidget(self.lbl_files_clip, 1)
        fcl.addWidget(btn_paste)
        fcl.addWidget(btn_clip_clr)
        l1.addWidget(self.files_clip_bar)

        # ZArchiver-style Action Bar
        arow = QHBoxLayout()
        arow.setSpacing(6)
        for label, fn in (
            ("+ Folder", self._adb_new_folder),
            ("+ Write File", self._adb_write_file),
            ("Upload", self._adb_upload_files),
            ("Copy", self._adb_copy_selected),
            ("Cut", self._adb_cut_selected),
            ("Rename", self._adb_rename_selected),
            ("Download", self._adb_download_selected),
            ("Delete", self._adb_delete_selected),
            ("Select All", self._adb_select_all),
        ):
            ab = GlowButton(label, glow_color="#EF4444" if label == "Delete" else "#1ED484")
            ab.setObjectName("SmallChipBtn")
            ab.clicked.connect(fn)
            arow.addWidget(ab)
        arow.addStretch(1)
        l1.addLayout(arow)

        self.files_list = QListWidget()
        self.files_list.setMinimumHeight(340)
        self.files_list.setSpacing(4)
        self.files_list.setStyleSheet(
            "QListWidget { background-color: #0B120F; border: 1px solid #1F3029; border-radius: 16px; padding: 8px; }"
            "QListWidget::item { color: #F2F7F4; padding: 7px 10px; border-radius: 10px; font-weight: 700; }"
            "QListWidget::item:selected { background-color: #123022; color: #7CE8B7; }"
        )
        self.files_list.itemDoubleClicked.connect(self._on_adb_file_double_clicked)
        l1.addWidget(self.files_list, 1)

        self.lbl_files_status = QLabel("Connect phone in Recovery ADB or USB Debugging to browse files.")
        self.lbl_files_status.setStyleSheet("color: #9BB0A5; font-size: 11px; font-weight: 600;")
        l1.addWidget(self.lbl_files_status)

        lay.addWidget(c1, 1)
        return self._make_scroll(w)

    # ---------------- SIDELOAD TAB ----------------
    def _build_sideload_tab(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setSpacing(14)
        lay.setContentsMargins(0, 0, 6, 0)

        c1 = OneUiBubbleFrame("OneUiCard")
        l1 = QVBoxLayout(c1)
        l1.setContentsMargins(20, 18, 20, 18)
        l1.setSpacing(12)

        h1 = QHBoxLayout()
        self.lbl_sideload_title = QLabel("ADB Sideload")
        self.lbl_sideload_title.setStyleSheet("font-size: 16px; font-weight: 800;")
        h1.addWidget(self.lbl_sideload_title)
        h1.addStretch(1)
        h1.addWidget(make_info_btn("ADB Sideload", lambda anchor: show_info_popup(
            self,
            tr("fg_adb_sideload_recovery_zip", "ADB Sideload (Recovery ZIP)"),
            tr("fg_sends_a_zip_add_on_like_gapps_magisk_or_an", "Sends a .zip add-on (like GApps, Magisk, or an OTA update) straight into your phone's Recovery."),
            tr("fg_on_the_phone_enter_recovery_apply_update_a", "On the phone, enter Recovery -> Apply update -> Apply from ADB before clicking Start."),
            anchor=anchor
        )))
        l1.addLayout(h1)

        self.lbl_sideload_zip = QLabel("No recovery .zip selected")
        self.lbl_sideload_zip.setStyleSheet("color: #8CA398; font-size: 12px; font-weight: 600;")
        l1.addWidget(self.lbl_sideload_zip)

        self.btn_pick_sl = GlowButton("  Pick .zip Package", glow_color="#38BDF8")
        self.btn_pick_sl.setObjectName("ChoiceBtn")
        self.btn_pick_sl.setIcon(svg_icon("archive", "#38BDF8", 17))
        self.btn_pick_sl.setIconSize(QSize(17, 17))
        self.btn_pick_sl.clicked.connect(self._pick_sideload_zip)
        l1.addWidget(self.btn_pick_sl)

        self.lbl_quick_rec = QLabel("Quick Recovery Actions")
        self.lbl_quick_rec.setStyleSheet("font-size: 13px; font-weight: 700; color: #9BB0A5;")
        l1.addWidget(self.lbl_quick_rec)

        self.adb_quick_btns = []
        qrow = QHBoxLayout()
        qrow.setSpacing(12)
        for label, target in (("Enter Sideload", "sideload"), ("Reboot Recovery", "recovery"), ("Reboot System", "")):
            b = GlowButton(label, glow_color="#38BDF8")
            b.setObjectName("ChoiceBtn")
            b.clicked.connect(lambda _, t=target: self._adb_reboot(t))
            qrow.addWidget(b)
            self.adb_quick_btns.append(b)
        l1.addLayout(qrow)

        self.sl_prog_wrap = QWidget()
        self.sl_prog_wrap.setVisible(False)
        slp_lay = QVBoxLayout(self.sl_prog_wrap)
        slp_lay.setContentsMargins(0, 0, 0, 0)
        slp_lay.setSpacing(5)
        slp_hdr, self.lbl_sideload_prog, self.lbl_sideload_pct = make_prog_header("Sending package…", "#38BDF8", "#7DD3FC")
        self.pbar_sideload = PillProgressBar(height_px=10, fill_color="#38BDF8")
        slp_lay.addLayout(slp_hdr)
        slp_lay.addWidget(self.pbar_sideload)
        l1.addWidget(self.sl_prog_wrap)

        sl_act_row = QHBoxLayout()
        sl_act_row.setSpacing(10)
        self.btn_start_sideload = GlowButton("Start ADB Sideload", glow_color="#38BDF8")
        self.btn_start_sideload.setObjectName("PillCyan")
        self.btn_start_sideload.clicked.connect(self._start_sideload)
        self.btn_cancel_sideload = GlowButton("Cancel", glow_color="#EF4444")
        self.btn_cancel_sideload.setObjectName("PillDanger")
        self.btn_cancel_sideload.setVisible(False)
        self.btn_cancel_sideload.clicked.connect(self._cancel_active_task)
        sl_act_row.addWidget(self.btn_start_sideload, 1)
        sl_act_row.addWidget(self.btn_cancel_sideload)
        l1.addLayout(sl_act_row)

        lay.addWidget(c1)
        lay.addStretch(1)
        return self._make_scroll(w)

    # ---------------- ADB FILE MANAGER HANDLERS ----------------
    def _refresh_adb_files(self, path: Optional[str] = None):
        target = (path if path is not None else self.adb_dir).strip() or "/"
        target = "/" if target == "/" else target.rstrip("/")
        self.adb_dir = target
        self.files_path_input.setText(target)
        self.lbl_files_status.setText(f"Loading {target}…")

        def run():
            ok, entries, err = adb_list_dir(target)
            self.signals.files_loaded.emit(ok, entries, err)

        threading.Thread(target=run, daemon=True).start()

    def _on_adb_files_loaded(self, ok: bool, entries: list, err: str):
        self.files_list.setUpdatesEnabled(False)
        self.files_list.clear()
        if not ok:
            self.adb_entries = []
            self.files_list.setUpdatesEnabled(True)
            self.lbl_files_status.setText(f"✗ {err or 'Unable to list directory'}")
            return
        self.adb_entries = entries
        for ent in entries:
            is_dir = bool(ent["is_dir"])
            sz_txt = "Folder" if is_dir else format_bytes(int(ent["size"]))
            prefix = "📁" if is_dir else "📄"
            it = QListWidgetItem(f"{prefix}  {ent['name']}   ({sz_txt})")
            it.setData(Qt.UserRole, ent)
            it.setFlags(it.flags() | Qt.ItemIsUserCheckable)
            it.setCheckState(Qt.Unchecked)
            self.files_list.addItem(it)
        self.files_list.setUpdatesEnabled(True)
        self.lbl_files_status.setText(f"{len(entries)} item(s) in {self.adb_dir}")

    def _on_adb_files_op_done(self, ok: bool, msg: str):
        self._show_workspace_banner(ok, msg)
        self.signals.log.emit(("✓ " if ok else "✗ ") + msg)
        if ok and self.adb_clipboard and self.adb_clipboard[0] == "cut" and "Moved" in msg:
            self._adb_clear_clipboard()
        self._refresh_adb_files(self.adb_dir)

    def _adb_selected_entries(self) -> List[dict]:
        out = []
        for idx in range(self.files_list.count()):
            it = self.files_list.item(idx)
            if it.checkState() == Qt.Checked or it.isSelected():
                out.append(it.data(Qt.UserRole))
        return out

    def _adb_navigate_up(self):
        if self.adb_dir == "/":
            return
        parent = self.adb_dir.rsplit("/", 1)[0] or "/"
        self._refresh_adb_files(parent)

    def _on_adb_file_double_clicked(self, item: QListWidgetItem):
        ent = item.data(Qt.UserRole)
        if ent and ent.get("is_dir"):
            self._refresh_adb_files(str(ent["full_path"]))

    def _adb_select_all(self):
        for idx in range(self.files_list.count()):
            self.files_list.item(idx).setCheckState(Qt.Checked)

    def _adb_copy_selected(self):
        sel = self._adb_selected_entries()
        if not sel:
            return
        self.adb_clipboard = ("copy", [str(e["full_path"]) for e in sel])
        self.lbl_files_clip.setText(f"Copy {len(sel)} item(s) — open target folder and click Paste Here")
        self.files_clip_bar.setVisible(True)

    def _adb_cut_selected(self):
        sel = self._adb_selected_entries()
        if not sel:
            return
        self.adb_clipboard = ("cut", [str(e["full_path"]) for e in sel])
        self.lbl_files_clip.setText(f"Move {len(sel)} item(s) — open target folder and click Paste Here")
        self.files_clip_bar.setVisible(True)

    def _adb_clear_clipboard(self):
        self.adb_clipboard = None
        self.files_clip_bar.setVisible(False)

    def _adb_paste_here(self):
        if not self.adb_clipboard:
            return
        op, paths = self.adb_clipboard
        dest = self.adb_dir

        def run():
            ok_cnt = 0
            last_err = ""
            for p in paths:
                ok, msg = adb_copy(p, dest) if op == "copy" else adb_move(p, dest)
                if ok:
                    ok_cnt += 1
                else:
                    last_err = msg
            verb = "Copied" if op == "copy" else "Moved"
            if ok_cnt == len(paths):
                self.signals.files_op_done.emit(True, f"{verb} {ok_cnt} item(s) to {dest}")
            else:
                self.signals.files_op_done.emit(False, last_err or f"{verb} {ok_cnt}/{len(paths)} item(s)")

        threading.Thread(target=run, daemon=True).start()

    def _adb_new_folder(self):
        name, ok = QInputDialog.getText(self, "New Folder", "Folder name:")
        if not ok or not name.strip():
            return
        clean = name.strip().replace("/", "")
        target = f"/{clean}" if self.adb_dir == "/" else f"{self.adb_dir}/{clean}"

        def run():
            res_ok, msg = adb_mkdir(target)
            self.signals.files_op_done.emit(res_ok, f"Created {clean}" if res_ok else msg)

        threading.Thread(target=run, daemon=True).start()

    def _adb_write_file(self):
        name, ok = QInputDialog.getText(self, "Write New File", "Filename (e.g. notes.txt):")
        if not ok or not name.strip():
            return
        content, ok2 = QInputDialog.getMultiLineText(self, "Write File", f"Contents for {name.strip()}:")
        if not ok2:
            return
        clean = name.strip().replace("/", "")
        remote = f"/{clean}" if self.adb_dir == "/" else f"{self.adb_dir}/{clean}"

        def run():
            fd, tmp_p = tempfile.mkstemp(prefix="leaf_adb_write_")
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as fh:
                    fh.write(content)
                res_ok, msg = adb_push_file(tmp_p, remote)
                self.signals.files_op_done.emit(res_ok, f"Saved {clean}" if res_ok else msg)
            finally:
                try:
                    os.remove(tmp_p)
                except Exception:
                    pass

        threading.Thread(target=run, daemon=True).start()

    def _adb_rename_selected(self):
        sel = self._adb_selected_entries()
        if not sel:
            return
        ent = sel[0]
        new_name, ok = QInputDialog.getText(self, "Rename", "New name:", text=str(ent["name"]))
        if not ok or not new_name.strip():
            return
        clean = new_name.strip().replace("/", "")
        new_path = f"/{clean}" if self.adb_dir == "/" else f"{self.adb_dir}/{clean}"

        def run():
            res_ok, msg = adb_rename(str(ent["full_path"]), new_path)
            self.signals.files_op_done.emit(res_ok, f"Renamed to {clean}" if res_ok else msg)

        threading.Thread(target=run, daemon=True).start()

    def _adb_delete_selected(self):
        sel = self._adb_selected_entries()
        if not sel:
            return
        paths = [str(e["full_path"]) for e in sel]
        if not show_confirm_popup(
            self,
            f"Delete {len(paths)} item(s)?",
            "\n".join(paths[:8]),
            "Delete",
            "Cancel",
            caution=True,
        ):
            return

        def run():
            res_ok, msg = adb_delete(paths)
            self.signals.files_op_done.emit(res_ok, f"Deleted {len(paths)} item(s)" if res_ok else msg)

        threading.Thread(target=run, daemon=True).start()

    def _adb_upload_files(self):
        files, _ = QFileDialog.getOpenFileNames(self, "Upload Files to Device", "", "All Files (*.*)")
        if not files:
            return
        dest = self.adb_dir

        def run():
            ok_cnt = 0
            last_err = ""
            for fp in files:
                remote = f"/{os.path.basename(fp)}" if dest == "/" else f"{dest}/{os.path.basename(fp)}"
                res_ok, msg = adb_push_file(fp, remote)
                if res_ok:
                    ok_cnt += 1
                else:
                    last_err = msg
            self.signals.files_op_done.emit(ok_cnt == len(files), f"Uploaded {ok_cnt} file(s)" if ok_cnt == len(files) else last_err)

        threading.Thread(target=run, daemon=True).start()

    def _adb_download_selected(self):
        sel = [e for e in self._adb_selected_entries() if not e.get("is_dir")]
        if not sel:
            return
        ent = sel[0]
        save_to, _ = QFileDialog.getSaveFileName(self, "Download File", str(ent["name"]), "All Files (*.*)")
        if not save_to:
            return

        def run():
            res_ok, msg = adb_pull_file(str(ent["full_path"]), save_to)
            self.signals.files_op_done.emit(res_ok, f"Downloaded {ent['name']}" if res_ok else msg)

        threading.Thread(target=run, daemon=True).start()

    # ---------------- ADB FILES TAB (ZArchiver-Style Explorer) ----------------
    def _build_files_tab(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setSpacing(12)
        lay.setContentsMargins(0, 0, 6, 0)

        c1 = OneUiBubbleFrame("OneUiCard")
        l1 = QVBoxLayout(c1)
        l1.setContentsMargins(18, 16, 18, 16)
        l1.setSpacing(10)

        hdr = QHBoxLayout()
        lbl_t = QLabel("Device File Manager (ADB / Recovery)")
        lbl_t.setStyleSheet("font-size: 16px; font-weight: 800; color: #F2F7F4;")
        hdr.addWidget(lbl_t, 1)
        btn_up = GlowButton("Up")
        btn_up.setObjectName("SmallChipBtn")
        btn_up.clicked.connect(self._adb_navigate_up)
        btn_ref = GlowButton("Refresh", glow_color="#1ED484")
        btn_ref.setObjectName("SmallChipBtn")
        btn_ref.clicked.connect(lambda: self._refresh_adb_files(self.files_path_input.text()))
        hdr.addWidget(btn_up)
        hdr.addWidget(btn_ref)
        l1.addLayout(hdr)

        # Quick storage chips
        qrow = QHBoxLayout()
        qrow.setSpacing(6)
        for qp in ("/sdcard", "/sdcard/Download", "/", "/tmp", "/data/local/tmp"):
            qb = GlowButton(qp)
            qb.setObjectName("SmallChipBtn")
            qb.clicked.connect(lambda _, p=qp: self._refresh_adb_files(p))
            qrow.addWidget(qb)
        qrow.addStretch(1)
        l1.addLayout(qrow)

        # Path bar
        prow = QHBoxLayout()
        prow.setSpacing(8)
        self.files_path_input = QLineEdit("/sdcard")
        self.files_path_input.returnPressed.connect(lambda: self._refresh_adb_files(self.files_path_input.text()))
        btn_go = GlowButton("Go", glow_color="#1ED484")
        btn_go.setObjectName("SmallChipBtn")
        btn_go.clicked.connect(lambda: self._refresh_adb_files(self.files_path_input.text()))
        prow.addWidget(self.files_path_input, 1)
        prow.addWidget(btn_go)
        l1.addLayout(prow)

        # Sticky ZArchiver-style Clipboard Banner
        self.files_clip_bar = OneUiBubbleFrame("StatusCardGreen")
        self.files_clip_bar.setVisible(False)
        fcl = QHBoxLayout(self.files_clip_bar)
        fcl.setContentsMargins(12, 8, 12, 8)
        fcl.setSpacing(8)
        self.lbl_files_clip = QLabel("")
        self.lbl_files_clip.setStyleSheet("color: #F2F7F4; font-size: 12px; font-weight: 800; background: transparent; border: none;")
        btn_paste = GlowButton("Paste Here", glow_color="#1ED484")
        btn_paste.setObjectName("PillPrimary")
        btn_paste.clicked.connect(self._adb_paste_here)
        btn_clip_clr = GlowButton("Clear")
        btn_clip_clr.setObjectName("SmallChipBtn")
        btn_clip_clr.clicked.connect(self._adb_clear_clipboard)
        fcl.addWidget(self.lbl_files_clip, 1)
        fcl.addWidget(btn_paste)
        fcl.addWidget(btn_clip_clr)
        l1.addWidget(self.files_clip_bar)

        # ZArchiver-style Action Bar
        arow = QHBoxLayout()
        arow.setSpacing(6)
        for label, fn in (
            ("+ Folder", self._adb_new_folder),
            ("+ Write File", self._adb_write_file),
            ("Upload", self._adb_upload_files),
            ("Copy", self._adb_copy_selected),
            ("Cut", self._adb_cut_selected),
            ("Rename", self._adb_rename_selected),
            ("Download", self._adb_download_selected),
            ("Delete", self._adb_delete_selected),
            ("Select All", self._adb_select_all),
        ):
            ab = GlowButton(label, glow_color="#EF4444" if label == "Delete" else "#1ED484")
            ab.setObjectName("SmallChipBtn")
            ab.clicked.connect(fn)
            arow.addWidget(ab)
        arow.addStretch(1)
        l1.addLayout(arow)

        self.files_list = QListWidget()
        self.files_list.setMinimumHeight(340)
        self.files_list.setSpacing(4)
        self.files_list.setStyleSheet(
            "QListWidget { background-color: #0B120F; border: 1px solid #1F3029; border-radius: 16px; padding: 8px; }"
            "QListWidget::item { color: #F2F7F4; padding: 7px 10px; border-radius: 10px; font-weight: 700; }"
            "QListWidget::item:selected { background-color: #123022; color: #7CE8B7; }"
        )
        self.files_list.itemDoubleClicked.connect(self._on_adb_file_double_clicked)
        l1.addWidget(self.files_list, 1)

        self.lbl_files_status = QLabel("Connect phone in Recovery ADB or USB Debugging to browse files.")
        self.lbl_files_status.setStyleSheet("color: #9BB0A5; font-size: 11px; font-weight: 600;")
        l1.addWidget(self.lbl_files_status)

        lay.addWidget(c1, 1)
        return self._make_scroll(w)

    # ---------------- TOOLS TAB ----------------
    def _build_tools_tab(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setSpacing(14)
        lay.setContentsMargins(0, 0, 6, 0)

        self.cmd_attached_path = ""
        self.cmd_line_count = 0

        c1 = OneUiBubbleFrame("OneUiCard")
        l1 = QVBoxLayout(c1)
        l1.setContentsMargins(20, 18, 20, 18)
        l1.setSpacing(10)

        h1 = QHBoxLayout()
        ic1 = QLabel()
        ic1.setPixmap(svg_icon("terminal", "#1ED484", 18).pixmap(18, 18))
        self.lbl_cmd_title = QLabel("Command Runner")
        self.lbl_cmd_title.setStyleSheet("font-size: 16px; font-weight: 800;")
        h1.addWidget(ic1)
        h1.addSpacing(6)
        h1.addWidget(self.lbl_cmd_title)
        h1.addStretch(1)
        self.btn_cmd_clear = GlowButton("Clear", glow_color="#8CA398")
        self.btn_cmd_clear.setObjectName("SmallChipBtn")
        self.btn_cmd_clear.setIcon(svg_icon("clear", "#8CA398", 13))
        self.btn_cmd_clear.setIconSize(QSize(13, 13))
        self.btn_cmd_clear.setVisible(False)
        self.btn_cmd_clear.clicked.connect(self._clear_cmd_terminal)
        h1.addWidget(self.btn_cmd_clear)
        h1.addSpacing(4)
        h1.addWidget(make_info_btn("Command Runner", lambda anchor: show_info_popup(
            self,
            tr("fg_run_a_manual_command", "Run a Manual Command"),
            tr("fg_sends_one_typed_command_straight_to_your_c", "Sends one typed command straight to your connected phone and shows the answer in Leaves Log."),
            tr("fg_do_not_type_fastboot_or_adb_first_type_onl", "Attach an .img or .zip first when flashing, or type 'getvar all' / 'devices'."),
            anchor=anchor
        )))
        l1.addLayout(h1)

        # Dynamic Terminal Output Box (minimal 42px when idle, expands smoothly with output stack)
        self.cmd_terminal = QPlainTextEdit()
        self.cmd_terminal.setObjectName("LogConsole")
        self.cmd_terminal.setReadOnly(True)
        self.cmd_terminal.setPlaceholderText("$ Ready — type a command or attach an .img / .zip (e.g. fastboot flash boot)")
        self.cmd_terminal.setFixedHeight(42)
        l1.addWidget(self.cmd_terminal)

        # Attached File Chip
        self.cmd_attach_chip = QFrame()
        self.cmd_attach_chip.setVisible(False)
        self.cmd_attach_chip.setStyleSheet(
            "background-color: rgba(30, 212, 132, 0.14); "
            "border: 1px solid rgba(30, 212, 132, 0.42); border-radius: 14px;"
        )
        ac_lay = QHBoxLayout(self.cmd_attach_chip)
        ac_lay.setContentsMargins(12, 6, 10, 6)
        ac_lay.setSpacing(8)
        ac_ic = QLabel()
        ac_ic.setStyleSheet("background: transparent; border: none;")
        ac_ic.setPixmap(svg_icon("attach", "#1ED484", 15).pixmap(15, 15))
        self.lbl_cmd_attached = QLabel("")
        self.lbl_cmd_attached.setStyleSheet("color: #F2F7F4; font-size: 12px; font-weight: 700; background: transparent; border: none;")
        btn_detach = GlowButton("✕", glow_color="#8CA398")
        btn_detach.setObjectName("InfoBtn")
        btn_detach.clicked.connect(self._clear_cmd_file)
        ac_lay.addWidget(ac_ic)
        ac_lay.addWidget(self.lbl_cmd_attached, 1)
        ac_lay.addWidget(btn_detach)
        l1.addWidget(self.cmd_attach_chip)

        crow = QHBoxLayout()
        crow.setSpacing(10)
        self.cmd_input = QLineEdit()
        self.cmd_input.setPlaceholderText("e.g. fastboot flash boot, erase frp, -w, getvar all")
        self.cmd_input.returnPressed.connect(self._run_custom_command)
        self.btn_cmd_attach = GlowButton("", glow_color="#8BD8B5")
        self.btn_cmd_attach.setObjectName("HeaderCircleBtn")
        self.btn_cmd_attach.setIcon(svg_icon("attach", "#8BD8B5", 18))
        self.btn_cmd_attach.setIconSize(QSize(18, 18))
        self.btn_cmd_attach.setToolTip("Attach .img or .zip file")
        self.btn_cmd_attach.clicked.connect(self._attach_cmd_file)
        self.btn_cmd_run = GlowButton(" Run", glow_color="#1ED484")
        self.btn_cmd_run.setObjectName("PillPrimary")
        self.btn_cmd_run.setIcon(svg_icon("play", "#042218", 16))
        self.btn_cmd_run.setIconSize(QSize(16, 16))
        self.btn_cmd_run.clicked.connect(self._run_custom_command)
        self.btn_cmd_cancel = GlowButton("Cancel", glow_color="#EF4444")
        self.btn_cmd_cancel.setObjectName("PillDanger")
        self.btn_cmd_cancel.setVisible(False)
        self.btn_cmd_cancel.clicked.connect(self._cancel_active_task)
        crow.addWidget(self.cmd_input, 1)
        crow.addWidget(self.btn_cmd_attach)
        crow.addWidget(self.btn_cmd_run)
        crow.addWidget(self.btn_cmd_cancel)
        l1.addLayout(crow)
        lay.addWidget(c1)

        c2 = OneUiBubbleFrame("OneUiCard")
        l2 = QVBoxLayout(c2)
        l2.setContentsMargins(20, 18, 20, 18)
        l2.setSpacing(12)
        h2 = QHBoxLayout()
        ic2 = QLabel()
        ic2.setPixmap(svg_icon("reboot", "#1ED484", 18).pixmap(18, 18))
        self.lbl_reboot_ctrl_title = QLabel("Reboot Controls")
        self.lbl_reboot_ctrl_title.setStyleSheet("font-size: 16px; font-weight: 800;")
        h2.addWidget(ic2)
        h2.addSpacing(6)
        h2.addWidget(self.lbl_reboot_ctrl_title)
        h2.addStretch(1)
        l2.addLayout(h2)
        self.tools_reboot_btns = []
        grid = QGridLayout()
        grid.setSpacing(12)
        for idx, (lbl, target) in enumerate([
            ("Reboot System", ""),
            ("Bootloader", "bootloader"),
            ("Fastbootd", "fastboot"),
            ("Recovery", "recovery"),
        ]):
            b = GlowButton(lbl)
            b.setObjectName("ChoiceBtn")
            b.clicked.connect(lambda _, t=target: self._reboot_device(t))
            grid.addWidget(b, idx // 2, idx % 2)
            self.tools_reboot_btns.append(b)
        l2.addLayout(grid)
        lay.addWidget(c2)

        c3 = OneUiBubbleFrame("OneUiCard")
        l3 = QVBoxLayout(c3)
        l3.setContentsMargins(20, 18, 20, 18)
        l3.setSpacing(12)
        h3 = QHBoxLayout()
        ic3 = QLabel()
        ic3.setPixmap(svg_icon("swap", "#1ED484", 18).pixmap(18, 18))
        self.lbl_slot_ctrl_title = QLabel("Set Active Slot")
        self.lbl_slot_ctrl_title.setStyleSheet("font-size: 16px; font-weight: 800;")
        h3.addWidget(ic3)
        h3.addSpacing(6)
        h3.addWidget(self.lbl_slot_ctrl_title)
        h3.addStretch(1)
        h3.addWidget(make_info_btn("Set Active Slot", lambda anchor: show_info_popup(
            self,
            tr("fg_switch_active_slot_a_or_b", "Switch Active Slot (A or B)"),
            tr("fg_tells_your_phone_whether_to_start_android", "Tells your phone whether to start Android from Slot A or Slot B next time it boots."),
            tr("fg_works_only_on_a_b_phones_in_fastboot_mode", "Works only on A/B phones in Fastboot mode."),
            caution=True, anchor=anchor
        )))
        l3.addLayout(h3)
        srow = QHBoxLayout()
        srow.setSpacing(12)
        self.btn_tools_slot_a = GlowButton("Slot A")
        self.btn_tools_slot_b = GlowButton("Slot B")
        for b in (self.btn_tools_slot_a, self.btn_tools_slot_b):
            b.setObjectName("ChoiceBtn")
        self.btn_tools_slot_a.clicked.connect(lambda: self._set_device_slot("a"))
        self.btn_tools_slot_b.clicked.connect(lambda: self._set_device_slot("b"))
        srow.addWidget(self.btn_tools_slot_a)
        srow.addWidget(self.btn_tools_slot_b)
        l3.addLayout(srow)
        lay.addWidget(c3)

        c4 = OneUiBubbleFrame("DangerCard")
        l4 = QVBoxLayout(c4)
        l4.setContentsMargins(20, 18, 20, 18)
        l4.setSpacing(12)
        h4 = QHBoxLayout()
        ic4 = QLabel()
        ic4.setPixmap(svg_icon("warning", "#EF4444", 18).pixmap(18, 18))
        self.lbl_format_title = QLabel("Format Data")
        self.lbl_format_title.setStyleSheet("font-size: 16px; font-weight: 800; color: #FCA5A5;")
        h4.addWidget(ic4)
        h4.addSpacing(6)
        h4.addWidget(self.lbl_format_title)
        h4.addStretch(1)
        h4.addWidget(make_info_btn("Format Data", lambda anchor: show_info_popup(
            self,
            tr("fg_format_data_full_erase", "Format Data (Full Erase)"),
            tr("fg_wipes_all_personal_files_apps_accounts_and", "Wipes all personal files, apps, accounts, and phone encryption right away."),
            tr("fg_runs_immediately_when_tapped_and_cannot_be", "Runs immediately when clicked and cannot be undone."),
            caution=True, anchor=anchor
        )))
        l4.addLayout(h4)
        self.lbl_format_sub = QLabel("Erases all files, apps & lock data")
        self.lbl_format_sub.setStyleSheet("color: #FCA5A5; font-size: 12px; font-weight: 600;")
        l4.addWidget(self.lbl_format_sub)
        self.btn_format_userdata = GlowButton("Format Userdata", glow_color="#EF4444")
        self.btn_format_userdata.setObjectName("PillDanger")
        self.btn_format_userdata.clicked.connect(self._format_userdata)
        l4.addWidget(self.btn_format_userdata)

        # Card 5: Grab Device Logs (OS ADB, Recovery ADB, Bootloader & FastbootD)
        c5 = OneUiBubbleFrame("OneUiCard")
        l5 = QVBoxLayout(c5)
        l5.setContentsMargins(20, 18, 20, 18)
        l5.setSpacing(12)
        h5 = QHBoxLayout()
        ic5 = QLabel()
        ic5.setPixmap(svg_icon("save", "#1ED484", 18).pixmap(18, 18))
        self.lbl_grab_logs_title = QLabel("Grab Device Logs")
        self.lbl_grab_logs_title.setStyleSheet("font-size: 16px; font-weight: 800;")
        h5.addWidget(ic5)
        h5.addSpacing(6)
        h5.addWidget(self.lbl_grab_logs_title)
        h5.addStretch(1)
        h5.addWidget(make_info_btn("Grab Device Logs", lambda anchor: show_info_popup(
            self,
            tr("pc_grab_logs_title", "Grab Device Logs"),
            tr("pc_grab_logs_info_body", "Collects Android OS logcat, kernel dmesg, pstore/last_kmsg crash logs, recovery logs (/tmp/recovery.log, /cache/recovery/last_log), fastboot getvar all, and USB driver diagnostics into Downloads/LeafFlasher/logs."),
            tr("pc_grab_logs_info_tip", "Works in OS ADB, Recovery ADB, Bootloader, and FastbootD mode. Share the saved .txt file when reporting an issue."),
            anchor=anchor
        )))
        l5.addLayout(h5)
        self.lbl_grab_logs_sub = QLabel("Capture dmesg, logcat, recovery.log, pstore & fastboot getvar across OS ADB, Recovery, Bootloader & FastbootD")
        self.lbl_grab_logs_sub.setWordWrap(True)
        self.lbl_grab_logs_sub.setStyleSheet("color: #9BB0A5; font-size: 12px; font-weight: 600;")
        l5.addWidget(self.lbl_grab_logs_sub)

        self.logs_prog_wrap = QWidget()
        self.logs_prog_wrap.setVisible(False)
        lp_lay = QVBoxLayout(self.logs_prog_wrap)
        lp_lay.setContentsMargins(0, 0, 0, 0)
        lp_lay.setSpacing(6)
        lp_hdr, self.lbl_logs_prog, self.lbl_logs_pct = make_prog_header("Capturing logs…", "#4ADE80", "#F2F7F4", left_px=12)
        self.pbar_logs = PillProgressBar(height_px=9)
        lp_lay.addLayout(lp_hdr)
        lp_lay.addWidget(self.pbar_logs)
        l5.addWidget(self.logs_prog_wrap)

        l5_btns = QHBoxLayout()
        l5_btns.setSpacing(10)
        self.btn_grab_logs = GlowButton("Grab Device Logs", glow_color="#1ED484")
        self.btn_grab_logs.setObjectName("PillPrimary")
        self.btn_grab_logs.setIcon(svg_icon("save", "#042218", 16))
        self.btn_grab_logs.setIconSize(QSize(16, 16))
        self.btn_grab_logs.clicked.connect(self._start_grab_logs)
        self.btn_cancel_logs = GlowButton("Cancel", glow_color="#EF4444")
        self.btn_cancel_logs.setObjectName("PillDanger")
        self.btn_cancel_logs.setVisible(False)
        self.btn_cancel_logs.clicked.connect(self._cancel_active_task)
        self.btn_open_logs_dir = GlowButton("Open Folder", glow_color="#8BD8B5")
        self.btn_open_logs_dir.setObjectName("ChoiceBtn")
        self.btn_open_logs_dir.setIcon(svg_icon("folder", "#8BD8B5", 16))
        self.btn_open_logs_dir.setIconSize(QSize(16, 16))
        self.btn_open_logs_dir.clicked.connect(self._open_logs_folder)
        l5_btns.addWidget(self.btn_grab_logs, 2)
        l5_btns.addWidget(self.btn_cancel_logs)
        l5_btns.addWidget(self.btn_open_logs_dir, 1)
        l5.addLayout(l5_btns)
        lay.addWidget(c5)
        lay.addWidget(c4)

        lay.addStretch(1)
        return self._make_scroll(w)

    # ---------------- ADB FILE MANAGER HANDLERS ----------------
    def _refresh_adb_files(self, path: Optional[str] = None):
        target = (path if path is not None else self.adb_dir).strip() or "/"
        target = "/" if target == "/" else target.rstrip("/")
        self.adb_dir = target
        self.files_path_input.setText(target)
        self.lbl_files_status.setText(f"Loading {target}…")

        def run():
            ok, entries, err = adb_list_dir(target)
            self.signals.files_loaded.emit(ok, entries, err)

        threading.Thread(target=run, daemon=True).start()

    def _on_adb_files_loaded(self, ok: bool, entries: list, err: str):
        self.files_list.setUpdatesEnabled(False)
        self.files_list.clear()
        if not ok:
            self.adb_entries = []
            self.files_list.setUpdatesEnabled(True)
            self.lbl_files_status.setText(f"✗ {err or 'Unable to list directory'}")
            return
        self.adb_entries = entries
        for ent in entries:
            is_dir = bool(ent["is_dir"])
            sz_txt = "Folder" if is_dir else format_bytes(int(ent["size"]))
            prefix = "📁" if is_dir else "📄"
            it = QListWidgetItem(f"{prefix}  {ent['name']}   ({sz_txt})")
            it.setData(Qt.UserRole, ent)
            it.setFlags(it.flags() | Qt.ItemIsUserCheckable)
            it.setCheckState(Qt.Unchecked)
            self.files_list.addItem(it)
        self.files_list.setUpdatesEnabled(True)
        self.lbl_files_status.setText(f"{len(entries)} item(s) in {self.adb_dir}")

    def _on_adb_files_op_done(self, ok: bool, msg: str):
        self._show_workspace_banner(ok, msg)
        self.signals.log.emit(("✓ " if ok else "✗ ") + msg)
        if ok and self.adb_clipboard and self.adb_clipboard[0] == "cut" and "Moved" in msg:
            self._adb_clear_clipboard()
        self._refresh_adb_files(self.adb_dir)

    def _adb_selected_entries(self) -> List[dict]:
        out = []
        for idx in range(self.files_list.count()):
            it = self.files_list.item(idx)
            if it.checkState() == Qt.Checked or it.isSelected():
                out.append(it.data(Qt.UserRole))
        return out

    def _adb_navigate_up(self):
        if self.adb_dir == "/":
            return
        parent = self.adb_dir.rsplit("/", 1)[0] or "/"
        self._refresh_adb_files(parent)

    def _on_adb_file_double_clicked(self, item: QListWidgetItem):
        ent = item.data(Qt.UserRole)
        if ent and ent.get("is_dir"):
            self._refresh_adb_files(str(ent["full_path"]))

    def _adb_select_all(self):
        for idx in range(self.files_list.count()):
            self.files_list.item(idx).setCheckState(Qt.Checked)

    def _adb_copy_selected(self):
        sel = self._adb_selected_entries()
        if not sel:
            return
        self.adb_clipboard = ("copy", [str(e["full_path"]) for e in sel])
        self.lbl_files_clip.setText(f"Copy {len(sel)} item(s) — open target folder and click Paste Here")
        self.files_clip_bar.setVisible(True)

    def _adb_cut_selected(self):
        sel = self._adb_selected_entries()
        if not sel:
            return
        self.adb_clipboard = ("cut", [str(e["full_path"]) for e in sel])
        self.lbl_files_clip.setText(f"Move {len(sel)} item(s) — open target folder and click Paste Here")
        self.files_clip_bar.setVisible(True)

    def _adb_clear_clipboard(self):
        self.adb_clipboard = None
        self.files_clip_bar.setVisible(False)

    def _adb_paste_here(self):
        if not self.adb_clipboard:
            return
        op, paths = self.adb_clipboard
        dest = self.adb_dir

        def run():
            ok_cnt = 0
            last_err = ""
            for p in paths:
                ok, msg = adb_copy(p, dest) if op == "copy" else adb_move(p, dest)
                if ok:
                    ok_cnt += 1
                else:
                    last_err = msg
            verb = "Copied" if op == "copy" else "Moved"
            if ok_cnt == len(paths):
                self.signals.files_op_done.emit(True, f"{verb} {ok_cnt} item(s) to {dest}")
            else:
                self.signals.files_op_done.emit(False, last_err or f"{verb} {ok_cnt}/{len(paths)} item(s)")

        threading.Thread(target=run, daemon=True).start()

    def _adb_new_folder(self):
        name, ok = QInputDialog.getText(self, "New Folder", "Folder name:")
        if not ok or not name.strip():
            return
        clean = name.strip().replace("/", "")
        target = f"/{clean}" if self.adb_dir == "/" else f"{self.adb_dir}/{clean}"

        def run():
            res_ok, msg = adb_mkdir(target)
            self.signals.files_op_done.emit(res_ok, f"Created {clean}" if res_ok else msg)

        threading.Thread(target=run, daemon=True).start()

    def _adb_write_file(self):
        name, ok = QInputDialog.getText(self, "Write New File", "Filename (e.g. notes.txt):")
        if not ok or not name.strip():
            return
        content, ok2 = QInputDialog.getMultiLineText(self, "Write File", f"Contents for {name.strip()}:")
        if not ok2:
            return
        clean = name.strip().replace("/", "")
        remote = f"/{clean}" if self.adb_dir == "/" else f"{self.adb_dir}/{clean}"

        def run():
            fd, tmp_p = tempfile.mkstemp(prefix="leaf_adb_write_")
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as fh:
                    fh.write(content)
                res_ok, msg = adb_push_file(tmp_p, remote)
                self.signals.files_op_done.emit(res_ok, f"Saved {clean}" if res_ok else msg)
            finally:
                try:
                    os.remove(tmp_p)
                except Exception:
                    pass

        threading.Thread(target=run, daemon=True).start()

    def _adb_rename_selected(self):
        sel = self._adb_selected_entries()
        if not sel:
            return
        ent = sel[0]
        new_name, ok = QInputDialog.getText(self, "Rename", "New name:", text=str(ent["name"]))
        if not ok or not new_name.strip():
            return
        clean = new_name.strip().replace("/", "")
        new_path = f"/{clean}" if self.adb_dir == "/" else f"{self.adb_dir}/{clean}"

        def run():
            res_ok, msg = adb_rename(str(ent["full_path"]), new_path)
            self.signals.files_op_done.emit(res_ok, f"Renamed to {clean}" if res_ok else msg)

        threading.Thread(target=run, daemon=True).start()

    def _adb_delete_selected(self):
        sel = self._adb_selected_entries()
        if not sel:
            return
        paths = [str(e["full_path"]) for e in sel]
        if not show_confirm_popup(
            self,
            f"Delete {len(paths)} item(s)?",
            "\n".join(paths[:8]),
            "Delete",
            "Cancel",
            caution=True,
        ):
            return

        def run():
            res_ok, msg = adb_delete(paths)
            self.signals.files_op_done.emit(res_ok, f"Deleted {len(paths)} item(s)" if res_ok else msg)

        threading.Thread(target=run, daemon=True).start()

    def _adb_upload_files(self):
        files, _ = QFileDialog.getOpenFileNames(self, "Upload Files to Device", "", "All Files (*.*)")
        if not files:
            return
        dest = self.adb_dir

        def run():
            ok_cnt = 0
            last_err = ""
            for fp in files:
                remote = f"/{os.path.basename(fp)}" if dest == "/" else f"{dest}/{os.path.basename(fp)}"
                res_ok, msg = adb_push_file(fp, remote)
                if res_ok:
                    ok_cnt += 1
                else:
                    last_err = msg
            self.signals.files_op_done.emit(ok_cnt == len(files), f"Uploaded {ok_cnt} file(s)" if ok_cnt == len(files) else last_err)

        threading.Thread(target=run, daemon=True).start()

    def _adb_download_selected(self):
        sel = [e for e in self._adb_selected_entries() if not e.get("is_dir")]
        if not sel:
            return
        ent = sel[0]
        save_to, _ = QFileDialog.getSaveFileName(self, "Download File", str(ent["name"]), "All Files (*.*)")
        if not save_to:
            return

        def run():
            res_ok, msg = adb_pull_file(str(ent["full_path"]), save_to)
            self.signals.files_op_done.emit(res_ok, f"Downloaded {ent['name']}" if res_ok else msg)

        threading.Thread(target=run, daemon=True).start()

    # ---------------- ADB FILES TAB (ZArchiver-Style Explorer) ----------------
    def _build_files_tab(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setSpacing(12)
        lay.setContentsMargins(0, 0, 6, 0)

        c1 = OneUiBubbleFrame("OneUiCard")
        l1 = QVBoxLayout(c1)
        l1.setContentsMargins(18, 16, 18, 16)
        l1.setSpacing(10)

        hdr = QHBoxLayout()
        lbl_t = QLabel("Device File Manager (ADB / Recovery)")
        lbl_t.setStyleSheet("font-size: 16px; font-weight: 800; color: #F2F7F4;")
        hdr.addWidget(lbl_t, 1)
        btn_up = GlowButton("Up")
        btn_up.setObjectName("SmallChipBtn")
        btn_up.clicked.connect(self._adb_navigate_up)
        btn_ref = GlowButton("Refresh", glow_color="#1ED484")
        btn_ref.setObjectName("SmallChipBtn")
        btn_ref.clicked.connect(lambda: self._refresh_adb_files(self.files_path_input.text()))
        hdr.addWidget(btn_up)
        hdr.addWidget(btn_ref)
        l1.addLayout(hdr)

        # Quick storage chips
        qrow = QHBoxLayout()
        qrow.setSpacing(6)
        for qp in ("/sdcard", "/sdcard/Download", "/", "/tmp", "/data/local/tmp"):
            qb = GlowButton(qp)
            qb.setObjectName("SmallChipBtn")
            qb.clicked.connect(lambda _, p=qp: self._refresh_adb_files(p))
            qrow.addWidget(qb)
        qrow.addStretch(1)
        l1.addLayout(qrow)

        # Path bar
        prow = QHBoxLayout()
        prow.setSpacing(8)
        self.files_path_input = QLineEdit("/sdcard")
        self.files_path_input.returnPressed.connect(lambda: self._refresh_adb_files(self.files_path_input.text()))
        btn_go = GlowButton("Go", glow_color="#1ED484")
        btn_go.setObjectName("SmallChipBtn")
        btn_go.clicked.connect(lambda: self._refresh_adb_files(self.files_path_input.text()))
        prow.addWidget(self.files_path_input, 1)
        prow.addWidget(btn_go)
        l1.addLayout(prow)

        # Sticky ZArchiver-style Clipboard Banner
        self.files_clip_bar = OneUiBubbleFrame("StatusCardGreen")
        self.files_clip_bar.setVisible(False)
        fcl = QHBoxLayout(self.files_clip_bar)
        fcl.setContentsMargins(12, 8, 12, 8)
        fcl.setSpacing(8)
        self.lbl_files_clip = QLabel("")
        self.lbl_files_clip.setStyleSheet("color: #F2F7F4; font-size: 12px; font-weight: 800; background: transparent; border: none;")
        btn_paste = GlowButton("Paste Here", glow_color="#1ED484")
        btn_paste.setObjectName("PillPrimary")
        btn_paste.clicked.connect(self._adb_paste_here)
        btn_clip_clr = GlowButton("Clear")
        btn_clip_clr.setObjectName("SmallChipBtn")
        btn_clip_clr.clicked.connect(self._adb_clear_clipboard)
        fcl.addWidget(self.lbl_files_clip, 1)
        fcl.addWidget(btn_paste)
        fcl.addWidget(btn_clip_clr)
        l1.addWidget(self.files_clip_bar)

        # ZArchiver-style Action Bar
        arow = QHBoxLayout()
        arow.setSpacing(6)
        for label, fn in (
            ("+ Folder", self._adb_new_folder),
            ("+ Write File", self._adb_write_file),
            ("Upload", self._adb_upload_files),
            ("Copy", self._adb_copy_selected),
            ("Cut", self._adb_cut_selected),
            ("Rename", self._adb_rename_selected),
            ("Download", self._adb_download_selected),
            ("Delete", self._adb_delete_selected),
            ("Select All", self._adb_select_all),
        ):
            ab = GlowButton(label, glow_color="#EF4444" if label == "Delete" else "#1ED484")
            ab.setObjectName("SmallChipBtn")
            ab.clicked.connect(fn)
            arow.addWidget(ab)
        arow.addStretch(1)
        l1.addLayout(arow)

        self.files_list = QListWidget()
        self.files_list.setMinimumHeight(340)
        self.files_list.setSpacing(4)
        self.files_list.setStyleSheet(
            "QListWidget { background-color: #0B120F; border: 1px solid #1F3029; border-radius: 16px; padding: 8px; }"
            "QListWidget::item { color: #F2F7F4; padding: 7px 10px; border-radius: 10px; font-weight: 700; }"
            "QListWidget::item:selected { background-color: #123022; color: #7CE8B7; }"
        )
        self.files_list.itemDoubleClicked.connect(self._on_adb_file_double_clicked)
        l1.addWidget(self.files_list, 1)

        self.lbl_files_status = QLabel("Connect phone in Recovery ADB or USB Debugging to browse files.")
        self.lbl_files_status.setStyleSheet("color: #9BB0A5; font-size: 11px; font-weight: 600;")
        l1.addWidget(self.lbl_files_status)

        lay.addWidget(c1, 1)
        return self._make_scroll(w)

    # ---------------- SIGNALS & LOGIC ----------------
    def _connect_signals(self):
        self.signals.log.connect(self._append_log)
        self.signals.status_changed.connect(self._update_status_card)
        self.signals.driver_health.connect(self._on_driver_health)
        self.signals.logs_progress.connect(self._on_logs_progress)
        self.signals.rom_indexed.connect(self._on_rom_indexed)
        self.signals.extract_progress.connect(self._on_rom_extract_progress)
        self.signals.flash_progress.connect(self._on_flash_progress)
        self.signals.single_progress.connect(self._on_single_progress)
        self.signals.sideload_progress.connect(self._on_sideload_progress)
        self.signals.task_finished.connect(self._on_task_finished)
        self.signals.cmd_line.connect(self._on_cmd_line)
        self.signals.cmd_status.connect(self._on_cmd_status)
        self.signals.files_loaded.connect(self._on_adb_files_loaded)
        self.signals.files_op_done.connect(self._on_adb_files_op_done)

    def _copy_log_to_clipboard(self):
        QApplication.clipboard().setText(self.log_box.toPlainText())
        self.btn_copy_log.setText(tr("pc_copied", "Copied") + " ✓")
        QTimer.singleShot(1400, lambda: self.btn_copy_log.setText(tr("pc_copy", tr("ui_copy_logs", "Copy"))))

    def _set_pbar_failed(self, pbar, failed: bool):
        pbar.setFailed(failed)

    def _append_log(self, msg: str):
        self._has_user_logs = True
        self.log_box.appendPlainText(msg)
        self.log_box.horizontalScrollBar().setValue(0)
        sb = self.log_box.verticalScrollBar()
        sb.setValue(sb.maximum())

    def _poll_usb_async(self):
        if self._poll_in_flight:
            return
        self._poll_in_flight = True

        def scan():
            try:
                if self.busy_usb:
                    # Wait gracefully across Bootloader <-> FastbootD reboots without flipping to Disconnected
                    if self.current_mode == DeviceMode.RECONNECTING:
                        self._busy_disconnect_misses = 0
                        return
                    if find_android_usb_interface() is None:
                        self._busy_disconnect_misses += 1
                        if self._busy_disconnect_misses >= 5 and self.current_mode != DeviceMode.DISCONNECTED:
                            self.signals.status_changed.emit(DeviceMode.DISCONNECTED, None)
                    else:
                        self._busy_disconnect_misses = 0
                    return
                self._busy_disconnect_misses = 0
                mode, info = detect_connected_device()
                drv_rep = driver_check.check_usb_drivers() if mode == DeviceMode.DISCONNECTED else None
                self.signals.status_changed.emit(mode, info)
                self.signals.driver_health.emit(drv_rep)
            except Exception as e:
                self.signals.status_changed.emit(DeviceMode.DISCONNECTED, DeviceInfo(product=str(e)))
            finally:
                self._poll_in_flight = False

        threading.Thread(target=scan, daemon=True).start()

    def _set_ui_busy(self, busy: bool, allow_flash_ctl: bool = False):
        self.ui_locked = busy
        for b in self.nav_btns:
            b.setEnabled(not busy)
        self.btn_refresh.setEnabled(not busy)
        self.btn_pick_rom_zip.setEnabled(not busy)
        self.btn_pick_rom_dir.setEnabled(not busy)
        self.btn_rom_files.setEnabled((not busy) and len(self.rom_items) > 0)
        for b in (
            self.btn_wiz_slot_a, self.btn_wiz_slot_b, self.btn_wiz_slot_ab,
            self.btn_reb_sys, self.btn_reb_bl, self.btn_reb_stay,
            self.btn_wipe_yes, self.btn_wipe_no,
            self.btn_add_extra_ex, self.btn_clr_extra_ex,
            self.btn_verity_yes, self.btn_verity_no,
            self.btn_wiz_next,
        ):
            b.setEnabled(not busy)
        for wb in self.wiz_step_btns:
            wb.setEnabled(not busy)
        self.btn_wiz_back.setEnabled((not busy) and self.wizard_step > 0)
        for sb in self.sum_btns:
            sb.setEnabled(not busy)
        if not busy:
            can_flash = (len(self.rom_items) > 0 and self.wizard_step == 4 and self.current_mode.is_fastboot and not self.busy_usb)
            self.btn_start_flash.setEnabled(can_flash)
        else:
            self.btn_start_flash.setEnabled(False)
        self.btn_pause_flash.setEnabled(allow_flash_ctl)
        self.btn_cancel_flash.setEnabled(allow_flash_ctl)
        self.btn_cancel_single.setEnabled(busy)
        self.btn_cancel_sideload.setEnabled(busy)
        self.btn_cmd_cancel.setEnabled(busy)
        self.btn_cancel_logs.setEnabled(busy)
        for b in (
            self.btn_pick_img, self.btn_chg_part, self.btn_flash_single,
            self.btn_pick_zip_ex, self.btn_pick_sl, self.btn_start_sideload,
            self.btn_cmd_attach, self.btn_cmd_run,
            self.btn_tools_slot_a, self.btn_tools_slot_b, self.btn_format_userdata,
            self.btn_grab_logs, self.btn_fix_driver,
        ):
            b.setEnabled(not busy)
        self.cmd_input.setEnabled(not busy)
        for b in self.adb_quick_btns + self.tools_reboot_btns:
            b.setEnabled(not busy)

    def _on_driver_health(self, rep):
        self._last_driver_report = rep
        if self.current_mode != DeviceMode.DISCONNECTED or rep is None or rep.ok:
            self.btn_fix_driver.setVisible(False)
            return
        if rep.issue_type == "missing_driver":
            self.status_card.setObjectName("StatusCardAmber")
            self.lbl_dev_title.setText(tr("pc_driver_check_title", "Windows USB Driver Missing"))
            self.lbl_dev_sub.setText(
                tr("pc_driver_missing", "{dev}: Missing WinUSB driver (Code {code})", dev=rep.device_name or "Android USB", code=rep.problem_code)
            )
            self.status_card.update()
            self.btn_fix_driver.setVisible(True)
        elif rep.issue_type == "mtk_preloader":
            self.status_card.setObjectName("StatusCardAmber")
            self.lbl_dev_title.setText(tr("pc_driver_check_title", "MediaTek Preloader USB"))
            self.lbl_dev_sub.setText(rep.details)
            self.status_card.update()
            self.btn_fix_driver.setVisible(False)
        else:
            self.btn_fix_driver.setVisible(False)

    def _fix_usb_driver(self):
        self._dismiss_workspace_banner()
        self.btn_fix_driver.setEnabled(False)
        self.signals.log.emit("🍃 Installing Universal Android WinUSB driver (Bootloader / FastbootD / ADB)…")

        def run():
            ok, msg = driver_check.install_universal_winusb_driver()
            self.signals.task_finished.emit("driver_fix", ok, msg)

        threading.Thread(target=run, daemon=True).start()

    def _open_logs_folder(self):
        folder = log_grabber.get_logs_output_dir()
        if sys.platform == "win32":
            os.startfile(folder)
        else:
            import subprocess
            subprocess.Popen(["xdg-open", folder])

    def _on_logs_progress(self, label: str, pct: int):
        self.pbar_logs.setValue(max(0, min(100, pct)))
        self.lbl_logs_prog.setText(label)
        self.lbl_logs_pct.setText(f"{max(0, min(100, pct))}%")

    def _start_grab_logs(self):
        self._dismiss_workspace_banner()
        self.busy_usb = True
        self.is_cancelled = False
        self.logs_prog_wrap.setVisible(True)
        self.btn_cancel_logs.setVisible(True)
        self._set_pbar_failed(self.pbar_logs, False)
        self.pbar_logs.setValue(0)
        self.lbl_logs_prog.setText(tr("pc_grab_logs_btn", "Capturing device logs…"))
        self.lbl_logs_pct.setText("0%")
        self._set_ui_busy(True, allow_flash_ctl=False)
        logs_snapshot = self.log_box.toPlainText()
        cur_mode, cur_info = self.current_mode, self.current_info

        def run():
            try:
                ok, msg, out_path = log_grabber.grab_device_logs(
                    cur_mode,
                    cur_info,
                    leaves_log_text=logs_snapshot,
                    progress_cb=lambda lbl, p: self.signals.logs_progress.emit(lbl, p),
                    proc_holder=self._active_proc,
                    cancel_flag=lambda: self.is_cancelled,
                )
                if out_path:
                    self._last_log_file = out_path
                self.signals.task_finished.emit("grab_logs", ok, msg)
            except Exception as exc:
                self.signals.task_finished.emit("grab_logs", False, str(exc))

        threading.Thread(target=run, daemon=True).start()

    def _update_status_card(self, mode: DeviceMode, info: Optional[DeviceInfo]):
        self.current_mode = mode
        self.current_info = info
        if mode != DeviceMode.DISCONNECTED:
            self.btn_fix_driver.setVisible(False)
        if mode == DeviceMode.BOOTLOADER:
            self.status_card.setObjectName("StatusCardGreen")
            self.lbl_dev_title.setText(tr("status_bootloader_ready", "Bootloader Ready"))
            slot = f" • Slot {info.current_slot.upper()}" if info and info.current_slot else ""
            self.lbl_dev_sub.setText(f"{info.product if info else 'Connected over USB'}{slot}")
        elif mode == DeviceMode.FASTBOOTD:
            self.status_card.setObjectName("StatusCardGreen")
            self.lbl_dev_title.setText(tr("status_fastbootd_ready", "Fastbootd Ready"))
            self.lbl_dev_sub.setText(f"{info.product if info else 'FastbootD'} • Dynamic Partitions")
        elif mode == DeviceMode.ADB_SIDELOAD:
            self.status_card.setObjectName("StatusCardCyan")
            self.lbl_dev_title.setText(tr("status_sideload_ready", "ADB Sideload Ready"))
            self.lbl_dev_sub.setText(tr("sub_ready_sideload", "Ready to sideload ZIP packages"))
        elif mode == DeviceMode.ADB_UNAUTHORIZED:
            self.status_card.setObjectName("StatusCardAmber")
            self.lbl_dev_title.setText(tr("status_adb_unauthorized", "USB Debugging Unauthorized"))
            self.lbl_dev_sub.setText(tr("sub_adb_unauthorized", "Unlock phone & tap Allow USB Debugging"))
        elif mode == DeviceMode.RECONNECTING:
            self.status_card.setObjectName("StatusCardAmber")
            self.lbl_dev_title.setText(tr("status_reconnecting", "Reconnecting…"))
            self.lbl_dev_sub.setText(info.product if info else tr("sub_waiting_reconnect", "Switching Fastboot mode…"))
        elif mode in (DeviceMode.ADB, DeviceMode.ADB_RECOVERY):
            self.status_card.setObjectName("StatusCardGreen")
            self.lbl_dev_title.setText(
                tr("status_recovery_adb_ready", "Recovery ADB Ready")
                if mode == DeviceMode.ADB_RECOVERY
                else tr("status_adb_connected", "ADB Connected")
            )
            self.lbl_dev_sub.setText(info.product if info else tr("sub_adb_device_ready", "ADB device ready"))
        else:
            self.status_card.setObjectName("StatusCardRed")
            self.lbl_dev_title.setText(tr("status_no_phone", "No Phone Connected"))
            hint = info.product if info and info.product != "Unknown" else tr("sub_plug_cable", "Plug in Fastboot or Recovery Sideload cable")
            self.lbl_dev_sub.setText(hint)
        self.status_card.update()
        self._pulse_status_dot()
        cur_slot = (info.current_slot.lower() if info and info.current_slot else "")
        for s_name, btn in (("a", self.btn_tools_slot_a), ("b", self.btn_tools_slot_b)):
            btn.setProperty("selected", cur_slot == s_name)
            btn.update()
        if not getattr(self, "ui_locked", False):
            can_flash = (len(self.rom_items) > 0 and (self.wizard_step == 4 or (self.use_provided_script and bool(self.script_caps.get("hides_four_way_wizard")))) and self.current_mode.is_fastboot and not self.busy_usb)
            self.btn_start_flash.setEnabled(can_flash)
        adb_files_ok = mode in (DeviceMode.ADB, DeviceMode.ADB_RECOVERY)
        if len(self.nav_btns) > 4:
            self.nav_btns[4].setVisible(adb_files_ok)
            if not adb_files_ok and self.stack.currentIndex() == 4:
                self._switch_tab(0)
            elif adb_files_ok and not self.adb_entries and hasattr(self, "files_list"):
                self._refresh_adb_files()

    def _pick_rom_zip(self):
        p, _ = QFileDialog.getOpenFileName(
            self,
            "Select ROM Archive or payload.bin",
            "",
            "ROM Packages (*.zip *.7z *.tar *.tar.gz *.tgz *.tar.xz *.txz *.tar.bz2 *.tbz2 *.tar.zst *.tzst *.gz *.xz *.bz2 *.zst *.bin);;All Files (*.*)",
        )
        if not p:
            return
        self._dismiss_workspace_banner()
        self._set_ui_busy(True, allow_flash_ctl=False)
        self.rom_source_path = p
        self.lbl_rom_verified.setVisible(False)
        self.lbl_rom_path.setVisible(True)
        self.lbl_rom_path.setText(f"Preparing {os.path.basename(p)}…")
        self.lbl_unpack_detail.setText("Unpacking ROM")
        self.lbl_unpack_pct.setText("0%")
        self.unpack_box.setVisible(True)
        self.pbar_rom_extract.setValue(0)
        for row_w, _, _, _ in self.unpack_worker_rows:
            row_w.setVisible(False)
        out_dir = os.path.join(
            os.path.expanduser("~"), "Downloads", "LeafFlasher",
            "unpacked_" + os.path.splitext(os.path.basename(p))[0][:40]
        )
        self.rom_unpacked_dir = out_dir

        def run():
            try:
                extract_full_rom_zip(
                    p, out_dir,
                    progress_cb=lambda d, t, s, l: self.signals.extract_progress.emit(d, t, s, l),
                )
                items = index_rom_folder(out_dir)
                self.signals.rom_indexed.emit(out_dir, items)
            except Exception as e:
                self.signals.task_finished.emit("unpack", False, str(e))

        threading.Thread(target=run, daemon=True).start()

    def _pick_rom_folder(self):
        d = QFileDialog.getExistingDirectory(self, "Select Extracted ROM Folder")
        if d:
            self.rom_unpacked_dir = ""
            self._dismiss_workspace_banner()
            self._on_rom_indexed(d, index_rom_folder(d))

    def _prefs_path(self) -> str:
        return os.path.join(os.path.expanduser("~"), ".leafflasher_pc_prefs.json")

    def _load_pc_prefs(self) -> dict:
        try:
            with open(self._prefs_path(), encoding="utf-8") as fh:
                data = json.load(fh)
                return data if isinstance(data, dict) else {}
        except Exception:
            return {}

    def _save_pc_prefs(self, prefs: dict):
        try:
            with open(self._prefs_path(), "w", encoding="utf-8") as fh:
                json.dump(prefs, fh, indent=2)
        except Exception:
            pass

    def _maybe_show_startup_update_reminder(self):
        if os.environ.get("QT_QPA_PLATFORM") == "offscreen":
            return
        if self._load_pc_prefs().get("hide_update_reminder"):
            return
        self._show_update_reminder(manual=False)

    def _show_update_reminder(self, manual: bool = False):
        dlg = QDialog(self)
        dlg.setWindowTitle("Check for Leaf Flasher Updates")
        dlg.setWindowFlags(Qt.Dialog | Qt.FramelessWindowHint)
        dlg.setAttribute(Qt.WA_TranslucentBackground)
        dlg.setMinimumWidth(520)
        dlg.setMaximumWidth(620)

        lay = QVBoxLayout(dlg)
        lay.setContentsMargins(16, 16, 16, 16)
        card = OneUiBubbleFrame("OneUiCardAlt")
        glow = QGraphicsDropShadowEffect(card)
        glow.setBlurRadius(34)
        glow.setOffset(0, 6)
        glow.setColor(QColor(30, 212, 132, 75))
        card.setGraphicsEffect(glow)

        cl = QVBoxLayout(card)
        cl.setSpacing(12)
        cl.setContentsMargins(22, 20, 22, 20)

        top = QHBoxLayout()
        lbl_t = QLabel("Check for Leaf Flasher Updates")
        lbl_t.setStyleSheet("font-size: 17px; font-weight: 800; color: #F2F7F4;")
        btn_x = GlowButton("✕", glow_color="#8CA398")
        btn_x.setObjectName("InfoBtn")
        btn_x.clicked.connect(dlg.reject)
        top.addWidget(lbl_t, 1)
        top.addWidget(btn_x)
        cl.addLayout(top)

        lbl_sub = QLabel("100% Offline • Recommended for Device Safety & Experience")
        lbl_sub.setStyleSheet("color: #1ED484; font-size: 12px; font-weight: 800;")
        cl.addWidget(lbl_sub)

        lbl_body = QLabel(
            "Checking for updates keeps your device safe and improves flashing reliability. "
            "Leaf Flasher PC stays 100% offline — click below or click the Leaf Flasher logo anytime to check GitHub Releases. "
            "You can disable this popup if you prefer, though checking releases regularly is recommended."
        )
        lbl_body.setWordWrap(True)
        lbl_body.setStyleSheet("color: #D6E6DE; font-size: 12px; font-weight: 600;")
        cl.addWidget(lbl_body)

        btn_pc_rel = GlowButton("Open PC Releases (Windows & Linux)", glow_color="#1ED484")
        btn_pc_rel.setObjectName("PillPrimary")
        btn_pc_rel.clicked.connect(lambda: webbrowser.open("https://github.com/devvsid/LeafFlasher-PC/releases"))
        btn_and_rel = GlowButton("Open Android Releases (LeafFlasher)", glow_color="#38BDF8")
        btn_and_rel.setObjectName("ChoiceBtn")
        btn_and_rel.clicked.connect(lambda: webbrowser.open("https://github.com/devvsid/LeafFlasher/releases"))
        btn_tg = GlowButton("Join Telegram Support (@leafflashersupport)", glow_color="#8BD8B5")
        btn_tg.setObjectName("ChoiceBtn")
        btn_tg.clicked.connect(lambda: webbrowser.open("https://t.me/leafflashersupport"))
        cl.addWidget(btn_pc_rel)
        cl.addWidget(btn_and_rel)
        cl.addWidget(btn_tg)

        brow = QHBoxLayout()
        brow.setSpacing(10)
        btn_never = GlowButton("Do Not Show Again", glow_color="#8CA398")
        btn_never.setObjectName("ChoiceBtn")

        def _never():
            p = self._load_pc_prefs()
            p["hide_update_reminder"] = True
            self._save_pc_prefs(p)
            dlg.accept()

        btn_never.clicked.connect(_never)
        btn_dismiss = GlowButton("Dismiss", glow_color="#1ED484")
        btn_dismiss.setObjectName("ChoiceBtn")
        btn_dismiss.clicked.connect(dlg.accept)
        brow.addWidget(btn_never, 1)
        brow.addWidget(btn_dismiss, 1)
        cl.addLayout(brow)

        lay.addWidget(card)
        enable_click_outside_dismiss(dlg, card)
        animate_dialog_entrance(dlg, parent=self)
        dlg.exec()

    def _on_rom_extract_progress(self, done: int, total: int, speed: float, label: str):
        pct = max(0, min(100, int((done * 100) / max(1, total))))
        self.pbar_rom_extract.setValue(pct)
        self.lbl_unpack_detail.setText(
            f"Unpacking ROM  •  {speed:.1f} MB/s"
            if speed > 0.05
            else "Unpacking ROM"
        )
        self.lbl_unpack_pct.setText(f"{pct}%")
        workers_str = ""
        if "|" in label:
            parts = label.split("|")
            workers_str = parts[2].strip() if len(parts) > 2 else ""
        elif label and not label.lower().startswith("unpack"):
            workers_str = f"{os.path.splitext(label)[0]}:{pct}"
        worker_items = [w.strip() for w in workers_str.split(";") if ":" in w] if workers_str else []
        for i, (row_w, lbl_n, pbar_w, lbl_p) in enumerate(self.unpack_worker_rows):
            if i < len(worker_items):
                w_name, w_pct_s = worker_items[i].rsplit(":", 1)
                try:
                    w_pct = max(0, min(100, int(w_pct_s)))
                except ValueError:
                    w_pct = 0
                lbl_n.setText(f"{w_name}.img")
                pbar_w.setValue(w_pct)
                lbl_p.setText(f"{w_pct}%")
                row_w.setVisible(True)
            else:
                row_w.setVisible(False)

    def _on_rom_indexed(self, folder: str, items: list):
        self.unpack_box.setVisible(False)
        for row_w, _, _, _ in self.unpack_worker_rows:
            row_w.setVisible(False)
        self.rom_items = items
        self.rom_source_path = folder
        self.plan_opts.excluded_stems.clear()
        self.last_failure_diag = {}
        self.flash_fix_card.setVisible(False)
        count = len(items)
        src_name = os.path.basename(folder)
        short_src = (src_name[:32] + "…") if len(src_name) > 33 else src_name
        if count > 0:
            bl_cnt = sum(1 for it in items if not it.flash_in_fastbootd)
            fd_cnt = sum(1 for it in items if it.flash_in_fastbootd)
            self.lbl_rom_path.setVisible(False)
            self.lbl_rom_verified.setText(
                f"✓  Verified {count} images (SHA-256)  •  Bootloader: {bl_cnt} | FastbootD: {fd_cnt}  •  {short_src}"
            )
            self.lbl_rom_verified.setVisible(True)
            self.btn_rom_files.setText(f"Files ({count})")
            self.btn_rom_files.setIcon(svg_icon("factcheck", "#042218", 15))
            self.btn_rom_files.setProperty("ready", True)
            self.btn_rom_files.update()
            self._show_workspace_banner(True, f"Verified {count} partition images ready for flashing")
        else:
            self.lbl_rom_path.setText(f"Source: {src_name}")
            self.lbl_rom_path.setVisible(True)
            self.lbl_rom_verified.setVisible(False)
            self.btn_rom_files.setText("Files (0)")
            self.btn_rom_files.setIcon(svg_icon("factcheck", "#8CA398", 15))
            self.btn_rom_files.setProperty("ready", False)
            self.btn_rom_files.update()
        self._set_ui_busy(False)
        self.signals.log.emit(f"✓ Indexed {count} verified partition images in {folder}")

        # Detect any developer .bat / .sh flashing script inside the loaded ROM directory
        self.detected_script_path = ""
        self.script_steps = []
        self.script_caps = {}
        self.use_provided_script = False
        script_path = detect_rom_script(folder)
        if script_path and os.path.isfile(script_path):
            try:
                with open(script_path, encoding="utf-8", errors="ignore") as sf:
                    raw_script = sf.read()
                parsed_steps, caps = parse_rom_script(raw_script)
                has_real = any(st.action in ("flash", "delete_logical", "create_logical") for st in parsed_steps)
                if has_real:
                    self.detected_script_path = script_path
                    self.script_steps = parsed_steps
                    self.script_caps = caps
                    sname = os.path.basename(script_path)
                    use_script = show_confirm_popup(
                        self,
                        "Flashing Script Detected",
                        f"Found \"{sname}\" ({len(parsed_steps)} steps) in this package.\n\nDo you want to flash using this provided script, or configure options manually with Leaf Flasher's Built-in 4-Way Wizard?",
                        "Use Provided Script",
                        "Built-in 4-Way",
                    )
                    self._set_use_provided_script(use_script)
                    return
            except Exception:
                pass
        self._set_use_provided_script(False)

    def _set_use_provided_script(self, enabled: bool):
        self.use_provided_script = bool(enabled and self.script_steps)
        hide_wiz = self.use_provided_script and bool(self.script_caps.get("hides_four_way_wizard"))
        self.wiz_body_wrap.setVisible(not hide_wiz)
        self.script_ready_card.setVisible(hide_wiz)
        if hide_wiz:
            sname = os.path.basename(self.detected_script_path)
            mode_note = " • Direct FastbootD" if self.script_caps.get("prefers_direct_fastbootd") else ""
            self.lbl_script_ready_sub.setText(
                f"{sname} ({len(self.script_steps)} steps{mode_note}) handles slot & data wipe automatically."
            )
            self.wizard_step = 4
        self._refresh_wizard_ui()

    def _show_rom_files_dialog(self):
        dlg = QDialog(self)
        dlg.setWindowTitle(f"ROM Partitions ({len(self.rom_items)})")
        dlg.setWindowFlags(Qt.Dialog | Qt.FramelessWindowHint)
        dlg.setAttribute(Qt.WA_TranslucentBackground)
        pw, ph = compute_popup_size(self, min_w=760, min_h=680, tall=True)
        dlg.resize(pw, ph)

        item_map = merge_rom_items_with_overrides(self.rom_items, self.plan_opts)
        _, planned_steps = plan_rom_flash_steps(item_map, self.plan_opts)
        all_items = list(item_map.values())
        total_bytes = sum(max(0, it.size_bytes) for it in all_items)
        slot_mode = self.plan_opts.slot_mode
        active_slot = "b" if slot_mode == "b" else "a"

        # Compute target partition mapping for each stem
        target_map = {}
        for it in all_items:
            if it.stem in ("userdata", "metadata", "cache", "super", "super_empty"):
                target_map[it.stem] = [it.stem]
            elif it.stem == "preloader" or it.flash_in_fastbootd:
                target_map[it.stem] = [f"{it.stem}_{active_slot}"]
            elif slot_mode == "ab":
                target_map[it.stem] = [f"{it.stem}_a", f"{it.stem}_b"]
            else:
                target_map[it.stem] = [f"{it.stem}_{active_slot}"]

        outer = QVBoxLayout(dlg)
        outer.setContentsMargins(16, 16, 16, 16)
        card = OneUiBubbleFrame("OneUiCardAlt")
        glow = QGraphicsDropShadowEffect(card)
        glow.setBlurRadius(34)
        glow.setOffset(0, 6)
        glow.setColor(QColor(30, 212, 132, 70))
        card.setGraphicsEffect(glow)
        outer.addWidget(card)

        lay = QVBoxLayout(card)
        lay.setSpacing(10)
        lay.setContentsMargins(20, 18, 20, 18)

        enable_click_outside_dismiss(dlg, card)

        # Header
        top = QHBoxLayout()
        top.setSpacing(10)
        badge = QLabel()
        badge.setFixedSize(36, 36)
        badge.setAlignment(Qt.AlignCenter)
        badge.setStyleSheet("background-color: #123022; border-radius: 18px;")
        badge.setPixmap(svg_icon("layers", "#1ED484", 18).pixmap(18, 18))
        tcol = QVBoxLayout()
        tcol.setSpacing(1)
        lbl_t = QLabel("ROM Partitions")
        lbl_t.setStyleSheet("font-size: 16px; font-weight: 800; color: #F2F7F4;")
        rom_clean = os.path.basename(self.rom_source_path).removeprefix("unpacked_") or "Loaded ROM"
        lbl_sub = QLabel(rom_clean)
        lbl_sub.setStyleSheet("font-size: 12px; font-weight: 700; color: #8BD8B5;")
        tcol.addWidget(lbl_t)
        tcol.addWidget(lbl_sub)
        btn_x = GlowButton("✕", glow_color="#8CA398")
        btn_x.setObjectName("InfoBtn")
        btn_x.clicked.connect(dlg.accept)
        top.addWidget(badge)
        top.addLayout(tcol, 1)
        top.addWidget(btn_x)
        lay.addLayout(top)

        # 3 Summary Metric Pills
        mrow = QHBoxLayout()
        mrow.setSpacing(8)
        for m_lbl, m_val, m_col in (
            ("Images", str(len(all_items)), "#1ED484"),
            ("Total Size", format_bytes(total_bytes), "#F2F7F4"),
            (f"Slot {slot_mode.upper()}", f"{len(planned_steps)} steps", "#7CE8B7"),
        ):
            pill = OneUiBubbleFrame("InnerTile")
            pl = QVBoxLayout(pill)
            pl.setContentsMargins(12, 8, 12, 8)
            pl.setSpacing(2)
            l_k = QLabel(m_lbl)
            l_k.setStyleSheet("color: #6F8F7E; font-size: 10px; font-weight: 700;")
            l_v = QLabel(m_val)
            l_v.setStyleSheet(f"color: {m_col}; font-size: 14px; font-weight: 800;")
            pl.addWidget(l_k)
            pl.addWidget(l_v)
            mrow.addWidget(pill, 1)
        lay.addLayout(mrow)

        # Dual Tab Switch: Images vs Flash Order
        tab_bar = QFrame()
        tab_bar.setStyleSheet("background-color: #090F0C; border-radius: 18px;")
        tb_lay = QHBoxLayout(tab_bar)
        tb_lay.setContentsMargins(4, 4, 4, 4)
        tb_lay.setSpacing(4)
        btn_tab_imgs = GlowButton(f"Images ({len(all_items)})")
        btn_tab_order = GlowButton(f"Flash Order ({len(planned_steps)})")
        tb_lay.addWidget(btn_tab_imgs, 1)
        tb_lay.addWidget(btn_tab_order, 1)
        lay.addWidget(tab_bar)

        # Filter Chips (for Images tab)
        filter_bar = QWidget()
        fb_lay = QHBoxLayout(filter_bar)
        fb_lay.setContentsMargins(0, 0, 0, 0)
        fb_lay.setSpacing(6)
        active_filter = ["All"]
        filter_btns = {}
        bl_cnt = sum(1 for it in all_items if not it.flash_in_fastbootd)
        fd_cnt = sum(1 for it in all_items if it.flash_in_fastbootd)
        opts = [
            ("All", f"All ({len(all_items)})"),
            ("Bootloader", f"Bootloader ({bl_cnt})"),
            ("FastbootD", f"FastbootD ({fd_cnt})"),
        ]
        for cat in ("Core", "Firmware", "VBMeta", "Logical", "Super Wipe"):
            c_cnt = sum(1 for it in all_items if it.category == cat)
            if c_cnt > 0:
                opts.append((cat, f"{cat} ({c_cnt})"))
        for fkey, flbl in opts:
            fb_btn = GlowButton(flbl)
            fb_btn.setObjectName("SmallChipBtn")
            fb_btn.setProperty("selected", fkey == "All")
            fb_lay.addWidget(fb_btn)
            filter_btns[fkey] = fb_btn
        fb_lay.addStretch(1)
        lay.addWidget(filter_bar)

        dlg_stack = QStackedWidget()

        # Tab 0: Clean OneUI Images List
        lw_imgs = QListWidget()
        lw_imgs.setSpacing(6)
        lw_imgs.setStyleSheet(
            "QListWidget { background-color: #0B120F; border: 1px solid #1F3029; border-radius: 18px; padding: 8px; }"
            "QListWidget::item { padding: 0px; border: none; background: transparent; }"
        )

        def populate_images():
            lw_imgs.clear()
            flt = active_filter[0]
            filtered = [
                it for it in all_items
                if flt == "All"
                or (flt == "Bootloader" and not it.flash_in_fastbootd)
                or (flt == "FastbootD" and it.flash_in_fastbootd)
                or it.category == flt
            ]
            for it in filtered:
                row_frame = QFrame()
                row_frame.setStyleSheet("background-color: #1B2520; border-radius: 16px;")
                rl_row = QVBoxLayout(row_frame)
                rl_row.setContentsMargins(12, 7, 12, 7)
                rl_row.setSpacing(3)

                r1 = QHBoxLayout()
                r1.setSpacing(8)
                is_wipe = (it.category == "Super Wipe")
                mode_col = "#F59E0B" if is_wipe else ("#38BDF8" if it.flash_in_fastbootd else "#1ED484")
                dot = QLabel("●")
                dot.setStyleSheet(f"color: {mode_col}; font-size: 9px;")
                stem_lbl = QLabel(it.stem)
                stem_lbl.setStyleSheet("color: #F3F8F5; font-family: 'Cascadia Mono', Consolas, monospace; font-size: 13px; font-weight: 800;")
                cat_lbl = QLabel(it.category)
                cat_lbl.setStyleSheet(f"background-color: rgba(30,212,132,0.14); color: {mode_col}; font-size: 10px; font-weight: 800; padding: 3px 8px; border-radius: 9px;")
                tgt_txt = ", ".join(target_map.get(it.stem, [it.stem]))
                tgt_lbl = QLabel(tgt_txt)
                tgt_lbl.setStyleSheet("background-color: #090F0C; color: #7CE8B7; font-family: 'Cascadia Mono', Consolas, monospace; font-size: 11px; font-weight: 700; padding: 3px 9px; border-radius: 9px;")
                is_skipped = it.stem.lower() in self.plan_opts.excluded_stems
                tog_btn = GlowButton("✕ Skip" if is_skipped else "✓ Flash", glow_color="#F59E0B" if is_skipped else "#1ED484")
                tog_btn.setObjectName("SmallChipBtn")
                tog_btn.setProperty("selected", not is_skipped)

                def _on_toggle_img(_checked=False, s=it.stem.lower()):
                    if s in self.plan_opts.excluded_stems:
                        self.plan_opts.excluded_stems.discard(s)
                    else:
                        self.plan_opts.excluded_stems.add(s)
                    self._update_rom_counts_badge()
                    populate_images()

                tog_btn.clicked.connect(_on_toggle_img)
                r1.addWidget(dot)
                r1.addWidget(stem_lbl)
                r1.addWidget(cat_lbl)
                r1.addStretch(1)
                r1.addWidget(tgt_lbl)
                r1.addWidget(tog_btn)
                rl_row.addLayout(r1)

                r2 = QHBoxLayout()
                r2.setContentsMargins(16, 0, 0, 0)
                f_lbl = QLabel(f"{os.path.basename(it.file_path)}  •  {format_bytes(it.size_bytes)}")
                f_lbl.setStyleSheet("color: #A5C2B3; font-size: 11px; font-weight: 600;")
                m_lbl = QLabel("FastbootD Mode" if it.flash_in_fastbootd else "Bootloader Mode")
                m_lbl.setStyleSheet(f"color: {mode_col}; font-size: 11px; font-weight: 800;")
                r2.addWidget(f_lbl, 1)
                r2.addWidget(m_lbl)
                rl_row.addLayout(r2)

                lwi = QListWidgetItem(lw_imgs)
                lwi.setSizeHint(QSize(0, 58))
                lw_imgs.addItem(lwi)
                lw_imgs.setItemWidget(lwi, row_frame)

        for fkey, fb_btn in filter_btns.items():
            def on_flt(checked=False, k=fkey):
                active_filter[0] = k
                for fk, b in filter_btns.items():
                    b.setProperty("selected", fk == k)
                    b.style().unpolish(b); b.style().polish(b)
                populate_images()
            fb_btn.clicked.connect(on_flt)
        populate_images()
        dlg_stack.addWidget(lw_imgs)

        # Tab 1: Exact Execution Flash Order
        lw_order = QListWidget()
        lw_order.setSpacing(6)
        lw_order.setStyleSheet(
            "QListWidget { background-color: #0B120F; border: 1px solid #1F3029; border-radius: 18px; padding: 8px; }"
            "QListWidget::item { padding: 0px; border: none; background: transparent; }"
        )
        plan_display = []
        if planned_steps:
            plan_display.append(("Set Active Slot", f"Slot {active_slot.upper()}", "Bootloader", True))
        entered_fd = False
        for target_part, it, need_fd, is_wipe in planned_steps:
            if need_fd and not entered_fd:
                entered_fd = True
                plan_display.append(("Reboot to FastbootD", "Dynamic partitions mode", "Transition", True))
            phase = "FastbootD" if need_fd else "Bootloader"
            sub = f"{os.path.basename(it.file_path)}  •  {format_bytes(it.size_bytes)}  •  {it.category}  •  {phase}"
            title = f"Wipe Super ({target_part})" if is_wipe else f"Flash {target_part}"
            plan_display.append((title, sub, phase, True))
        if self.plan_opts.wipe_data:
            plan_display.append(("Wipe Userdata (Clean Flash)", "userdata, metadata, cache", "Finalization", True))
        plan_display.append((f"Reboot ({self.plan_opts.reboot_after.title()})", "Post-flash final action", "Finalization", True))

        btn_tab_order.setText(f"Flash Order ({len(plan_display)})")
        for step_num, (title, sub, phase, ok_flag) in enumerate(plan_display, 1):
            sf = QFrame()
            sf.setStyleSheet("background-color: #1B2520; border-radius: 16px;")
            sl = QHBoxLayout(sf)
            sl.setContentsMargins(14, 10, 14, 10)
            sl.setSpacing(10)
            num_lbl = QLabel(f"{step_num:02d}")
            num_lbl.setFixedWidth(30)
            num_lbl.setAlignment(Qt.AlignCenter)
            num_lbl.setStyleSheet("background-color: #123022; color: #7CE8B7; font-family: 'Cascadia Mono', Consolas, monospace; font-size: 11px; font-weight: 800; padding: 4px; border-radius: 10px;")
            col = QVBoxLayout()
            col.setSpacing(3)
            tl = QLabel(title)
            tl.setStyleSheet("color: #F3F8F5; font-size: 12px; font-weight: 800;")
            sub_col = "#38BDF8" if phase == "FastbootD" else ("#7CE8B7" if phase == "Transition" else "#A5C2B3")
            sl_lbl = QLabel(sub)
            sl_lbl.setStyleSheet(f"color: {sub_col}; font-size: 11px; font-weight: 600;")
            col.addWidget(tl)
            col.addWidget(sl_lbl)
            chk = QLabel()
            chk.setPixmap(svg_icon("check", "#1ED484", 16).pixmap(16, 16))
            sl.addWidget(num_lbl)
            sl.addLayout(col, 1)
            sl.addWidget(chk)
            lwi = QListWidgetItem(lw_order)
            lwi.setSizeHint(QSize(0, 56))
            lw_order.addItem(lwi)
            lw_order.setItemWidget(lwi, sf)
        dlg_stack.addWidget(lw_order)
        lay.addWidget(dlg_stack, 1)

        def set_dlg_tab(t_idx: int):
            dlg_stack.setCurrentIndex(t_idx)
            filter_bar.setVisible(t_idx == 0)
            for ti, tb in enumerate((btn_tab_imgs, btn_tab_order)):
                tb.setObjectName("SmallChipBtn")
                tb.setProperty("selected", ti == t_idx)
                tb.update()

        btn_tab_imgs.clicked.connect(lambda: set_dlg_tab(0))
        btn_tab_order.clicked.connect(lambda: set_dlg_tab(1))
        set_dlg_tab(0)

        b = GlowButton("Got It", glow_color="#1ED484")
        b.setObjectName("PillPrimary")
        b.clicked.connect(dlg.accept)
        lay.addWidget(b)

        animate_dialog_entrance(dlg, anchor=self.btn_rom_files, parent=self, keep_size=True)
        dlg.exec()

    def _set_plan_slot(self, m: str):
        self.plan_opts.slot_mode = m
        self._refresh_wizard_ui()

    def _set_plan_reboot(self, m: str):
        self.plan_opts.reboot_after = m
        self._refresh_wizard_ui()

    def _set_plan_wipe(self, w: bool):
        self.plan_opts.wipe_data = w
        self._refresh_wizard_ui()

    def _set_plan_verity(self, v: bool):
        self.plan_opts.disable_verity = v
        self._refresh_wizard_ui()

    def _update_rom_counts_badge(self):
        total = len(self.rom_items)
        excl = len(self.plan_opts.excluded_stems)
        active = max(0, total - excl)
        if total > 0:
            self.btn_rom_files.setText(f"Files ({active}/{total})" if excl > 0 else f"Files ({total})")

    def _toggle_logical_delete(self, part: str):
        p = part.strip().lower()
        if p in self.plan_opts.delete_logical_partitions:
            self.plan_opts.delete_logical_partitions.remove(p)
        else:
            self.plan_opts.delete_logical_partitions.append(p)
        self._refresh_wizard_ui()

    def _add_extra_imgs(self):
        files, _ = QFileDialog.getOpenFileNames(self, "Select Extra .img Files", "", "Image Files (*.img *.bin);;All Files (*.*)")
        for f in files:
            bname = os.path.basename(f)
            if is_known_partition_filename(bname):
                stem = guess_partition_from_filename(bname)
            else:
                picked = self._pick_partition_dialog(
                    initial_target="boot",
                    title=f"Flash '{bname}' to which partition?",
                    anchor=self.btn_add_extra_ex,
                    allow_slots=False,
                )
                stem = picked.removesuffix("_a").removesuffix("_b") if picked else None
                if not stem:
                    continue
            self.plan_opts.extra_files = [x for x in self.plan_opts.extra_files if x.target_stem != stem]
            self.plan_opts.extra_files.append(ExtraOverride(f, stem))
        self._refresh_wizard_ui()

    def _clear_extra_imgs(self):
        self.plan_opts.extra_files.clear()
        self._refresh_wizard_ui()

    def _jump_wizard(self, step: int):
        self.wizard_step = step
        self._refresh_wizard_ui()

    def _wiz_prev(self):
        self.wizard_step = max(0, self.wizard_step - 1)
        self._refresh_wizard_ui()

    def _wiz_next(self):
        self.wizard_step = min(4, self.wizard_step + 1)
        self._refresh_wizard_ui()

    def _refresh_wizard_ui(self):
        titles = [
            tr("ui_where_to_install_restart", "Where to install & restart"),
            tr("ui_erase_your_old_apps_data", "Erase your old apps & data?"),
            tr("ui_add_or_swap_any_img_files", "Add or swap any .img files?"),
            tr("ui_disable_dm_verity_verification", "Disable dm-verity Verification?"),
            tr("ui_check_your_choices", "Check Your Choices"),
        ]
        badges = [
            f"{tr('fg_step_1_of_4', 'STEP 1 OF 4')}  •  {tr('ui_boot_restart', 'Boot & Restart').upper()}",
            f"{tr('fg_step_2_of_4', 'STEP 2 OF 4')}  •  {tr('ui_erase_data', 'Erase Data').upper()}",
            f"{tr('fg_step_3_of_4', 'STEP 3 OF 4')}  •  {tr('ui_extra_files', 'Extra Files').upper()}",
            f"{tr('fg_step_4_of_4', 'STEP 4 OF 4')}  •  {tr('ui_dm_verity', 'dm-verity').upper()}",
            f"{tr('pc_step_summary_badge', 'STEP 5')}  •  {tr('pc_step_strip_summary', 'Summary').upper()}",
        ]
        step_names = (
            tr("pc_step_strip_boot", "Boot"),
            tr("pc_step_strip_wipe", "Wipe"),
            tr("pc_step_strip_files", "Files"),
            tr("pc_step_strip_verity", "Verity"),
            tr("pc_step_strip_summary", "Summary"),
        )
        self.lbl_wiz_badge.setText(badges[self.wizard_step])
        self.lbl_wiz_title.setText(titles[self.wizard_step])

        for idx, sb in enumerate(self.wiz_step_btns):
            if idx < self.wizard_step:
                sb.setText(f"✓  {step_names[idx]}")
                sb.setProperty("state", "done")
            elif idx == self.wizard_step:
                sb.setText(f"{idx + 1}  {step_names[idx]}")
                sb.setProperty("state", "current")
            else:
                sb.setText(f"{idx + 1}  {step_names[idx]}")
                sb.setProperty("state", "future")
            sb.style().unpolish(sb)
            sb.style().polish(sb)

        prev_idx = self.wiz_stack.currentIndex()
        self.wiz_stack.setCurrentIndex(self.wizard_step)
        if prev_idx != self.wizard_step:
            w_cur = self.wiz_stack.currentWidget()
            if w_cur is not None:
                eff = QGraphicsOpacityEffect(w_cur)
                w_cur.setGraphicsEffect(eff)
                anim = QPropertyAnimation(eff, b"opacity", w_cur)
                anim.setDuration(110)
                anim.setStartValue(0.78)
                anim.setEndValue(1.0)
                anim.setEasingCurve(QEasingCurve.OutCubic)
                anim.finished.connect(lambda: w_cur.setGraphicsEffect(None))
                anim.start()
        w_cur = self.wiz_stack.currentWidget()
        if w_cur is not None:
            target_h = max(120, w_cur.sizeHint().height())
            cur_mh = self.wiz_stack.maximumHeight()
            if cur_mh > 10000 or prev_idx == self.wizard_step:
                self.wiz_stack.setFixedHeight(target_h)
            else:
                self._wiz_h_anim = QPropertyAnimation(self.wiz_stack, b"maximumHeight", self)
                self._wiz_h_anim.setDuration(140)
                self._wiz_h_anim.setStartValue(self.wiz_stack.height())
                self._wiz_h_anim.setEndValue(target_h)
                self._wiz_h_anim.setEasingCurve(QEasingCurve.OutCubic)
                self._wiz_h_anim2 = QPropertyAnimation(self.wiz_stack, b"minimumHeight", self)
                self._wiz_h_anim2.setDuration(140)
                self._wiz_h_anim2.setStartValue(self.wiz_stack.height())
                self._wiz_h_anim2.setEndValue(target_h)
                self._wiz_h_anim2.setEasingCurve(QEasingCurve.OutCubic)
                self._wiz_h_anim.start()
                self._wiz_h_anim2.start()
        locked = getattr(self, "ui_locked", False)
        self.btn_wiz_back.setEnabled((not locked) and self.wizard_step > 0)
        self.btn_wiz_next.setVisible(self.wizard_step < 4)

        for m, b in (("a", self.btn_wiz_slot_a), ("b", self.btn_wiz_slot_b), ("ab", self.btn_wiz_slot_ab)):
            b.setSelected(self.plan_opts.slot_mode == m)
        for m, b in (("system", self.btn_reb_sys), ("bootloader", self.btn_reb_bl), ("recovery", self.btn_reb_stay)):
            b.setSelected(self.plan_opts.reboot_after == m)
        reb_lbl = {
            "system": tr("ui_restart_phone", "Restart Phone"),
            "bootloader": tr("ui_back_to_fastboot", "Reboot Bootloader"),
            "recovery": tr("ui_reboot_recovery", "Reboot Recovery"),
        }.get(self.plan_opts.reboot_after, self.plan_opts.reboot_after)
        slot_lbl = {
            "a": tr("pc_slot_a", "Slot A"),
            "b": tr("pc_slot_b", "Slot B"),
            "ab": tr("pc_slot_ab", "A + B"),
        }.get(self.plan_opts.slot_mode, f"Slot {self.plan_opts.slot_mode.upper()}")
        sel_prefix = tr("pc_selected_now", "Selected right now:")
        self.lbl_wiz_preview_s0.setText(f"{sel_prefix}  {slot_lbl}  •  {reb_lbl}")

        self.btn_wipe_yes.setSelected(self.plan_opts.wipe_data)
        self.btn_wipe_no.setSelected(not self.plan_opts.wipe_data)
        self.lbl_wiz_preview_s1.setText(
            f"{sel_prefix}  {tr('ui_yes_clean_flash', 'Clean Flash')} ({tr('ui_erases_all_apps_accounts_photos_internal_s', 'Erases user data & metadata')})"
            if self.plan_opts.wipe_data
            else f"{sel_prefix}  {tr('ui_no_dirty_flash', 'Dirty Flash')} ({tr('ui_keeps_existing_apps_photos_user_logins_saf', 'Keeps apps & user data')})"
        )

        has_extra = len(self.plan_opts.extra_files) > 0
        has_dels = len(self.plan_opts.delete_logical_partitions) > 0
        self.btn_add_extra_ex.setSelected(has_extra)
        self.btn_clr_extra_ex.setSelected(not has_extra and not has_dels)
        for lpart, db in self.logical_del_btns.items():
            is_del = lpart in self.plan_opts.delete_logical_partitions
            db.setProperty("selected", is_del)
            db.setText(f"✕ {lpart}" if is_del else lpart)
            db.style().unpolish(db); db.style().polish(db)
        if has_extra or has_dels:
            parts_desc = []
            if has_extra:
                parts_desc.append(", ".join(f"{os.path.basename(x.file_path)} → {x.target_stem}" for x in self.plan_opts.extra_files))
            if has_dels:
                parts_desc.append("Delete logical: " + ", ".join(self.plan_opts.delete_logical_partitions))
            self.lbl_extra_list.setText(f"{sel_prefix}  " + "  •  ".join(parts_desc))
        else:
            self.lbl_extra_list.setText(
                f"{sel_prefix}  {tr('ui_just_install_the_normal_files_that_came_in', 'Default verified ROM images (no custom overrides)')}"
            )

        self.btn_verity_yes.setSelected(self.plan_opts.disable_verity)
        self.btn_verity_no.setSelected(not self.plan_opts.disable_verity)
        self.lbl_wiz_preview_s3.setText(
            f"{sel_prefix}  {tr('ui_disables_dm_verity_vbmeta_verification_for', 'Disable dm-verity & verification (Port ROM / GSI mode)')}"
            if self.plan_opts.disable_verity
            else f"{sel_prefix}  {tr('ui_keeps_normal_official_dm_verity_verificati', 'Keep default Verified Boot enabled')}"
        )

        self.sum_btns[0].setTitle(tr("ui_boot_restart", "Boot & Restart"))
        self.sum_btns[0].setSubtitle(f"{slot_lbl} • {reb_lbl}")
        self.sum_btns[0].setTag(slot_lbl.upper())
        self.sum_btns[0].setTheme("#7CE8B7", "#123022")

        self.sum_btns[1].setTitle(tr("ui_erase_data", "Erase Data"))
        self.sum_btns[1].setSubtitle("Formats userdata + metadata" if self.plan_opts.wipe_data else "Keeps apps, photos & data")
        self.sum_btns[1].setTag("CLEAN" if self.plan_opts.wipe_data else "DIRTY")
        self.sum_btns[1].setTheme("#EF4444" if self.plan_opts.wipe_data else "#1ED484", "#351919" if self.plan_opts.wipe_data else "#123022")

        self.sum_btns[2].setTitle(tr("ui_extra_files", "Extra Files"))
        extra_sub = f"{len(self.plan_opts.extra_files)} custom override(s) attached" if has_extra else "Using stock verified ROM images"
        if has_dels:
            extra_sub += f" • Delete {len(self.plan_opts.delete_logical_partitions)} logical"
        self.sum_btns[2].setSubtitle(extra_sub)
        self.sum_btns[2].setTag(f"{len(self.plan_opts.extra_files)} FILE(S)" if has_extra else ("PORT CLEAN" if has_dels else "STOCK"))
        self.sum_btns[2].setTheme("#1ED484" if (has_extra or has_dels) else "#7CE8B7", "#123022" if (has_extra or has_dels) else "#131B17")

        self.sum_btns[3].setTitle(tr("ui_dm_verity", "dm-verity"))
        self.sum_btns[3].setSubtitle(
            "Verification disabled (Port/GSI)"
            if self.plan_opts.disable_verity
            else "Standard Verified Boot active"
        )
        self.sum_btns[3].setTag("DISABLED" if self.plan_opts.disable_verity else "DEFAULT")
        self.sum_btns[3].setTheme("#F59E0B" if self.plan_opts.disable_verity else "#1ED484", "#281D0D" if self.plan_opts.disable_verity else "#123022")

        can_flash = (len(self.rom_items) > 0 and self.wizard_step == 4 and self.current_mode.is_fastboot and not self.busy_usb and not locked)
        self.btn_start_flash.setVisible(len(self.rom_items) > 0 and self.wizard_step == 4 and not self.busy_usb)
        self.btn_start_flash.setEnabled(can_flash)

    def _show_current_wizard_info(self, anchor=None):
        info_map = {
            0: (
                tr("fg_boot_slot_auto_reboot", "Boot Slot & Auto Reboot"),
                tr("fg_phones_with_a_b_have_two_system_sides_slot", "Pick which A/B slot receives the ROM and what the phone does after flashing finishes."),
                tr("fg_keep_slot_a_and_restart_phone_system_only", "Slot A + Restart Phone is standard."),
            ),
            1: (
                tr("fg_erase_old_data_wipe", "Erase Old Data (Wipe)"),
                tr("fg_deletes_all_apps_photos_accounts_and_setti", "Clean Flash erases userdata; Dirty Flash keeps apps & data."),
                tr("fg_pick_yes_clean_flash_when_installing_a_new", "Pick Yes when switching ROM brands."),
            ),
            2: (
                tr("fg_add_or_swap_extra_files", "Add or Swap Extra Files"),
                tr("fg_lets_you_put_in_extra_img_files_like_super", "Attach super_empty.img or a Magisk/KernelSU patched boot.img."),
                tr("fg_pick_yes_if_your_guide_gave_you_super_empt", "Leave empty to flash default ROM files."),
            ),
            3: (
                tr("fg_disable_dm_verity_verification", "Disable dm-verity Verification"),
                tr("fg_disables_android_s_strict_dm_verity_vbmeta", "Patches vbmeta flags so Port ROMs and GSIs can boot."),
                tr("fg_pick_yes_for_port_roms_or_gsis_pick_keep_d", "Keep Default for stock/official ROMs."),
            ),
            4: (
                tr("ui_check_your_choices", "Check Your Choices"),
                tr("ui_tap_any_box_to_edit", "Click any summary tile to edit before tapping Start Flashing."),
                tr("action_start_flashing", "Nothing starts until you click Start Flashing."),
            ),
        }
        t, b, tip = info_map[self.wizard_step]
        show_info_popup(self, t, b, tip, anchor=anchor)

    def _start_rom_flash(self):
        if not self.rom_items:
            show_info_popup(self, "No ROM Loaded", "Pick a ROM archive or extracted folder first.")
            return
        self._dismiss_workspace_banner()
        self.last_failure_diag = {}
        self.flash_fix_card.setVisible(False)
        self.busy_usb = True
        self.is_paused = False
        self.is_cancelled = False
        self.flash_start_ts = time.time()
        self.flash_hints_box.setVisible(True)
        self.flash_prog_box.setVisible(True)
        self._set_pbar_failed(self.pbar_flash, False)
        self._set_pbar_failed(self.pbar_flash_file, False)
        self.pbar_flash.setValue(0)
        self.pbar_flash_file.setValue(0)
        self.lbl_flash_file_pct.setText("0%")
        self.lbl_flash_pct.setText("0%")
        self.btn_start_flash.setVisible(False)
        self.btn_pause_flash.setVisible(True)
        self.btn_cancel_flash.setVisible(True)
        self._set_ui_busy(True, allow_flash_ctl=True)

        def run():
            tstate = {"idx": -1, "t0": time.time(), "ema": 0.0, "last_ui": 0.0}
            diag_out = {}

            def _emit_prog(i: int, t: int, lbl: str, d: int, tot: int):
                now = time.time()
                if i != tstate["idx"]:
                    tstate["idx"] = i
                    tstate["t0"] = now
                    tstate["ema"] = 0.0
                    tstate["last_ui"] = 0.0
                elapsed = max(0.05, now - tstate["t0"])
                inst = (d / (1024 * 1024)) / elapsed if d > 0 else 0.0
                if inst > 0.01:
                    tstate["ema"] = inst if tstate["ema"] <= 0 else (0.35 * inst + 0.65 * tstate["ema"])
                if d == 0 or d >= tot or (now - tstate["last_ui"]) >= 0.06:
                    tstate["last_ui"] = now
                    self.signals.flash_progress.emit(i, t, lbl, d, tot, tstate["ema"])

            try:
                if self.use_provided_script and self.script_steps:
                    execute_parsed_script(
                        self.script_steps,
                        self.rom_items,
                        log_cb=lambda m: self.signals.log.emit(m),
                        progress_cb=lambda ov, st_p, lbl: self.signals.flash_progress.emit(ov, 100, lbl, st_p, 100, 0.0),
                        cancel_flag=lambda: self.is_cancelled,
                        proc_holder=self._active_proc,
                    )
                else:
                    execute_rom_flash(
                        self.rom_items,
                        self.plan_opts,
                        log_cb=lambda m: self.signals.log.emit(m),
                        progress_cb=_emit_prog,
                        pause_flag=lambda: self.is_paused,
                        cancel_flag=lambda: self.is_cancelled,
                        proc_holder=self._active_proc,
                        status_cb=lambda m, inf: self.signals.status_changed.emit(m, inf),
                        failure_info_out=diag_out,
                    )
                self.last_failure_diag = {}
                self.signals.task_finished.emit("rom_flash", True, "ROM Flashing completed!")
            except Exception as e:
                self.last_failure_diag = diag_out
                self.signals.task_finished.emit("rom_flash", False, str(e))

        threading.Thread(target=run, daemon=True).start()

    def _auto_free_space(self):
        if not self.rom_items or self.busy_usb:
            return
        self.flash_fix_card.setVisible(False)
        self.busy_usb = True
        self._set_ui_busy(True, allow_flash_ctl=False)

        def run():
            try:
                ok, msg = auto_free_logical_space(
                    self.rom_items,
                    self.plan_opts,
                    log_cb=lambda m: self.signals.log.emit(m),
                    proc_holder=self._active_proc,
                    cancel_flag=lambda: self.is_cancelled,
                )
                self.signals.task_finished.emit(
                    "auto_free", ok,
                    "Dynamic logical space freed — click Start Flashing to retry cleanly" if ok else msg,
                )
            except Exception as e:
                self.signals.task_finished.emit("auto_free", False, str(e))

        threading.Thread(target=run, daemon=True).start()

    def _switch_fastbootd(self):
        if self.busy_usb:
            return
        self.flash_fix_card.setVisible(False)
        self.busy_usb = True
        self._set_ui_busy(True, allow_flash_ctl=False)

        def run():
            try:
                self.signals.log.emit("↻ Rebooting to FastbootD…")
                ok, msg = fastboot_command(["reboot", "fastboot"], timeout=15.0, log_cb=lambda m: self.signals.log.emit(m))
                self.signals.task_finished.emit(
                    "switch_fd", ok,
                    "Switched to FastbootD — click Start Flashing to retry cleanly" if ok else (msg or "Failed rebooting to FastbootD"),
                )
            except Exception as e:
                self.signals.task_finished.emit("switch_fd", False, str(e))

        threading.Thread(target=run, daemon=True).start()

    def _on_flash_progress(self, idx: int, total: int, lbl: str, d: int, tot: int, speed: float):
        file_pct = max(0, min(100, int((d * 100) / max(1, tot))))
        overall = max(0, min(100, int(((idx + (d / max(1, tot))) / max(1, total)) * 100)))
        self.pbar_flash_file.setValue(file_pct)
        self.pbar_flash.setValue(overall)
        low = lbl.lower()
        is_fd = any(
            k in low
            for k in ("super", "fastbootd", "system", "vendor", "product", "odm", "mi_ext", "my_")
        ) and "vendor_boot" not in low and "vbmeta" not in low
        phase_txt = (
            "Phase: FastbootD  •  Dynamic / Logical Partitions"
            if is_fd
            else "Phase: Bootloader  •  Firmware & Boot Partitions"
        )
        self.lbl_flash_phase.setText(phase_txt)
        if is_fd:
            self.lbl_flash_hint_title.setText("FastbootD Stage Active  •  Keep USB Connected")
            self.lbl_flash_hint_body.setText(
                "Flashing dynamic partitions (system / vendor / product) inside userspace FastbootD. Phone rebooting to the orange/recovery-style screen is normal — do NOT unplug."
            )
        else:
            self.lbl_flash_hint_title.setText("Bootloader Firmware Stage  •  Do Not Touch Phone")
            self.lbl_flash_hint_body.setText(
                "Do NOT unplug your USB cable, press hardware buttons, or manually reboot the phone while partitions are flashing."
            )
        self.lbl_flash_file.setText(f"Current: {lbl}  ({format_bytes(d)} / {format_bytes(tot)})")
        self.lbl_flash_file_pct.setText(f"{file_pct}%")
        spd_part = f"  •  {speed:.1f} MB/s" if speed > 0.05 else ""
        self.lbl_flash_overall.setText(f"Sequence: Step {idx + 1} of {total}{spd_part}")
        self.lbl_flash_pct.setText(f"{overall}%")

    def _toggle_pause_flash(self):
        self.is_paused = not self.is_paused
        self.btn_pause_flash.setText("Resume" if self.is_paused else "Pause")
        self.signals.log.emit("⏸ Paused" if self.is_paused else "▶ Resumed")

    def _cancel_active_task(self):
        self.is_cancelled = True
        p = self._active_proc[0]
        if p is not None and p.poll() is None:
            try:
                p.terminate()
            except Exception:
                pass
        self.signals.log.emit("✗ Cancellation requested…")

    def _pick_single_img(self):
        p, _ = QFileDialog.getOpenFileName(self, "Select Partition Image", "", "Image Files (*.img *.bin *.raw);;All Files (*.*)")
        if p:
            self._load_single_img_path(p)

    def _load_single_img_path(self, p: str):
        self.single_img_path = p
        self.lbl_single_file.setText(f"{os.path.basename(p)} ({format_bytes(os.path.getsize(p))})")
        self.single_target_part = guess_partition_from_filename(os.path.basename(p))
        self.lbl_single_target.setText(f"Target: {self.single_target_part}")
        self.chk_disable_avb.setVisible(self.single_target_part.lower().startswith("vbmeta"))

    def _pick_partition_dialog(
        self,
        initial_target: str,
        title: str = "Choose Target Partition",
        anchor: Optional[QWidget] = None,
        allow_slots: bool = True,
    ) -> Optional[str]:
        dlg = QDialog(self)
        dlg.setWindowTitle(title)
        dlg.setWindowFlags(Qt.Dialog | Qt.FramelessWindowHint)
        dlg.setAttribute(Qt.WA_TranslucentBackground)
        pw, ph = compute_popup_size(self, min_w=540, min_h=500)
        dlg.resize(pw, ph)

        outer = QVBoxLayout(dlg)
        outer.setContentsMargins(16, 16, 16, 16)
        card = OneUiBubbleFrame("OneUiCardAlt")
        glow = QGraphicsDropShadowEffect(card)
        glow.setBlurRadius(34)
        glow.setOffset(0, 6)
        glow.setColor(QColor(30, 212, 132, 70))
        card.setGraphicsEffect(glow)
        outer.addWidget(card)

        lay = QVBoxLayout(card)
        lay.setSpacing(10)
        lay.setContentsMargins(20, 18, 20, 18)

        top = QHBoxLayout()
        lbl_t = QLabel(title)
        lbl_t.setStyleSheet("font-size: 16px; font-weight: 800; color: #F2F7F4;")
        btn_x = GlowButton("✕", glow_color="#8CA398")
        btn_x.setObjectName("InfoBtn")
        btn_x.clicked.connect(dlg.reject)
        top.addWidget(lbl_t, 1)
        top.addWidget(btn_x)
        lay.addLayout(top)

        # Target Slot suffix selector (Auto / Slot A / Slot B)
        cur_part = initial_target or "boot"
        init_slot = "_b" if (allow_slots and cur_part.endswith("_b")) else ("_a" if (allow_slots and cur_part.endswith("_a")) else "")
        slot_suffix = [init_slot]
        s_btns = {}
        if allow_slots:
            s_row = QHBoxLayout()
            s_row.setSpacing(8)
            for s_lbl, s_val in (("Auto / Direct", ""), ("Slot A (_a)", "_a"), ("Slot B (_b)", "_b")):
                sb = GlowButton(s_lbl)
                sb.setObjectName("SmallChipBtn")
                sb.setProperty("selected", s_val == init_slot)
                s_row.addWidget(sb, 1)
                s_btns[s_val] = sb
            lay.addLayout(s_row)

        search = QLineEdit()
        search.setPlaceholderText("Search partition (boot, init_boot, dtbo, vendor_boot...)")
        lay.addWidget(search)

        scroll = QScrollArea()
        scroll.setObjectName("PartScroll")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        grid_host = QWidget()
        grid_host.setObjectName("PartGridHost")
        grid = QGridLayout(grid_host)
        grid.setContentsMargins(10, 10, 10, 10)
        grid.setSpacing(8)
        scroll.setWidget(grid_host)
        lay.addWidget(scroll, 1)

        base_cur = cur_part.removesuffix("_a").removesuffix("_b")
        all_parts = list(dict.fromkeys(COMMON_PARTITIONS + ([base_cur] if base_cur else [])))
        chosen_part = [cur_part or "boot"]
        tile_btns: List[GlowButton] = []

        def select_tile(target_name: str):
            chosen_part[0] = target_name
            for tb in tile_btns:
                tb.setProperty("selected", tb.text() == target_name)
                tb.style().unpolish(tb)
                tb.style().polish(tb)

        def fill_grid():
            q = search.text().strip().lower()
            while grid.count():
                item = grid.takeAt(0)
                if item.widget() is not None:
                    item.widget().deleteLater()
            tile_btns.clear()
            filtered = []
            for p in all_parts:
                if q and q not in p.lower():
                    continue
                display = p
                if allow_slots and slot_suffix[0] and p not in ("super", "super_empty", "userdata", "metadata", "cache"):
                    display = f"{p}{slot_suffix[0]}"
                filtered.append((p, display))
            has_match = any(d == chosen_part[0] or p == base_cur for p, d in filtered)
            if filtered and not has_match:
                chosen_part[0] = filtered[0][1]
            for idx, (p, display) in enumerate(filtered):
                tb = GlowButton(display, glow_color="#1ED484")
                tb.setObjectName("PartTileBtn")
                is_sel = (display == chosen_part[0]) or (not slot_suffix[0] and p == base_cur and chosen_part[0] == cur_part)
                if is_sel:
                    chosen_part[0] = display
                tb.setProperty("selected", is_sel)
                tb.clicked.connect(lambda _, d=display: select_tile(d))
                grid.addWidget(tb, idx // 3, idx % 3)
                tile_btns.append(tb)
            grid.setRowStretch((len(filtered) + 2) // 3, 1)

        for sv, sb in s_btns.items():
            def on_s(checked=False, v=sv):
                slot_suffix[0] = v
                for k, btn in s_btns.items():
                    btn.setProperty("selected", k == v)
                    btn.style().unpolish(btn); btn.style().polish(btn)
                fill_grid()
            sb.clicked.connect(on_s)

        search.textChanged.connect(fill_grid)
        fill_grid()

        custom = QLineEdit()
        custom.setPlaceholderText("Or type exact target name (e.g. boot_b, vendor_boot_b)...")
        lay.addWidget(custom)

        btn = GlowButton("Select Partition")
        btn.setObjectName("PillPrimary")
        result_val = [None]

        def choose():
            val = custom.text().strip() or chosen_part[0]
            if val:
                result_val[0] = val
            dlg.accept()

        btn.clicked.connect(choose)
        lay.addWidget(btn)

        enable_click_outside_dismiss(dlg, card)
        animate_dialog_entrance(dlg, anchor=anchor or self.btn_chg_part, parent=self, keep_size=True)
        return result_val[0] if dlg.exec() == QDialog.Accepted else None

    def _change_single_partition(self):
        val = self._pick_partition_dialog(self.single_target_part, title="Choose Target Partition", anchor=self.btn_chg_part)
        if val:
            self.single_target_part = val
            self.lbl_single_target.setText(f"Target: {val}")
            self.chk_disable_avb.setVisible(val.lower().startswith("vbmeta"))

    def _start_single_flash(self):
        if not self.single_img_path or not os.path.exists(self.single_img_path):
            show_info_popup(self, tr("ui_flash_one_image", "No Image"), tr("ui_pick_a_rom_zip_or_an_extracted_folder", "Pick an .img file first."))
            return
        self._dismiss_workspace_banner()
        self.busy_usb = True
        self.is_cancelled = False
        self._single_start_ts = time.time()
        self.single_prog_wrap.setVisible(True)
        self.btn_cancel_single.setVisible(True)
        self.lbl_single_prog.setText(f"Flashing {self.single_target_part}…")
        self.lbl_single_pct.setText("0%")
        self.pbar_single.setValue(0)
        self._set_pbar_failed(self.pbar_single, False)
        self._set_ui_busy(True, allow_flash_ctl=False)

        def run():
            try:
                if not fastboot_has_device(cancel_flag=lambda: self.is_cancelled):
                    self.signals.task_finished.emit(
                        "single",
                        False,
                        "Cancelled" if self.is_cancelled else tr("status_no_phone", "No Fastboot device connected"),
                    )
                    return
                vmap = fastboot_getvars(cancel_flag=lambda: self.is_cancelled, proc_holder=self._active_proc)
                if self.is_cancelled:
                    self.signals.task_finished.emit("single", False, "Cancelled")
                    return
                cur_slot = vmap.get("current-slot", "")
                target = self.single_target_part
                if cur_slot and target not in ("super", "super_empty", "userdata", "metadata", "cache") and not target.endswith(("_a", "_b")):
                    target = f"{target}_{cur_slot}"
                self.signals.log.emit(f"🍃 Flashing {os.path.basename(self.single_img_path)} -> {target}…")
                ok, msg = fastboot_flash_file(
                    target,
                    self.single_img_path,
                    disable_verity=self.chk_disable_avb.isChecked(),
                    log_cb=lambda m: self.signals.log.emit(m),
                    progress_cb=lambda d, t: self.signals.single_progress.emit(
                        d, t, (d / (1024 * 1024)) / max(0.1, time.time() - self._single_start_ts)
                    ),
                    proc_holder=self._active_proc,
                    cancel_flag=lambda: self.is_cancelled,
                )
                self.signals.task_finished.emit("single", ok, f"Flashed {target}" if ok else msg)
            except Exception as e:
                self.signals.task_finished.emit("single", False, str(e))

        threading.Thread(target=run, daemon=True).start()

    def _on_single_progress(self, d: int, t: int, speed: float):
        pct = max(0, min(100, int((d * 100) / max(1, t))))
        self.pbar_single.setValue(pct)
        self.lbl_single_prog.setText(f"Flashing {self.single_target_part}  •  {speed:.1f} MB/s")
        self.lbl_single_pct.setText(f"{pct}%")

    def _open_zip_extractor(self):
        p, _ = QFileDialog.getOpenFileName(
            self,
            "Select ROM Archive or payload.bin",
            "",
            "ROM Packages (*.zip *.7z *.tar *.tar.gz *.tgz *.tar.xz *.txz *.tar.bz2 *.tbz2 *.tar.zst *.tzst *.gz *.xz *.bz2 *.zst *.bin);;All Files (*.*)",
        )
        if not p:
            return
        dlg = ZipExtractorDialog(self, p, self.signals)
        if dlg.exec() == QDialog.Accepted and dlg.selected_files:
            while self.extracted_box.count():
                item = self.extracted_box.takeAt(0)
                if item.widget():
                    item.widget().deleteLater()
            lbl = QLabel("Click an extracted file below to load it above for flashing:")
            lbl.setStyleSheet("color: #8BD8B5; font-size: 12px; font-weight: 700;")
            self.extracted_box.addWidget(lbl)
            for fpath in dlg.selected_files:
                b = GlowButton(f"Load {os.path.basename(fpath)}")
                b.setObjectName("ChoiceBtn")
                b.clicked.connect(lambda _, fp=fpath: self._load_single_img_path(fp))
                self.extracted_box.addWidget(b)
            msg_done = f"Extracted {len(dlg.selected_files)} image(s) to {dlg.out_dir}"
            self.signals.log.emit(f"✓ {msg_done}")
            self._show_workspace_banner(True, msg_done)

    def _pick_sideload_zip(self):
        p, _ = QFileDialog.getOpenFileName(self, "Select Recovery ZIP", "", "ZIP Packages (*.zip);;All Files (*.*)")
        if p:
            self.sideload_zip_path = p
            self.lbl_sideload_zip.setText(f"{os.path.basename(p)} ({format_bytes(os.path.getsize(p))})")

    def _adb_reboot(self, target: str):
        def run():
            try:
                args = ["reboot"] + ([target] if target else [])
                rc, out = run_tool("adb", args, timeout=15.0)
                if rc == 0:
                    self.signals.log.emit(f"✓ Sent ADB reboot:{target or 'system'}")
                else:
                    self.signals.log.emit(f"✗ ADB reboot failed: {out or 'No ADB device connected'}")
            except Exception as e:
                self.signals.log.emit(f"✗ ADB reboot failed: {e}")

        threading.Thread(target=run, daemon=True).start()

    def _start_sideload(self):
        if not self.sideload_zip_path or not os.path.exists(self.sideload_zip_path):
            show_info_popup(self, tr("ui_adb_sideload", "No ZIP"), tr("ui_choose_sideload_zip", "Pick a recovery .zip file first."))
            return
        self._dismiss_workspace_banner()
        self.busy_usb = True
        self.is_cancelled = False
        self._sideload_start_ts = time.time()
        self.sl_prog_wrap.setVisible(True)
        self.btn_cancel_sideload.setVisible(True)
        self.lbl_sideload_prog.setText("Sending package…")
        self.lbl_sideload_pct.setText("0%")
        self.pbar_sideload.setValue(0)
        self._set_pbar_failed(self.pbar_sideload, False)
        self._set_ui_busy(True, allow_flash_ctl=False)

        def run():
            try:
                if not adb_has_device(cancel_flag=lambda: self.is_cancelled):
                    self.signals.task_finished.emit(
                        "sideload",
                        False,
                        "Cancelled" if self.is_cancelled else "No ADB / Sideload device connected",
                    )
                    return
                ok, msg = adb_sideload_zip(
                    self.sideload_zip_path,
                    progress_cb=lambda d, t: self.signals.sideload_progress.emit(
                        d, t, (d / (1024 * 1024)) / max(0.1, time.time() - self._sideload_start_ts)
                    ),
                    log_cb=lambda m: self.signals.log.emit(m),
                    proc_holder=self._active_proc,
                    cancel_flag=lambda: self.is_cancelled,
                )
                self.signals.task_finished.emit("sideload", ok, msg)
            except Exception as e:
                self.signals.task_finished.emit("sideload", False, str(e))

        threading.Thread(target=run, daemon=True).start()

    def _on_sideload_progress(self, d: int, t: int, speed: float):
        pct = max(0, min(100, int((d * 100) / max(1, t))))
        self.pbar_sideload.setValue(pct)
        self.lbl_sideload_prog.setText(f"Sideloading ZIP  •  {speed:.1f} MB/s")
        self.lbl_sideload_pct.setText(f"{pct}%")

    def _attach_cmd_file(self):
        p, _ = QFileDialog.getOpenFileName(
            self,
            "Attach .img or .zip File",
            "",
            "Flashable Files (*.img *.bin *.raw *.zip);;All Files (*.*)",
        )
        if p:
            self.cmd_attached_path = p
            self.lbl_cmd_attached.setText(f"{os.path.basename(p)} ({format_bytes(os.path.getsize(p))})")
            self.cmd_attach_chip.setVisible(True)
            self.btn_cmd_attach.setIcon(svg_icon("attach", "#1ED484", 18))

    def _clear_cmd_file(self):
        self.cmd_attached_path = ""
        self.cmd_attach_chip.setVisible(False)
        self.btn_cmd_attach.setIcon(svg_icon("attach", "#8BD8B5", 18))

    def _animate_cmd_terminal_height(self, target_h: int):
        cur_h = self.cmd_terminal.height()
        if cur_h == target_h:
            return
        self._term_anim = QPropertyAnimation(self.cmd_terminal, b"minimumHeight", self)
        self._term_anim.setDuration(200)
        self._term_anim.setStartValue(cur_h)
        self._term_anim.setEndValue(target_h)
        self._term_anim.setEasingCurve(QEasingCurve.OutCubic)
        self._term_anim2 = QPropertyAnimation(self.cmd_terminal, b"maximumHeight", self)
        self._term_anim2.setDuration(200)
        self._term_anim2.setStartValue(cur_h)
        self._term_anim2.setEndValue(target_h)
        self._term_anim2.setEasingCurve(QEasingCurve.OutCubic)
        self._term_anim.start()
        self._term_anim2.start()

    def _clear_cmd_terminal(self):
        self.cmd_terminal.clear()
        self.cmd_line_count = 0
        self.btn_cmd_clear.setVisible(False)
        self._dismiss_workspace_banner()
        self._animate_cmd_terminal_height(42)

    def _on_cmd_line(self, line: str):
        self.signals.log.emit(line)
        self.cmd_terminal.appendPlainText(line)
        self.cmd_line_count += max(1, line.count("\n") + 1)
        self.btn_cmd_clear.setVisible(True)
        target_h = max(72, min(300, 26 + self.cmd_line_count * 19))
        self._animate_cmd_terminal_height(target_h)

    def _on_cmd_status(self, state: str, text: str):
        if state in ("success", "failed"):
            self.btn_cmd_cancel.setVisible(False)
            if getattr(self, "ui_locked", False) and self.busy_usb:
                self.busy_usb = False
                self._set_ui_busy(False)
        if state == "success":
            self._show_workspace_banner(True, text or "Command completed")
        elif state == "failed":
            self._show_workspace_banner(False, text or "Command failed")

    def _run_custom_command(self):
        raw = self.cmd_input.text().strip()
        if not raw or getattr(self, "busy_usb", False):
            return
        attached_path = self.cmd_attached_path
        tokens = raw.split()
        is_adb = False
        if tokens[0].lower() == "fastboot":
            tokens = tokens[1:]
        elif tokens[0].lower() == "adb":
            is_adb = True
            tokens = tokens[1:]

        if not tokens or tokens[0].lower() == "help":
            self.signals.cmd_line.emit(f"> {raw}")
            self.signals.cmd_line.emit(
                "Supported: flash <part> (with attached .img), adb sideload (with attached .zip), getvar <var>, erase <part>, -w, reboot [bootloader|fastboot|recovery], set_active <a|b>, devices, oem <cmd>, adb shell <cmd>"
            )
            self.signals.cmd_status.emit("success", "Help displayed")
            return

        self.busy_usb = True
        self.is_cancelled = False
        self.btn_cmd_cancel.setVisible(True)
        self._set_ui_busy(True, allow_flash_ctl=False)
        self.signals.cmd_status.emit("running", f"Running: {raw}")
        self.signals.cmd_line.emit(f"> {raw}")

        def run():
            try:
                use_adb = is_adb or tokens[0].lower() in ("shell", "sideload")
                run_args = list(tokens)
                cmd0 = run_args[0].lower()
                if use_adb:
                    if cmd0 == "sideload" and len(run_args) == 1:
                        if not attached_path or not os.path.isfile(attached_path):
                            self.signals.cmd_line.emit("✗ No .zip attached. Click Attach to pick a recovery ZIP.")
                            self.signals.cmd_status.emit("failed", "No ZIP attached")
                            return
                        run_args.append(attached_path)
                    if cmd0 != "devices" and not adb_has_device(cancel_flag=lambda: self.is_cancelled):
                        self.signals.cmd_line.emit("✗ Cancelled" if self.is_cancelled else "✗ No ADB device connected")
                        self.signals.cmd_status.emit("failed", "Cancelled" if self.is_cancelled else tr("status_no_phone", "No ADB device connected"))
                        return
                    rc, out = run_tool(
                        "adb",
                        run_args,
                        timeout=300.0 if cmd0 == "sideload" else 45.0,
                        line_cb=lambda s: self.signals.cmd_line.emit(s),
                        proc_holder=self._active_proc,
                        cancel_flag=lambda: self.is_cancelled,
                        abort_waiting_sec=2.5,
                    )
                    if self.is_cancelled or rc == -2:
                        self.signals.cmd_status.emit("failed", "Cancelled")
                    elif rc == 0:
                        self.signals.cmd_status.emit("success", f"ADB {run_args[0]} completed")
                    else:
                        self.signals.cmd_status.emit("failed", out.splitlines()[-1] if out.strip() else "ADB command failed")
                    return

                if cmd0 == "flash":
                    if len(run_args) < 2:
                        self.signals.cmd_line.emit("✗ Usage: fastboot flash <partition> (attach .img first)")
                        self.signals.cmd_status.emit("failed", "Missing partition name")
                        return
                    if len(run_args) == 2:
                        if not attached_path or not os.path.isfile(attached_path):
                            self.signals.cmd_line.emit(f"✗ No image attached for '{run_args[1]}'. Click Attach to pick an .img/.bin.")
                            self.signals.cmd_status.emit("failed", "No file attached")
                            return
                        run_args.append(attached_path)

                if cmd0 != "devices" and not fastboot_has_device(cancel_flag=lambda: self.is_cancelled):
                    self.signals.cmd_line.emit("✗ Cancelled" if self.is_cancelled else "✗ No Fastboot device connected")
                    self.signals.cmd_status.emit("failed", "Cancelled" if self.is_cancelled else tr("status_no_phone", "No Fastboot device connected"))
                    return

                rc, out = run_tool(
                    "fastboot",
                    run_args,
                    timeout=300.0 if cmd0 in ("flash", "update", "-w", "erase") else 25.0,
                    line_cb=lambda s: self.signals.cmd_line.emit(s),
                    proc_holder=self._active_proc,
                    cancel_flag=lambda: self.is_cancelled,
                    abort_waiting_sec=0.0 if cmd0 == "devices" else 2.5,
                )
                ok = (rc == 0) and ("failed" not in out.lower())
                if self.is_cancelled or rc == -2:
                    self.signals.cmd_status.emit("failed", "Cancelled")
                elif cmd0 == "devices" and not out.strip():
                    self.signals.cmd_line.emit("(no fastboot devices connected)")
                    self.signals.cmd_status.emit("failed", tr("status_no_phone", "No fastboot device"))
                elif ok:
                    self.signals.cmd_status.emit("success", f"Completed: {raw}")
                else:
                    self.signals.cmd_status.emit("failed", out.splitlines()[-1] if out.strip() else f"Fastboot failed ({rc})")
            finally:
                self._active_proc = [None]

        threading.Thread(target=run, daemon=True).start()

    def _reboot_device(self, target: str):
        self.cmd_input.setText(f"reboot {target}".strip())
        self._run_custom_command()

    def _set_device_slot(self, slot: str):
        self.cmd_input.setText(f"set_active {slot}")
        self._run_custom_command()

    def _format_userdata(self):
        if show_confirm_popup(
            self,
            tr("ui_format_data", "Format Data"),
            "This immediately erases all user data, apps, and internal storage on the connected phone. Continue?",
            yes_text=tr("pc_format_userdata", "Format Userdata"),
            no_text=tr("action_cancel", "Cancel"),
            caution=True,
            yes_glow="#EF4444",
            anchor=self.btn_format_userdata,
        ):
            self.cmd_input.setText("-w")
            self._run_custom_command()

    def _open_language_picker(self, anchor=None):
        chosen = show_language_picker(self, anchor=anchor)
        if chosen:
            set_language(chosen)
            self._retranslate_ui()
            meta = get_language_meta(chosen)
            self.signals.log.emit(f"🍃 {tr('pc_language', 'Language')}: {meta['native']} ({chosen})")

    def _retranslate_ui(self):
        self.setLayoutDirection(Qt.RightToLeft if is_rtl() else Qt.LeftToRight)
        self.btn_lang.setToolTip(tr("pc_select_language", "Choose App Language"))
        self.btn_tour.setToolTip(tr("ui_got_it", "Open App Guide"))
        self.btn_refresh.setToolTip(tr("action_reset", "Refresh USB Connection"))

        nav_keys = ("tab_flasher", "tab_partition", "tab_sideload", "tab_tools")
        nav_defaults = ("Flasher", "Partition", "Sideload", "Tools")
        for btn, k, d in zip(self.nav_btns, nav_keys, nav_defaults):
            btn.setText(f"   {tr(k, d)}")

        self.lbl_log_title.setText(tr("ui_leaves_log", "Leaves Log"))
        self.btn_copy_log.setText(tr("pc_copy", tr("ui_copy_logs", "Copy")))
        self.btn_clr_log.setText(tr("ui_clear", "Clear"))
        if not getattr(self, "_has_user_logs", False):
            self.log_box.setPlainText(tr("pc_ready_log", "🍃 Ready — connect phone in Fastboot, Recovery, OS ADB, or Sideload mode."))

        self.lbl_rom_card_title.setText(tr("ui_choose_rom_file_or_folder", "Choose ROM File or Folder"))
        if not self.rom_items:
            self.lbl_rom_path.setText(tr("ui_pick_a_rom_zip_or_an_extracted_folder", "Pick a ROM .zip, payload.bin, or an extracted folder"))
            self.btn_rom_files.setText(f"{tr('ui_files', 'Files')} (0)")
        else:
            self.btn_rom_files.setText(f"{tr('ui_files', 'Files')} ({len(self.rom_items)})")
        self.btn_pick_rom_zip.setText(tr("pc_rom_zip_btn", tr("ui_rom_zip_file", "ROM .zip / payload.bin")))
        self.btn_pick_rom_dir.setText(tr("ui_rom_folder", "ROM Folder"))

        self.lbl_slot_hdr.setText(tr("ui_target_slot", "Target Slot"))
        self.btn_wiz_slot_a.setTitle(tr("pc_slot_a", "Slot A"))
        self.btn_wiz_slot_a.setSubtitle(tr("pc_slot_a_sub", "Flash onto active A partitions"))
        self.btn_wiz_slot_a.setTag(tr("pc_tag_recommended", "Recommended"))
        self.btn_wiz_slot_b.setTitle(tr("pc_slot_b", "Slot B"))
        self.btn_wiz_slot_b.setSubtitle(tr("pc_slot_b_sub", "Flash onto standby B partitions"))
        self.btn_wiz_slot_b.setTag(tr("pc_tag_secondary", "Secondary"))
        self.btn_wiz_slot_ab.setTitle(tr("pc_slot_ab", "A + B"))
        self.btn_wiz_slot_ab.setSubtitle(tr("pc_slot_ab_sub", "Mirror critical images on both"))
        self.btn_wiz_slot_ab.setTag(tr("pc_tag_dual", "Dual Slot"))

        self.lbl_reb_hdr.setText(tr("ui_when_flashing_finishes", "When Flashing Finishes"))
        self.btn_reb_sys.setTitle(tr("ui_restart_phone", "Restart Phone"))
        self.btn_reb_sys.setSubtitle(tr("ui_turn_phone_back_on", "Boot straight into Android"))
        self.btn_reb_sys.setTag(tr("pc_tag_recommended", "Recommended"))
        self.btn_reb_bl.setTitle(tr("ui_bootloader", "Bootloader"))
        self.btn_reb_bl.setSubtitle(tr("ui_back_to_fastboot", "Reboot back into fastboot"))
        self.btn_reb_bl.setTag(tr("pc_tag_manual", "Manual"))
        self.btn_reb_stay.setTitle(tr("ui_reboot_recovery", "Reboot Recovery"))
        self.btn_reb_stay.setSubtitle(tr("ui_boot_into_recovery", "Boot straight into Recovery"))
        self.btn_reb_stay.setTag(tr("pc_tag_recovery", "Recovery"))

        self.lbl_wipe_prompt.setText(tr("ui_pick_yes_when_changing_to_a_new_rom_pick_n", "Erase your old apps & data? Pick Yes when switching ROMs, or No when dirty-flashing an update."))
        self.btn_wipe_yes.setTitle(tr("ui_yes_clean_flash", "Yes • Clean Flash"))
        self.btn_wipe_yes.setSubtitle(tr("ui_erases_all_apps_accounts_photos_internal_s", "Erases apps, accounts, photos & internal storage"))
        self.btn_wipe_no.setTitle(tr("ui_no_dirty_flash", "No • Dirty Flash"))
        self.btn_wipe_no.setSubtitle(tr("ui_keeps_existing_apps_photos_user_logins_saf", "Keeps existing apps, photos & user logins safe"))

        self.lbl_extra_prompt.setText(tr("ui_note_optional_you_can_attach_super_empty_i", "Attach super_empty.img, or a Magisk / KernelSU patched boot.img or init_boot.img:"))
        self.btn_add_extra_ex.setTitle(tr("ui_pick_img_files", "+ Pick .img Files"))
        self.btn_add_extra_ex.setSubtitle(tr("ui_attach_super_empty_img_rooted_boot_init_bo", "Attach super_empty.img, rooted boot / init_boot & more"))
        self.btn_clr_extra_ex.setTitle(tr("ui_no_keep_default", "No • Keep Default"))
        self.btn_clr_extra_ex.setSubtitle(tr("ui_just_install_the_normal_files_that_came_in", "Use the normal images that came in the ROM"))

        self.lbl_verity_prompt.setText(tr("ui_disable_dm_verity_verification", "Disable dm-verity Verification?"))
        self.btn_verity_yes.setTitle(tr("ui_yes", "Yes"))
        self.btn_verity_yes.setSubtitle(tr("ui_disables_dm_verity_vbmeta_verification_for", "Disables dm-verity & vbmeta verification for custom ports"))
        self.btn_verity_no.setTitle(tr("ui_keep_default", "Keep Default"))
        self.btn_verity_no.setSubtitle(tr("ui_keeps_normal_official_dm_verity_verificati", "Keeps normal official dm-verity verification active"))

        self.btn_wiz_back.setText(tr("action_back", "Back"))
        self.btn_wiz_next.setText(tr("action_continue", "Continue"))
        self.btn_start_flash.setText(tr("action_start_flashing", "Start Flashing"))
        self.btn_pause_flash.setText(tr("action_resume", "Resume") if self.is_paused else tr("action_pause", "Pause"))
        self.btn_cancel_flash.setText(tr("action_cancel", "Cancel"))

        self.lbl_single_title.setText(tr("ui_flash_one_image", "Flash One Image"))
        if not self.single_img_path:
            self.lbl_single_file.setText(tr("pc_no_img_selected", "No .img file selected"))
        self.lbl_single_target.setText(f"{tr('pc_target_prefix', 'Target:')} {self.single_target_part}")
        self.btn_pick_img.setText("  " + tr("pc_pick_img_file", tr("ui_choose_image", "Pick .img File")))
        self.btn_chg_part.setText(tr("action_change", "Change"))
        self.chk_disable_avb.setText(tr("ui_disable_avb", "Disable AVB"))
        self.btn_flash_single.setText(tr("pc_flash_partition", tr("action_start_flashing", "Flash Partition")))
        self.btn_cancel_single.setText(tr("action_cancel", "Cancel"))
        self.lbl_extract_title.setText(tr("ui_extract_1_or_more_img_from_zip", "Extract 1 or more img from zip"))
        self.lbl_extract_sub.setText(tr("ui_save_boot_init_boot_dtbo_to_downloads_for", "Save boot, init_boot, dtbo… to Downloads/LeafFlasher for KernelSU / Magisk patching"))
        self.btn_pick_zip_ex.setText("  " + tr("ui_pick_rom_zip_archive", "Pick ROM .zip Archive"))

        self.lbl_sideload_title.setText(tr("ui_adb_sideload", "ADB Sideload"))
        if not self.sideload_zip_path:
            self.lbl_sideload_zip.setText(tr("pc_no_zip_selected", "No recovery .zip selected"))
        self.btn_pick_sl.setText("  " + tr("pc_pick_zip_package", tr("ui_choose_sideload_zip", "Pick .zip Package")))
        self.lbl_quick_rec.setText(tr("ui_quick_recovery_actions", "Quick Recovery Actions"))
        quick_keys = ("ui_enter_sideload", "ui_reboot_recovery", "ui_reboot_system")
        quick_defs = ("Enter Sideload", "Reboot Recovery", "Reboot System")
        for b, k, d in zip(self.adb_quick_btns, quick_keys, quick_defs):
            b.setText(tr(k, d))
        self.btn_start_sideload.setText(tr("pc_start_sideload", tr("ui_adb_sideload", "Start ADB Sideload")))
        self.btn_cancel_sideload.setText(tr("action_cancel", "Cancel"))

        self.lbl_cmd_title.setText(tr("ui_command_runner", "Command Runner"))
        self.cmd_terminal.setPlaceholderText(tr("pc_cmd_term_ph", "$ Ready — type a command or attach an .img / .zip (e.g. fastboot flash boot)"))
        self.cmd_input.setPlaceholderText(tr("pc_cmd_in_ph", "e.g. fastboot flash boot, erase frp, -w, getvar all"))
        self.btn_cmd_clear.setText(tr("ui_clear", "Clear"))
        self.btn_cmd_run.setText(" " + tr("pc_run", tr("ui_run_command", "Run")))
        self.btn_cmd_cancel.setText(tr("action_cancel", "Cancel"))
        self.lbl_reboot_ctrl_title.setText(tr("ui_reboot_controls", "Reboot Controls"))
        reb_keys = ("ui_reboot_system", "ui_bootloader", "ui_fastbootd", "ui_recovery")
        reb_defs = ("Reboot System", "Bootloader", "Fastbootd", "Recovery")
        for b, k, d in zip(self.tools_reboot_btns, reb_keys, reb_defs):
            b.setText(tr(k, d))
        self.lbl_slot_ctrl_title.setText(tr("ui_set_active_slot", "Set Active Slot"))
        self.lbl_format_title.setText(tr("ui_format_data", "Format Data"))
        self.lbl_format_sub.setText(tr("ui_erases_all_files_apps_lock_data", "Erases all files, apps & lock data"))
        self.btn_format_userdata.setText(tr("pc_format_userdata", tr("ui_format_data", "Format Userdata")))
        self.lbl_grab_logs_title.setText(tr("pc_grab_logs_title", "Grab Device Logs"))
        self.lbl_grab_logs_sub.setText(tr("pc_grab_logs_sub", "Capture dmesg, logcat, recovery.log, pstore & fastboot getvar across OS ADB, Recovery, Bootloader & FastbootD"))
        self.btn_grab_logs.setText(" " + tr("pc_grab_logs_btn", "Grab Device Logs"))
        self.btn_cancel_logs.setText(tr("action_cancel", "Cancel"))
        self.btn_open_logs_dir.setText(" " + tr("pc_open_logs_btn", "Open Folder"))
        self.btn_fix_driver.setText(tr("pc_driver_fix_btn", "Fix USB Driver"))

        self._update_status_card(self.current_mode, self.current_info)
        self._refresh_wizard_ui()

    def _reset_unpacked_rom_state(self):
        self.rom_items = []
        self.rom_source_path = ""
        self.rom_unpacked_dir = ""
        self.lbl_rom_verified.setVisible(False)
        self.lbl_rom_path.setVisible(True)
        self.lbl_rom_path.setText(tr("ui_pick_a_rom_zip_or_an_extracted_folder", "Pick a ROM .zip, payload.bin, or an extracted folder"))
        self.btn_rom_files.setText(f"{tr('ui_files', 'Files')} (0)")
        self.btn_rom_files.setIcon(svg_icon("factcheck", "#8CA398", 15))
        self.btn_rom_files.setProperty("ready", False)
        self.btn_rom_files.setEnabled(False)
        self.btn_rom_files.update()
        self._refresh_wizard_ui()

    def _offer_cleanup_unpacked_dir(self):
        target_dir = self.rom_unpacked_dir
        if not target_dir or not os.path.isdir(target_dir):
            return
        size_str = format_bytes(dir_size_bytes(target_dir))
        confirmed = show_confirm_popup(
            self,
            tr("pc_clean_title", "Clean Unpacked Storage?"),
            tr(
                "pc_clean_body",
                "Flashing finished cleanly!\n\nUnpacked work folder:\n{path}\nStorage used: {size}\n\nDelete these unpacked temporary files to free space on your PC?",
                path=target_dir,
                size=size_str,
            ),
            yes_text=tr("pc_clean_delete", "Clean Storage"),
            no_text=tr("pc_clean_keep", "Keep Files"),
            caution=False,
            yes_glow="#1ED484",
        )
        if confirmed:
            try:
                shutil.rmtree(target_dir)
                self._reset_unpacked_rom_state()
                cleaned_msg = tr("pc_clean_done", "Cleaned unpacked work directory ({size} freed)", size=size_str)
                self._show_workspace_banner(True, cleaned_msg)
                self.signals.log.emit("✓ " + cleaned_msg)
            except Exception as exc:
                self.signals.log.emit(f"✗ Cleanup error: {exc}")
        else:
            self.signals.log.emit(
                "🍃 " + tr("pc_clean_kept", "Kept unpacked files in {name}", name=os.path.basename(target_dir))
            )

    def _on_task_finished(self, name: str, ok: bool, msg: str):
        self.busy_usb = False
        self._poll_in_flight = False
        self._busy_disconnect_misses = 0
        self._active_proc = [None]
        self.btn_pause_flash.setVisible(False)
        self.btn_cancel_flash.setVisible(False)
        self.btn_cancel_single.setVisible(False)
        self.btn_cancel_sideload.setVisible(False)
        self.btn_cmd_cancel.setVisible(False)
        self.btn_cancel_logs.setVisible(False)
        self.flash_hints_box.setVisible(False)
        self.unpack_box.setVisible(False)
        for row_w, _, _, _ in self.unpack_worker_rows:
            row_w.setVisible(False)
        if name == "unpack" and not ok:
            self.rom_unpacked_dir = ""
            self.lbl_rom_path.setVisible(True)
            self.lbl_rom_path.setText(tr("ui_pick_a_rom_zip_or_an_extracted_folder", "Pick a ROM .zip, payload.bin, or an extracted folder"))
        if name == "rom_flash" and not ok and self.last_failure_diag:
            diag = self.last_failure_diag
            self.lbl_fix_title.setText(diag.get("title") or "Flashing Failed")
            self.lbl_fix_body.setText(diag.get("explanation") or msg)
            self.btn_fix_auto_space.setVisible(bool(diag.get("can_auto_fix_space")))
            self.btn_fix_switch_fd.setVisible(bool(diag.get("can_switch_fastbootd")))
            self.flash_fix_card.setVisible(True)
        elif name == "rom_flash" and ok:
            self.flash_fix_card.setVisible(False)
        if not ok:
            self._set_pbar_failed(self.pbar_flash, True)
            self._set_pbar_failed(self.pbar_flash_file, True)
            self._set_pbar_failed(self.pbar_single, True)
            self._set_pbar_failed(self.pbar_sideload, True)
            self._set_pbar_failed(self.pbar_logs, True)
            if self.pbar_single._target <= 0.0:
                self.single_prog_wrap.setVisible(False)
            if self.pbar_sideload._target <= 0.0:
                self.sl_prog_wrap.setVisible(False)
            if self.pbar_logs._target <= 0.0:
                self.logs_prog_wrap.setVisible(False)
        self._set_ui_busy(False)
        self._refresh_wizard_ui()
        self._poll_usb_async()
        self._show_workspace_banner(ok, msg)
        self.signals.log.emit(("✓ " if ok else "✗ ") + msg)
        show_info_popup(
            self,
            "Operation Completed" if ok else "Operation Failed",
            msg,
            caution=not ok,
        )
        if name == "rom_flash" and ok:
            self._offer_cleanup_unpacked_dir()

    def _show_tour(self, anchor=None):
        body = (
            f"1. {tr('fg_connect_your_phone', 'Connect Your Phone')}\n"
            f"{tr('fg_plug_the_other_phone_into_this_phone_using', 'Plug your phone into your PC using a USB cable in Fastboot or Recovery ADB Sideload mode.')}\n\n"
            f"2. {tr('fg_pick_rom_answer_4_questions', 'Pick ROM & Answer 4 Questions')}\n"
            f"{tr('fg_tap_choose_rom_to_pick_a_zip_or_rom_folder', 'Choose a ROM .zip, payload.bin, or folder and step through Boot, Wipe, Extra Files, and dm-verity.')}\n\n"
            f"3. {tr('fg_one_file_or_sideload', 'One File or Sideload')}\n"
            f"{tr('fg_want_to_flash_just_one_file_like_rooted_bo', 'Use Partition to flash one .img or extract boot/init_boot, or Sideload for Recovery ZIPs.')}\n\n"
            f"4. {tr('fg_watch_progress_tools', 'Watch Progress & Tools')}\n"
            f"{tr('fg_while_flashing_runs_everything_unnecessary', 'Watch live transfer progress, Pause/Cancel anytime, or use Tools for reboots and commands.')}"
        )
        dlg = QDialog(self)
        dlg.setWindowTitle("Leaf Flasher Guide & Updates")
        dlg.setWindowFlags(Qt.Dialog | Qt.FramelessWindowHint)
        dlg.setAttribute(Qt.WA_TranslucentBackground)
        dlg.setMinimumWidth(540)
        dlg.setMaximumWidth(640)

        lay = QVBoxLayout(dlg)
        lay.setContentsMargins(16, 16, 16, 16)
        card = OneUiBubbleFrame("OneUiCardAlt")
        glow = QGraphicsDropShadowEffect(card)
        glow.setBlurRadius(34)
        glow.setOffset(0, 6)
        glow.setColor(QColor(30, 212, 132, 70))
        card.setGraphicsEffect(glow)

        cl = QVBoxLayout(card)
        cl.setSpacing(12)
        cl.setContentsMargins(22, 20, 22, 20)

        top = QHBoxLayout()
        lbl_t = QLabel("Leaf Flasher Guide & Updates")
        lbl_t.setStyleSheet("font-size: 17px; font-weight: 800; color: #F2F7F4;")
        btn_x = GlowButton("✕", glow_color="#8CA398")
        btn_x.setObjectName("InfoBtn")
        btn_x.clicked.connect(dlg.accept)
        top.addWidget(lbl_t, 1)
        top.addWidget(btn_x)
        cl.addLayout(top)

        lbl_b = QLabel(body)
        lbl_b.setWordWrap(True)
        lbl_b.setStyleSheet("font-size: 12px; color: #D6E6DE; font-weight: 600;")
        cl.addWidget(lbl_b)

        upd_box = OneUiBubbleFrame("InnerTile")
        ul = QVBoxLayout(upd_box)
        ul.setContentsMargins(12, 10, 12, 10)
        ul.setSpacing(8)
        lbl_ut = QLabel("Update App & Support Links (100% Offline)")
        lbl_ut.setStyleSheet("color: #7CE8B7; font-size: 12px; font-weight: 800; background: transparent; border: none;")
        ul.addWidget(lbl_ut)
        urow = QHBoxLayout()
        urow.setSpacing(6)
        b_pc = GlowButton("PC Releases", glow_color="#1ED484")
        b_pc.setObjectName("SmallChipBtn")
        b_pc.clicked.connect(lambda: webbrowser.open("https://github.com/devvsid/LeafFlasher-PC/releases"))
        b_and = GlowButton("Android Releases", glow_color="#38BDF8")
        b_and.setObjectName("SmallChipBtn")
        b_and.clicked.connect(lambda: webbrowser.open("https://github.com/devvsid/LeafFlasher/releases"))
        b_tg = GlowButton("@leafflashersupport", glow_color="#8BD8B5")
        b_tg.setObjectName("SmallChipBtn")
        b_tg.clicked.connect(lambda: webbrowser.open("https://t.me/leafflashersupport"))
        urow.addWidget(b_pc)
        urow.addWidget(b_and)
        urow.addWidget(b_tg)
        ul.addLayout(urow)
        cl.addWidget(upd_box)

        b_ok = GlowButton(tr("ui_got_it", "Got It"), glow_color="#1ED484")
        b_ok.setObjectName("PillPrimary")
        b_ok.clicked.connect(dlg.accept)
        cl.addWidget(b_ok)

        lay.addWidget(card)
        enable_click_outside_dismiss(dlg, card)
        animate_dialog_entrance(dlg, anchor=anchor, parent=self)
        dlg.exec()


def main():
    if sys.platform == "win32":
        try:
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("sidimp.LeafFlasher.Desktop.1")
        except Exception:
            pass
    QApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    app = QApplication(sys.argv)
    ico_path = resource_path(os.path.join("assets", "icon.ico"))
    png_path = resource_path(os.path.join("assets", "icon.png"))
    primary_icon = ico_path if sys.platform == "win32" else png_path
    fallback_icon = png_path if sys.platform == "win32" else ico_path
    if os.path.exists(primary_icon):
        app.setWindowIcon(QIcon(primary_icon))
    elif os.path.exists(fallback_icon):
        app.setWindowIcon(QIcon(fallback_icon))
    load_app_fonts(app)
    app.setStyleSheet(ONEUI_STYLESHEET)
    win = LeafFlasherMainWindow()
    win.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
