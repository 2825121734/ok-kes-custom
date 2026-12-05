"""卡牌 / 装备图标选择器：和主战员立绘选择器一样的交互。

配置值是一个名字列表；界面上一行展示已选图标的缩略图（带 × 移除），
点「+」弹出全部图标（可搜索、可多选），确认后写回配置。
"""

import os
import re

from PySide6.QtCore import Qt, QTimer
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

_WORKING_DIR = os.path.dirname(
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
)
_ICON_ROOT = os.path.join(_WORKING_DIR, "ok_tasks", "assets", "item_icons")

_SELECTED_STYLE = (
    "QFrame#itemCard { border: 2px solid #ff8a00; border-radius: 8px; "
    "background: rgba(255, 138, 0, 30); }"
)
_NORMAL_STYLE = "QFrame#itemCard { border: 2px solid transparent; border-radius: 8px; }"

# 这五个卡牌列表只显示/选择刷存档主战员自己的卡
_MEMBER_LIST_KEYS = {
    "闪光优先级",
    "移除卡牌列表",
    "闪光卡牌列表",
    "复制卡牌列表",
    "需要冥想的卡牌",
}

_MEMBER_ORDER_KEYS = _MEMBER_LIST_KEYS | {"卡牌奖励优先级"}

# 出击模式的这些列表：只把出战主战员的卡置顶，不隐藏其它卡
_SORTIE_ORDER_KEYS = {
    "出牌优先级",
    "获得卡牌优先级",
    "移除卡牌列表",
    "复制卡牌列表",
    "闪光卡牌列表",
    "丢弃卡牌优先级",
    "卡牌奖励优先级",
}


def _base_card_name(name):
    """卡名归一化：去掉 协作：/契约： 前缀和（强化）等后缀，得到基础卡名。"""
    value = str(name or "").strip()
    for prefix in ("协作：", "协作:", "契约：", "契约:"):
        if value.startswith(prefix):
            value = value[len(prefix):]
            break
    for separator in ("（", "("):
        if separator in value:
            value = value.split(separator)[0]
    for separator in ("：", ":"):
        if separator in value:
            value = value.split(separator)[0]
    return value.strip()


_PIXMAP_CACHE = {}


def _scaled_pixmap(path, height):
    """按高度缩放并缓存，避免弹窗每次重建都重新解码大图。"""
    key = (path, height)
    cached = _PIXMAP_CACHE.get(key)
    if cached is not None:
        return cached
    pixmap = QPixmap(path) if path else QPixmap()
    if pixmap.isNull():
        return pixmap
    scaled = pixmap.scaledToHeight(height, Qt.SmoothTransformation)
    _PIXMAP_CACHE[key] = scaled
    return scaled


_PORTRAIT_ROOT = os.path.join(_WORKING_DIR, "ok_tasks", "assets", "portraits")


def _icon_folder(kind):
    if kind == "member":
        return _PORTRAIT_ROOT
    return os.path.join(_ICON_ROOT, kind)


def load_icons(kind):
    folder = _icon_folder(kind)
    if not os.path.isdir(folder):
        return []
    entries = []
    for filename in sorted(os.listdir(folder)):
        stem, ext = os.path.splitext(filename)
        if ext.lower() != ".png" or stem.startswith("_"):
            continue
        entries.append((stem, os.path.join(folder, filename)))
    return entries


def load_equip_categories():
    """装备图标 → 武器/护甲/饰品（来自装备图鉴的 type 字段）。"""
    import json

    path = os.path.join(_WORKING_DIR, "ok_tasks", "equipment_catalog.json")
    if not os.path.isfile(path):
        return {}
    try:
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
    except Exception:
        return {}
    mapping = {}
    for item in (data.get("equipment") or {}).values():
        name = str(item.get("name") or "").strip()
        kind = str(item.get("type") or "").strip()
        if name and kind in ("武器", "护甲", "饰品"):
            mapping.setdefault(name, kind)
    return mapping


