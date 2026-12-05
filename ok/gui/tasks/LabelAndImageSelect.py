import os

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)
from qfluentwidgets import LineEdit

from ok.gui.tasks.ConfigLabelAndWidget import ConfigLabelAndWidget
from ok.util.file import get_path_relative_to_exe

_IMAGE_EXTENSIONS = (".png", ".jpg", ".jpeg", ".webp", ".bmp")

_SELECTED_STYLE = (
    "QFrame#portraitCard { border: 2px solid #ff8a00; border-radius: 8px; "
    "background: rgba(255, 138, 0, 30); }"
)
_NORMAL_STYLE = (
    "QFrame#portraitCard { border: 2px solid transparent; border-radius: 8px; }"
)

# 已知角色首字拼音首字母（保证排序正确，其他字走 GBK 区间兜底）
_INITIAL_OVERRIDES = {
    "九": "J", "凛": "L", "凯": "K", "千": "Q", "卡": "K", "卢": "L", "友": "Y",
    "奥": "A", "娜": "N", "安": "A", "小": "X", "尼": "N", "布": "B", "希": "X",
    "梅": "M", "欧": "O", "泰": "T", "海": "H", "特": "T", "玛": "M", "米": "M",
    "绯": "F", "维": "W", "罗": "L", "艾": "A", "莉": "L", "蒂": "D", "蕾": "L",
    "贝": "B", "赛": "S", "达": "D", "阿": "A", "雨": "Y", "麦": "M", "黛": "D",
    "琳": "L", "妮": "N", "席": "X", "德": "D", "路": "L", "丽": "L", "百": "B",
    "伊": "Y", "利": "L", "爱": "A", "蔷": "Q", "尤": "Y", "佩": "P", "席": "X",
}

_GBK_INITIAL_RANGES = (
    ("A", -20319, -20284), ("B", -20283, -19776), ("C", -19775, -19219),
    ("D", -19218, -18711), ("E", -18710, -18527), ("F", -18526, -18240),
    ("G", -18239, -17923), ("H", -17922, -17418), ("I", -17417, -16475),
    ("J", -16474, -16213), ("K", -16212, -15641), ("L", -15640, -15166),
    ("M", -15165, -14923), ("N", -14922, -14915), ("O", -14914, -14631),
    ("P", -14630, -14150), ("Q", -14149, -14091), ("R", -14090, -13319),
    ("S", -13318, -12839), ("T", -12838, -12557), ("U", -12556, -11848),
    ("V", -11847, -11056), ("W", -11055, -10247), ("X", -10246, -9589),
    ("Y", -9588, -9010), ("Z", -9009, -8300),
)


def name_initial(name: str) -> str:
    """返回名字第一个字的拼音首字母（A-Z），无法识别时返回 '#'。"""
    if not name:
        return "#"
    first = name[0]
    if first.isascii() and first.isalnum():
        return first.upper()
    if first in _INITIAL_OVERRIDES:
        return _INITIAL_OVERRIDES[first]
    try:
        code = first.encode("gbk")
    except Exception:
        return "#"
    if len(code) != 2:
        return "#"
    value = code[0] * 256 + code[1] - 65536
    for letter, low, high in _GBK_INITIAL_RANGES:
        if low <= value <= high:
            return letter
    return "#"


def sort_portraits(entries):
    """按名字首字拼音首字母 A-Z 排序，同首字母按名字排序。"""
    return sorted(entries, key=lambda item: (name_initial(item[0]), item[0]))


_MEMBER_CARD_LIST_KEYS = (
    "闪光优先级",
    "移除卡牌列表",
    "闪光卡牌列表",
    "复制卡牌列表",
    "需要冥想的卡牌",
)


def _load_member_cards(member: str):
    """从随包卡牌目录取该主战员的卡名（去重，保持目录顺序）。"""
    if not member:
        return []
    import sys

    tasks_dir = os.path.abspath(
        os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "ok_tasks")
    )
    if os.path.isdir(tasks_dir) and tasks_dir not in sys.path:
        sys.path.insert(0, tasks_dir)
    try:
        import card_browser

        cards = card_browser.load_cards()
    except Exception:
        return []
    names = []
    seen = set()
    for card in cards:
        if str(card.get("char") or "").strip() != member:
            continue
        name = str(card.get("name") or "").strip()
        if name and name not in seen:
            seen.add(name)
            names.append(name)
    return names


