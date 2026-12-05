"""三个主战员立绘槽：横向排列（1号位=刷存档主战员，2/3号位为其他战员）。"""

import os

from PySide6.QtCore import Qt
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import QDialog, QHBoxLayout, QLabel, QVBoxLayout, QWidget
from qfluentwidgets import LineEdit

from ok.gui.tasks.ConfigLabelAndWidget import ConfigLabelAndWidget
from ok.gui.tasks.ItemImageSelect import _base_card_name

_WORKING_DIR = os.path.dirname(
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
)
from ok.gui.tasks.LabelAndImageSelect import (
    PortraitPickerDialog,
    _PortraitSlot,
    sort_portraits,
)

_DEFAULT_KEYS = ["刷存档主战员", "2号位主战员", "3号位主战员"]
_TITLES = ["1号位（刷存档主战员）", "2号位", "3号位"]
_MEMBER_CARD_LIST_KEYS = (
    "闪光优先级",
    "移除卡牌列表",
    "闪光卡牌列表",
    "复制卡牌列表",
    "需要冥想的卡牌",
)


class MemberRowSelect(ConfigLabelAndWidget):
    """一行内并排显示三名主战员的立绘选择槽。"""

    def __init__(self, config_desc, config, key, options=None):
        super().__init__(config_desc, config, key)
        options = options or {}
        self.keys = list(options.get("keys") or _DEFAULT_KEYS)
        folder = options.get("folder") or "ok_tasks/assets/portraits"
        self.folder = folder
        self.portraits = sort_portraits(self._scan_portraits())
        self.slots = {}
        self.edits = {}

        container = QWidget()
        row = QHBoxLayout(container)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(18)
        row.addStretch(1)
        for index, member_key in enumerate(self.keys):
            group = QWidget()
            group.setFixedWidth(150)
            column = QVBoxLayout(group)
            column.setContentsMargins(0, 0, 0, 0)
            column.setSpacing(2)

            title = QLabel(_TITLES[index] if index < len(_TITLES) else member_key)
            title.setAlignment(Qt.AlignCenter)
            title.setFixedWidth(150)
            column.addWidget(title)

            slot = _PortraitSlot(96, 128)
            slot.clicked.connect(lambda _=False, k=member_key: self._open_picker(k))
            column.addWidget(slot, 0, Qt.AlignHCenter)

            edit = LineEdit()
            edit.setFixedWidth(120)
            edit.setAlignment(Qt.AlignCenter)
            edit.textChanged.connect(lambda text, k=member_key: self._name_changed(k, text))
            column.addWidget(edit, 0, Qt.AlignHCenter)

            row.addWidget(group)
            self.slots[member_key] = slot
            self.edits[member_key] = edit

        self.add_widget(container, stretch=1)
        self._refresh()

    def _scan_portraits(self):
        entries = []
        if not os.path.isdir(self.folder):
            return entries
        for filename in sorted(os.listdir(self.folder)):
            stem, ext = os.path.splitext(filename)
            if ext.lower() in (".png", ".jpg", ".jpeg", ".webp"):
                entries.append((stem, os.path.join(self.folder, filename)))
        return entries

    def _current(self, key):
        return str(self.config.get(key) or "").strip()

    def _refresh(self):
        for member_key, slot in self.slots.items():
            name = self._current(member_key)
            path = dict(self.portraits).get(name)
            if path:
                pixmap = QPixmap(path)
                if not pixmap.isNull():
                    slot.image_label.setPixmap(
                        pixmap.scaledToHeight(slot.image_height, Qt.SmoothTransformation)
                    )
                    slot.name_label.setText(name)
                    slot.setStyleSheet(
                        "QFrame { border: 1px solid rgba(255, 255, 255, 90); border-radius: 8px; }"
                    )
                    edit = self.edits.get(member_key)
                    if edit is not None and edit.text() != name:
                        edit.blockSignals(True)
                        edit.setText(name)
                        edit.blockSignals(False)
                    continue
            slot.image_label.setPixmap(QPixmap())
            slot.image_label.setText("+")
            slot.image_label.setStyleSheet(
                "QLabel { font-size: 32px; color: rgba(255, 255, 255, 170); }"
            )
            slot.name_label.setText(name or "未选择")
            slot.setStyleSheet(
                "QFrame { border: 1px dashed rgba(255, 255, 255, 90); border-radius: 8px; }"
            )
            edit = self.edits.get(member_key)
            if edit is not None and edit.text() != name:
                edit.blockSignals(True)
                edit.setText(name)
                edit.blockSignals(False)

    def update_value(self):
        self._refresh()

    def _open_picker(self, member_key):
        dialog = PortraitPickerDialog(self.portraits, self._current(member_key), self)
        if dialog.exec() == QDialog.Accepted and dialog.selected:
            self._set(member_key, dialog.selected)

    def _name_changed(self, member_key, text):
        value = str(text or "").strip()
        if self._current(member_key) == value:
            return
        self._set(member_key, value, refresh_edit=False)


    def _member_card_bases(self, member):
        """该主战员拥有的卡牌基础名集合。"""
        member = str(member or "").strip()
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

    def _set(self, member_key, value, refresh_edit=True):
        previous = self._current(member_key)
        self.config[member_key] = value
        if value and value != previous and previous:
            # 只清空被替换掉的那个战员的卡，其他战员的选择保留
            stale = self._member_card_bases(previous)
            if stale:
                for card_key in _MEMBER_CARD_LIST_KEYS:
                    try:
                        current = list(self.config.get(card_key) or [])
                        kept = [
                            name for name in current
                            if _base_card_name(name) not in stale
                        ]
                        if kept != current:
                            self.config[card_key] = kept
                    except Exception:
                        pass
        self._refresh()
        if refresh_edit:
            edit = self.edits.get(member_key)
            if edit is not None and edit.text() != value:
                edit.blockSignals(True)
                edit.setText(value)
                edit.blockSignals(False)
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