class ItemCard(QFrame):
    def __init__(self, name, image_path, checked, on_toggle):
        super().__init__()
        self.name = name
        self._on_toggle = on_toggle
        self.checked = checked
        self.setObjectName("itemCard")
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedSize(96, 130)
        self.setStyleSheet(_SELECTED_STYLE if checked else _NORMAL_STYLE)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(4, 4, 4, 4)
        layout.setSpacing(2)

        self.image_label = QLabel()
        self.image_label.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.image_label.setAlignment(Qt.AlignCenter)
        self.image_label.setFixedHeight(86)
        pixmap = _scaled_pixmap(image_path, 84)
        if not pixmap.isNull():
            self.image_label.setPixmap(pixmap)
        layout.addWidget(self.image_label)

        self.name_label = QLabel(name)
        self.name_label.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.name_label.setAlignment(Qt.AlignCenter)
        self.name_label.setWordWrap(True)
        layout.addWidget(self.name_label)

        self.order_label = QLabel("", self)
        self.order_label.setAlignment(Qt.AlignCenter)
        self.order_label.setFixedSize(24, 18)
        self.order_label.move(4, 4)
        self.order_label.setStyleSheet(
            "QLabel { color: #28c76f; font-weight: bold; "
            "background: rgba(0,0,0,140); border-radius: 9px; }"
        )
        self.order_label.setVisible(False)

    def set_order(self, order):
        self.order_label.setText(str(order) if order else "")
        self.order_label.setVisible(bool(order))

    def set_checked(self, checked):
        self.checked = checked
        self.setStyleSheet(_SELECTED_STYLE if checked else _NORMAL_STYLE)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self._on_toggle(self)
        super().mousePressEvent(event)