class PortraitCard(QFrame):
    """可点击的立绘卡片。"""

    def __init__(self, name: str, image_path: str, image_height: int, on_selected):
        super().__init__()
        self.name = name
        self._on_selected = on_selected
        self.setObjectName("portraitCard")
        self.setCursor(Qt.PointingHandCursor)
        self.setStyleSheet(_NORMAL_STYLE)
        self.setFixedWidth(max(56, int(image_height * 0.78)))

        layout = QVBoxLayout(self)
        layout.setContentsMargins(4, 4, 4, 4)
        layout.setSpacing(2)

        self.image_label = QLabel()
        self.image_label.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.image_label.setAlignment(Qt.AlignCenter)
        self.image_label.setFixedHeight(image_height)
        pixmap = QPixmap(image_path)
        if not pixmap.isNull():
            self.image_label.setPixmap(
                pixmap.scaledToHeight(image_height, Qt.SmoothTransformation)
            )
        layout.addWidget(self.image_label)

        self.name_label = QLabel(name)
        self.name_label.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.name_label.setAlignment(Qt.AlignCenter)
        self.name_label.setWordWrap(True)
        layout.addWidget(self.name_label)

    def set_selected(self, selected: bool):
        self.setStyleSheet(_SELECTED_STYLE if selected else _NORMAL_STYLE)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self._on_selected(self.name)
        super().mousePressEvent(event)