class ItemPickerDialog(QDialog):
    def __init__(self, titles, entries, selected_names, parent=None, category_map=None):
        super().__init__(parent)
        self.setWindowTitle(titles)
        self.resize(860, 620)
        self.selected = list(selected_names)
        self._cards = []
        self._entries_all = list(entries)
        entry_names = {name for name, _ in self._entries_all}
        # 已选中但图库里没有的卡（旧值/错别字/无图标）：单独列出，允许取消
        self._unknown = [name for name in self.selected if name not in entry_names]
        self._entries = list(entries)
        self._category_map = category_map or {}
        self._category = "全部"

        layout = QVBoxLayout(self)

        if self._category_map:
            from PySide6.QtWidgets import QComboBox

            self.category_box = QComboBox()
            self.category_box.addItems(["全部", "武器", "护甲", "饰品"])
            self.category_box.currentTextChanged.connect(self._set_category)
            layout.addWidget(self.category_box)

        self._visible_limit = 120
        self._search_timer = QTimer(self)
        self._search_timer.setSingleShot(True)
        self._search_timer.setInterval(250)
        self._search_timer.timeout.connect(lambda: self._filter(self.search.text()))

        self.search = LineEdit()
        self.search.setPlaceholderText("搜索名字…")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self._on_search_changed)
        layout.addWidget(self.search)

        hint = QLabel("按选择顺序进行优先级排列")
        hint.setAlignment(Qt.AlignCenter)
        hint.setStyleSheet(
            "QLabel { color: #28c76f; font-weight: bold; padding: 2px; }"
        )
        layout.addWidget(hint)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        self.container = QWidget()
        self.grid = QGridLayout(self.container)
        self.grid.setContentsMargins(8, 8, 8, 8)
        self.grid.setSpacing(8)
        scroll.setWidget(self.container)
        layout.addWidget(scroll, 1)

        buttons = QHBoxLayout()
        buttons.addStretch(1)
        confirm = QPushButton("确定")
        confirm.clicked.connect(self.accept)
        cancel = QPushButton("取消")
        cancel.clicked.connect(self.reject)
        buttons.addWidget(confirm)
        buttons.addWidget(cancel)
        layout.addLayout(buttons)

        self._rebuild_cards()

    def _on_search_changed(self, text):
        self._search_timer.stop()
        self._search_timer.start()

    def _rebuild_cards(self):
        while self.grid.count():
            item = self.grid.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
        self._cards = []
        columns = 7
        visible = list(self._entries[: self._visible_limit])
        visible_names = {name for name, _ in visible}
        # 已选卡牌即使不在当前页/不在筛选结果里，也要显示并置顶，方便查看和取消
        path_map = dict(self._entries_all)
        for name in self.selected:
            if name in visible_names:
                continue
            visible.append((name, path_map.get(name, "")))
            visible_names.add(name)
        for name in self._unknown:
            if name in visible_names:
                continue
            visible.append((name, ""))
            visible_names.add(name)
        for name, path in visible:
            card = ItemCard(name, path, name in self.selected, self._toggle)
            self.grid.addWidget(card, 0, 0)
            self._cards.append(card)
        if len(self._entries) > len(visible):
            more = QPushButton(
                f"显示更多（还剩{len(self._entries) - len(visible)}张）"
            )
            more.clicked.connect(self._show_more)
            self.grid.addWidget(
                more, len(visible) // columns + 1, 0, 1, columns
            )
        self._relayout()
        self._refresh_orders()

    def _show_more(self):
        self._visible_limit += 120
        self._rebuild_cards()

    def _relayout(self):
        """已选卡牌按选择顺序置顶，未选的排在后面。"""
        columns = 7
        ordered = [c for name in self.selected for c in self._cards if c.name == name]
        ordered += [c for c in self._cards if c.name not in self.selected]
        for index, card in enumerate(ordered):
            self.grid.addWidget(card, index // columns, index % columns)

    def _refresh_orders(self):
        for card in self._cards:
            if card.name in self.selected:
                card.set_order(self.selected.index(card.name) + 1)
            else:
                card.set_order(0)

    def _toggle(self, card):
        if card.checked:
            card.set_checked(False)
            if card.name in self.selected:
                self.selected.remove(card.name)
            if card.name in self._unknown:
                self._unknown.remove(card.name)
        else:
            card.set_checked(True)
            if card.name not in self.selected:
                self.selected.append(card.name)
        self._relayout()
        self._refresh_orders()

    def _set_category(self, category):
        self._category = category or "全部"
        self._filter(self.search.text())

    def _in_category(self, name):
        if self._category == "全部" or not self._category_map:
            return True
        category = self._category_map.get(name) or self._category_map.get(
            _base_card_name(name)
        )
        return category == self._category

    def _filter(self, text):
        keyword = str(text or "").strip()
        entries = []
        for name, path in self._entries_all:
            if keyword and keyword not in name:
                continue
            if not self._in_category(name):
                continue
            entries.append((name, path))
        self._entries = entries
        self._rebuild_cards()


class ItemChip(QFrame):
    def __init__(self, name, image_path, on_remove, index=0):
        super().__init__()
        self.setStyleSheet(
            "QFrame { border: 1px solid rgba(255,255,255,45); border-radius: 6px; }"
        )
        layout = QHBoxLayout(self)
        layout.setContentsMargins(3, 3, 3, 3)
        layout.setSpacing(2)

        order = QLabel(str(index) if index else "")
        order.setStyleSheet(
            "QLabel { color: #28c76f; font-weight: bold; border: none; }"
        )
        layout.addWidget(order)

        icon = QLabel()
        icon.setFixedSize(30, 30)
        icon.setAlignment(Qt.AlignCenter)
        pixmap = _scaled_pixmap(image_path, 28)
        if not pixmap.isNull():
            icon.setPixmap(pixmap)
        icon.setStyleSheet("QLabel { border: none; }")
        layout.addWidget(icon)

        label = QLabel(name)
        label.setStyleSheet("QLabel { border: none; }")
        layout.addWidget(label)

        remove = QPushButton("×")
        remove.setFixedSize(18, 18)
        remove.setStyleSheet("QPushButton { border: none; }")
        remove.clicked.connect(lambda: on_remove(name))
        layout.addWidget(remove)


class ItemImageSelect(ConfigLabelAndWidget):
    """卡牌/装备图标多选配置控件。"""

    def __init__(self, config_desc, config, key, options=None):
        super().__init__(config_desc, config, key)
        self.kind = (options or {}).get("kind", "card")
        self.entries = load_icons(self.kind)
        self._map = dict(self.entries)
        self._container = QWidget()
        self._row = QHBoxLayout(self._container)
        self._row.setContentsMargins(0, 0, 0, 0)
        self._row.setSpacing(4)
        self.add_widget(self._container, stretch=1)
        self._rebuild()

    def _names(self):
        value = self.config.get(self.key)
        if isinstance(value, str):
            raw = [value]
        elif isinstance(value, (list, tuple)):
            raw = list(value)
        else:
            raw = []
        names = []
        for item in raw:
            name = self._clean_name(item)
            if name and name not in names:
                names.append(name)
        return names

    def _clean_name(self, item):
        """把「卡名：效果」这类旧值显示成卡名（只有库里确实有这张卡时才裁）。"""
        value = str(item or "").strip()
        if not value:
            return ""
        # 纯数字（费用/层数被误存）不是卡名，直接丢弃
        if value.isdigit():
            return ""
        # 「0节奏」这类 = 费用+卡名，去掉数字前缀后能对上图库就用卡名
        prefix_match = re.match(r"^\d+([^\d].*)$", value)
        if prefix_match:
            stripped = prefix_match.group(1).strip()
            if stripped in self._map:
                value = stripped
        if value in self._map:
            return value
        for separator in ("：", ":"):
            if separator in value:
                base = value.split(separator)[0].strip()
                if base and base in self._map:
                    return base
        base = _base_card_name(value)
        if base and base in self._map:
            return base
        return value

    def _members(self):
        """当前选中的主战员，用于过滤/排序卡牌候选。

        卡厄思模式用 刷存档主战员/2号位/3号位 三个字段；
        出击模式用 出战主战员优先级/主战员优先级 两个列表。
        """
        members = []
        for key in ("刷存档主战员", "2号位主战员", "3号位主战员"):
            try:
                name = str(self.config.get(key) or "").strip()
            except Exception:
                name = ""
            if name and name not in members:
                members.append(name)
        if members:
            return members
        for key in ("出战主战员优先级", "主战员优先级"):
            try:
                value = self.config.get(key)
            except Exception:
                value = None
            if isinstance(value, (list, tuple)):
                for item in value:
                    name = str(item or "").strip()
                    if name and name not in members:
                        members.append(name)
            elif isinstance(value, str) and value.strip():
                if value.strip() not in members:
                    members.append(value.strip())
        return members

    def _member_card_names(self, member):
        if not member:
            return set()
        import sys

        tasks_dir = os.path.join(_WORKING_DIR, "ok_tasks")
        if os.path.isdir(tasks_dir) and tasks_dir not in sys.path:
            sys.path.insert(0, tasks_dir)
        try:
            import card_browser

            cards = card_browser.load_cards()
        except Exception:
            return set()
        names = set()
        for card in cards:
            if str(card.get("char") or "").strip() != member:
                continue
            name = str(card.get("name") or "").strip()
            if name:
                names.add(_base_card_name(name))
        return names

    def _picker_entries(self):
        """卡厄思：五个列表只显示三名主战员的卡并排序；出击：只把出战主战员的卡置顶。"""
        if self.key in _SORTIE_ORDER_KEYS and self.key not in _MEMBER_ORDER_KEYS:
            ordered = []
            seen = set()
            for member in self._members():
                owned = self._member_card_names(member)
                if not owned:
                    continue
                for name, path in self.entries:
                    if name in seen:
                        continue
                    if _base_card_name(name) in owned:
                        ordered.append((name, path))
                        seen.add(name)
            for name, path in self.entries:
                if name not in seen:
                    ordered.append((name, path))
            return ordered if ordered else self.entries
        if self.key not in _MEMBER_ORDER_KEYS:
            return self.entries
        if self.key not in _MEMBER_LIST_KEYS:
            # 只排序不筛选（比如卡牌奖励优先级要保留中立卡）
            ordered = []
            seen = set()
            for member in self._members():
                owned = self._member_card_names(member)
                if not owned:
                    continue
                for name, path in self.entries:
                    if name in seen:
                        continue
                    if _base_card_name(name) in owned:
                        ordered.append((name, path))
                        seen.add(name)
            for name, path in self.entries:
                if name not in seen:
                    ordered.append((name, path))
            return ordered
        ordered = []
        seen = set()
        for member in self._members():
            owned = self._member_card_names(member)
            if not owned:
                continue
            for name, path in self.entries:
                if name in seen:
                    continue
                if _base_card_name(name) in owned:
                    ordered.append((name, path))
                    seen.add(name)
        if not ordered:
            return self.entries
        return ordered
        filtered = []
        for name, path in self.entries:
            base = _base_card_name(name)
            if base in owned:
                filtered.append((name, path))
        return filtered or self.entries

    def update_value(self):
        """配置值变化（如换主战员清空列表）时刷新缩略图。"""
        self._rebuild()

    def _rebuild(self):
        while self._row.count():
            item = self._row.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
        names = self._names()
        self._row.addStretch(1)
        for index, name in enumerate(names[:6], 1):
            self._row.addWidget(
                ItemChip(name, self._map.get(name), self._remove, index)
            )
        add = QPushButton("+")
        add.setFixedSize(32, 32)
        add.setCursor(Qt.PointingHandCursor)
        add.setStyleSheet(
            "QPushButton { border: 1px dashed rgba(140, 140, 140, 200); border-radius: 6px; "
            "font-size: 20px; font-weight: bold; background: rgba(128, 128, 128, 30); }"
        )
        add.clicked.connect(self._open_picker)
        self._row.addWidget(add)
        if len(names) > 6:
            self._row.addWidget(QLabel(f"…共{len(names)}个"))
        elif not names:
            self._row.addWidget(QLabel("未选择"))

    def _remove(self, name):
        self.config[self.key] = [item for item in self._names() if item != name]
        self._rebuild()

    def _open_picker(self):
        entries = self._picker_entries()
        if not entries:
            return
        # 打开时保留已选卡牌，方便继续添加；取消勾选才会移除
        selected = self._names()
        category_map = load_equip_categories() if self.kind == "equip" else None
        dialog = ItemPickerDialog(
            "选择卡牌" if self.kind == "card" else "选择装备",
            entries,
            selected,
            self,
            category_map=category_map,
        )
        if dialog.exec() == QDialog.Accepted:
            self.config[self.key] = list(dialog.selected)
            self._rebuild()
            self._refresh_siblings()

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