class PortraitPickerDialog(QDialog):
    """全部立绘的选择弹窗（按首字母排序）。"""

    def __init__(self, portraits, current_name: str, parent=None):
        super().__init__(parent)
        self.setWindowTitle("选择主战员立绘")
        self.resize(780, 560)
        self.selected = None

        layout = QVBoxLayout(self)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        container = QWidget()
        grid = QGridLayout(container)
        grid.setContentsMargins(8, 8, 8, 8)
        grid.setSpacing(8)

        columns = 6
        for index, (name, path) in enumerate(portraits):
            card = PortraitCard(name, path, 100, self._choose)
            card.set_selected(name == current_name)
            grid.addWidget(card, index // columns, index % columns)
        grid.setRowStretch(grid.rowCount(), 1)
        scroll.setWidget(container)
        layout.addWidget(scroll, 1)

        buttons = QHBoxLayout()
        buttons.addStretch(1)
        cancel_button = QPushButton("取消")
        cancel_button.clicked.connect(self.reject)
        buttons.addWidget(cancel_button)
        layout.addLayout(buttons)

    def _choose(self, name: str):
        self.selected = name
        self.accept()


class _PortraitSlot(QFrame):
    """只容纳一张立绘的方框，点击后弹出选择窗。"""

    clicked = Signal()

    def __init__(self, width=104, height=140):
        super().__init__()
        self.setFixedSize(width, height)
        self.setCursor(Qt.PointingHandCursor)
        self.setStyleSheet(
            "QFrame { border: 1px dashed rgba(255, 255, 255, 90); border-radius: 8px; }"
        )
        self.image_height = height - 34

        layout = QVBoxLayout(self)
        layout.setContentsMargins(4, 4, 4, 4)
        layout.setSpacing(2)

        self.image_label = QLabel()
        self.image_label.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.image_label.setAlignment(Qt.AlignCenter)
        self.image_label.setFixedHeight(self.image_height)
        layout.addWidget(self.image_label)

        self.name_label = QLabel("未选择")
        self.name_label.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.name_label.setAlignment(Qt.AlignCenter)
        layout.addWidget(self.name_label)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.clicked.emit()
        super().mousePressEvent(event)


class LabelAndImageSelect(ConfigLabelAndWidget):
    """主战员立绘选择框。

    方框在上、名字输入框在下、整体居中；点击方框弹出全部立绘（按首字母 A-Z 排序），
    选中后把名字写入配置，输入框同步显示。
    """

    def __init__(self, config_desc, config, key: str, options=None):
        super().__init__(config_desc, config, key)
        options = options or {}
        self.key = key
        self.target_key = options.get("target_key") or key
        folder = options.get("folder") or "ok_tasks/assets/portraits"
        self.folder = folder if os.path.isabs(folder) else get_path_relative_to_exe(folder)
        self.portraits = sort_portraits(self._scan_portraits())
        self._portrait_map = dict(self.portraits)

        self.slot = _PortraitSlot()
        self.slot.clicked.connect(self._open_picker)

        self.name_edit = LineEdit()
        self.name_edit.setFixedWidth(170)
        self.name_edit.setAlignment(Qt.AlignCenter)
        self.name_edit.textChanged.connect(self._name_changed)

        container = QWidget()
        column = QVBoxLayout(container)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(4)
        column.addWidget(self.slot, alignment=Qt.AlignHCenter)
        column.addWidget(self.name_edit, alignment=Qt.AlignHCenter)
        self.add_widget(container, stretch=0)

        self.update_value()

    def _scan_portraits(self):
        entries = []
        if os.path.isdir(self.folder):
            for filename in sorted(os.listdir(self.folder)):
                stem, ext = os.path.splitext(filename)
                if ext.lower() in _IMAGE_EXTENSIONS:
                    entries.append((stem, os.path.join(self.folder, filename)))
        return entries

    def _current_name(self):
        return (self.config.get(self.target_key) or "").strip()

    def update_value(self):
        name = self._current_name()
        if self.name_edit.text() != name:
            self.name_edit.blockSignals(True)
            self.name_edit.setText(name)
            self.name_edit.blockSignals(False)

        path = self._portrait_map.get(name)
        pixmap = QPixmap(path) if path else QPixmap()
        if not pixmap.isNull():
            self.slot.image_label.setPixmap(
                pixmap.scaledToHeight(self.slot.image_height, Qt.SmoothTransformation)
            )
            self.slot.image_label.setText("")
            self.slot.name_label.setText(name)
            self.slot.setStyleSheet(
                "QFrame { border: 1px solid rgba(255, 255, 255, 70); border-radius: 8px; }"
            )
        else:
            self.slot.image_label.setPixmap(QPixmap())
            self.slot.image_label.setText("+")
            self.slot.image_label.setStyleSheet(
                "QLabel { font-size: 40px; color: rgba(255, 255, 255, 170); }"
            )
            self.slot.name_label.setText(name or "未选择")
            self.slot.setStyleSheet(
                "QFrame { border: 1px dashed rgba(255, 255, 255, 90); border-radius: 8px; }"
            )

    def _name_changed(self, text: str):
        value = text.strip()
        previous = str(self.config.get(self.key) or "").strip()
        if self.config.get(self.key) != value:
            self.update_config(value)
        if self.target_key != self.key:
            try:
                self.config[self.target_key] = value
            except Exception:
                pass
        if value and value != previous:
            # 手动改名也按“换主战员”处理：清空 5 个卡牌列表并以新主战员为准
            for key in _MEMBER_CARD_LIST_KEYS:
                try:
                    if self.config.get(key):
                        self.config[key] = []
                except Exception:
                    pass
            self._apply_member_card_options(value)
        self.update_value()

    def _open_picker(self):
        if not self.portraits:
            return
        dialog = PortraitPickerDialog(self.portraits, self._current_name(), self)
        if dialog.exec() == QDialog.Accepted and dialog.selected:
            self._select_name(dialog.selected)

    def _select_name(self, name: str):
        previous = str(self.config.get(self.key) or "").strip()
        self.name_edit.blockSignals(True)
        self.name_edit.setText(name)
        self.name_edit.blockSignals(False)
        self.update_config(name)
        if self.target_key != self.key:
            try:
                self.config[self.target_key] = name
            except Exception:
                pass
        if name != previous:
            # 换了主战员：5 个卡牌列表以新主战员为主，旧卡牌清空
            for key in _MEMBER_CARD_LIST_KEYS:
                try:
                    if self.config.get(key):
                        self.config[key] = []
                except Exception:
                    pass
        self.update_value()
        self._refresh_siblings()
        self._apply_member_card_options(name)

    def _apply_member_card_options(self, member: str):
        """选中主战员后，只把该主战员的卡作为「可选候选」挂到 5 个列表的编辑弹窗，
        不写入配置、不预选任何卡。"""
        names = _load_member_cards(member)
        if not names:
            return
        card = self._find_config_card()
        widgets = getattr(card, "config_widget_by_key", {}) if card is not None else {}
        for key in _MEMBER_CARD_LIST_KEYS:
            widget = widgets.get(key)
            if widget is None or not hasattr(widget, "options_available"):
                continue
            try:
                widget.options_available = list(names)
                widget.update_value()
            except Exception:
                pass

    def _find_config_card(self):
        widget = self.parentWidget()
        while widget is not None:
            if hasattr(widget, "config_widget_by_key"):
                return widget
            widget = widget.parentWidget()
        return None

    def _refresh_siblings(self):
        widget = self.parentWidget()
        while widget is not None:
            updater = getattr(widget, "update_config", None)
            if callable(updater) and hasattr(widget, "config_widget_by_key"):
                try:
                    updater()
                except Exception:
                    pass
                return
            widget = widget.parentWidget()
