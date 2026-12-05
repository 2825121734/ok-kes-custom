"""卡牌 / 装备图鉴对话框（PySide6）。被 card_browser 的按钮回调调用。

只读：不写配置、不联网（默认只有用户选中条目时才按需下载那一张图片）。
颜色走系统调色板，深浅主题都可读。图片下载放后台线程，不卡界面。
「下载图片」按钮用于把当前筛选结果的图片一次性补齐到本机缓存，带进度、
可随时停止；两种下载方式都走 image_cache 的统一限速，避免冲击 wiki。
"""
from __future__ import annotations

import os
import re

from PySide6.QtCore import Qt, QSize, QTimer
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QComboBox,
    QDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QSplitter,
    QTabWidget,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

import card_browser
import image_cache
import image_jobs

# 崩溃追踪：faulthandler + 关键步骤落盘（与 config_picker_ui 同一套文件）。
import faulthandler as _fh

_fault_file = open(
    os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets", "faulthandler.log"),
    "a", encoding="utf-8", buffering=1)
_fh.enable(_fault_file, all_threads=True)

_TRACE_PATH = os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "assets", "picker_trace.log")


def _trace(msg):
    try:
        from datetime import datetime

        try:
            if os.path.getsize(_TRACE_PATH) > 512 * 1024:
                os.remove(_TRACE_PATH)  # 上限 512KB，防止无限增长
        except OSError:
            pass
        with open(_TRACE_PATH, "a", encoding="utf-8") as f:
            f.write("%s [browser] %s\n" % (
                datetime.now().strftime("%m-%d %H:%M:%S.%f")[:-3], msg))
    except Exception:
        pass

_ALL_CHARS = "全部角色"
_ALL_TYPES = "全部类型"
_ALL_RARITY = "全部品质"
_ALL_AREA = "全部地区"
_NO_IMAGE = "（暂无图片）"


class _BrowserPage(QWidget):
    """一页通用骨架：搜索 + 筛选 + 列表 + 详情（含图片）。"""

    kind = "card"

    def __init__(self, rows, dialog, columns):
        super().__init__()
        self.rows = []
        self._view_rows = []
        self._all_rows = list(rows or [])
        self._dialog = dialog
        self._columns = columns
        self._image_key = ""
        self._download_active = False
        self._closed = False  # 对话框关闭后所有后台回调一律不得再碰控件
        # 图片加载：后台普通线程 + 主线程 QTimer 轮询（image_jobs.ImageLoader）。
        # 不用 Qt 线程池/跨线程 Signal —— 那会引发 Qt6Core 原生崩溃。
        self._loader = image_jobs.ImageLoader(self, self._on_image_msg)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(180)
        self._timer.timeout.connect(self._refresh)
        self._build_ui()
        self._fill_filters()
        self._refresh()

    # ---------- 界面 ----------
    def _build_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(8)

        top = QHBoxLayout()
        top.setSpacing(8)
        self.search = QLineEdit()
        self.search.setPlaceholderText(self._search_placeholder())
        self.search.textChanged.connect(lambda _: self._timer.start())
        top.addWidget(self.search, 1)
        self._add_filters(top)
        layout.addLayout(top)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.setChildrenCollapsible(False)

        self.table = QTableWidget(0, len(self._columns))
        self.table.setHorizontalHeaderLabels([c[1] for c in self._columns])
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setAlternatingRowColors(True)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for col in range(1, len(self._columns)):
            header.setSectionResizeMode(col, QHeaderView.ResizeMode.ResizeToContents)
        self.table.itemSelectionChanged.connect(self._show_detail)
        splitter.addWidget(self.table)

        detail = QWidget()
        detail_layout = QVBoxLayout(detail)
        detail_layout.setContentsMargins(10, 0, 0, 0)
        detail_layout.setSpacing(6)

        self.image_label = QLabel(_NO_IMAGE)
        self.image_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.image_label.setFixedHeight(240)
        self.image_label.setScaledContents(False)
        detail_layout.addWidget(self.image_label)

        self.detail_name = QLabel("—")
        font = self.detail_name.font()
        font.setPointSize(max(13, font.pointSize() + 4))
        font.setBold(True)
        self.detail_name.setFont(font)
        self.detail_name.setWordWrap(True)
        detail_layout.addWidget(self.detail_name)

        self.detail_meta = QLabel("")
        self.detail_meta.setWordWrap(True)
        detail_layout.addWidget(self.detail_meta)

        self.detail_effect = QPlainTextEdit()
        self.detail_effect.setReadOnly(True)
        self.detail_effect.setPlaceholderText("该项没有效果文本")
        detail_layout.addWidget(self.detail_effect, 1)

        buttons = QHBoxLayout()
        self.copy_name_btn = QPushButton("复制名称")
        self.copy_name_btn.clicked.connect(lambda: self._copy(False))
        buttons.addWidget(self.copy_name_btn)
        if self.kind == "card":
            self.copy_line_btn = QPushButton("复制「卡名：关键字」")
            self.copy_line_btn.clicked.connect(lambda: self._copy(True))
            buttons.addWidget(self.copy_line_btn)
        detail_layout.addLayout(buttons)
        splitter.addWidget(detail)
        splitter.setStretchFactor(0, 3)
        splitter.setStretchFactor(1, 2)
        layout.addWidget(splitter, 1)

        bottom = QHBoxLayout()
        self.count_label = QLabel("")
        bottom.addWidget(self.count_label, 1)
        self.download_btn = QPushButton("下载图片")
        self.download_btn.setToolTip(
            "把当前筛选结果里的图片依次下载到本机缓存；下载中再点可停止"
        )
        self.download_btn.clicked.connect(self._toggle_download)
        bottom.addWidget(self.download_btn)
        self.download_progress = QProgressBar()
        self.download_progress.setRange(0, 100)
        self.download_progress.setFixedWidth(150)
        self.download_progress.setVisible(False)
        bottom.addWidget(self.download_progress)
        self.hint_label = QLabel("空格分隔多个关键词表示全部命中")
        bottom.addWidget(self.hint_label)
        layout.addLayout(bottom)

    # ---------- 由子类覆盖 ----------
    def _search_placeholder(self):
        return "搜索名称 / 效果（空格分隔多个关键词）"

    def _add_filters(self, layout):
        pass

    def _get_filters(self):
        return {}

    def _apply_filters(self, rows, filters):
        return rows

    def _columns_values(self, item):
        return tuple(str(item.get(key, "")) for key, _ in self._columns)

    def _meta_text(self, item):
        return ""

    def _image_url(self, item):
        return item.get("image", "")

    # ---------- 公共逻辑 ----------
    def _fill_filters(self):
        pass

    def _refresh(self):
        previous = self._current_item()
        filters = self._get_filters()
        self._view_rows = self._apply_filters(self._all_rows, filters)
        self.table.setUpdatesEnabled(False)
        self.table.setRowCount(len(self._view_rows))
        for row, item in enumerate(self._view_rows):
            for col, text in enumerate(self._columns_values(item)):
                self.table.setItem(row, col, QTableWidgetItem(text))
        self.table.setUpdatesEnabled(True)
        self.count_label.setText(
            "共 %d 项，当前显示 %d 项" % (len(self._all_rows), len(self._view_rows))
        )
        if not self._view_rows:
            self.table.clearSelection()
            self._show_detail()
            return
        target = 0
        if previous:
            for index, item in enumerate(self._view_rows):
                if item is previous:
                    target = index
                    break
        self.table.selectRow(target)
        self._show_detail()

    def _current_item(self):
        row = self.table.currentRow()
        if 0 <= row < len(self._view_rows):
            return self._view_rows[row]
        return None

    def _show_detail(self):
        item = self._current_item()
        if not item:
            self.detail_name.setText("—")
            self.detail_meta.setText("没有匹配的条目")
            self.detail_effect.setPlainText("")
            self._clear_image()
            return
        self.detail_name.setText(item["name"])
        self.detail_meta.setText(self._meta_text(item))
        self.detail_effect.setPlainText(item.get("effect", ""))
        self._load_image(item)

    def _clear_image(self):
        self._image_key = ""
        self.image_label.setText(_NO_IMAGE)

    def _load_image(self, item):
        if self._closed:
            return
        url = self._image_url(item)
        key = "%s|%s" % (item.get("id", ""), item["name"])
        self._image_key = key
        if not url:
            self.image_label.setText(_NO_IMAGE)
            return
        # 先尝试纯磁盘缓存，命中则完全不发请求、也不开线程。
        cached = image_cache.image_path(self.kind, url, download=False)
        if cached:
            _trace("image cache-hit key=%s kind=%s" % (key, self.kind))
            self._apply_pixmap(cached)
            return
        self.image_label.setText("加载中…")
        self._loader.fetch(self.kind, url, key)
        _trace("image fetch key=%s kind=%s" % (key, self.kind))

    def _on_image_msg(self, msg):
        """ImageLoader 在主线程回调；只有这里可以碰 Qt 控件。"""
        if not msg or self._closed:
            return
        if msg[0] == "image":
            self._on_image_loaded(msg[1], msg[2])
        elif msg[0] == "progress":
            self._on_download_progress(msg[1], msg[2])
        elif msg[0] == "done":
            self._on_download_finished(msg[1], msg[2], msg[3], msg[4])

    def _on_image_loaded(self, key, path):
        _trace("image loaded key=%s has=%s closed=%s" % (key, bool(path), self._closed))
        if self._closed or key != self._image_key:
            return
        try:
            if path:
                self._apply_pixmap(path)
            else:
                self.image_label.setText(_NO_IMAGE)
        except RuntimeError:
            return  # 控件 C++ 对象已销毁

    def _apply_pixmap(self, path):
        if self._closed:
            return
        try:
            pixmap = QPixmap(path)
            if pixmap.isNull():
                self.image_label.setText(_NO_IMAGE)
                return
            size = self.image_label.size()
            scaled = pixmap.scaled(
                max(1, size.width() - 8),
                max(1, size.height() - 8),
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
            self.image_label.setPixmap(scaled)
        except RuntimeError:
            return

    def _copy(self, with_effect):
        item = self._current_item()
        if not item:
            return
        if with_effect:
            text = card_browser._flavor_line(item)
        else:
            text = item["name"]
        try:
            QApplication.clipboard().setText(text)
            self.hint_label.setText("已复制：%s" % text)
        except Exception:
            self.hint_label.setText("复制失败，请手动选择文本")

    # ---------- 批量下载 ----------
    def _toggle_download(self):
        """开始 / 停止批量下载当前筛选列表里的图片。"""
        if self._download_active:
            self._loader.request_stop()
            self.download_btn.setEnabled(False)
            self.hint_label.setText("正在停止下载…")
            return

        urls = []
        seen = set()
        for row in self._view_rows:
            url = str(self._image_url(row) or "").strip()
            if url and url not in seen:
                seen.add(url)
                urls.append(url)
        if not urls:
            self.hint_label.setText("当前列表没有可下载的图片")
            return
        pending = [
            url for url in urls
            if not image_cache.image_path(self.kind, url, download=False)
        ]
        if not pending:
            self.hint_label.setText("当前列表的图片都已缓存")
            return
        if len(pending) > 50:
            from PySide6.QtWidgets import QMessageBox

            answer = QMessageBox.question(
                self,
                "下载图片",
                "当前列表有 %d 张图片尚未缓存，将逐张缓慢下载（可能需要几分钟）。\n"
                "下载期间可以点「停止下载」中止，已下载的图片会保留。\n\n现在开始吗？"
                % len(pending),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes:
                return

        self._download_active = True
        self.download_progress.setRange(0, max(1, len(urls)))
        self.download_progress.setValue(0)
        self.download_progress.setVisible(True)
        self.download_btn.setText("停止下载")
        self.hint_label.setText("准备下载 %d 张图片…" % len(pending))
        self._loader.download_many(self.kind, urls)

    def _on_download_progress(self, done, total):
        if self._closed:
            return
        try:
            self.download_progress.setRange(0, max(1, total))
            self.download_progress.setValue(min(done, total))
            self.hint_label.setText("下载图片：%d / %d" % (done, total))
        except RuntimeError:
            return

    def _on_download_finished(self, added, failed, cached, stopped):
        if self._closed:
            return
        self._download_active = False
        try:
            self.download_btn.setEnabled(True)
            self.download_btn.setText("下载图片")
            self.download_progress.setVisible(False)
            text = "图片下载完成：新增 %d 张" % added
            if cached:
                text += "，已有缓存 %d 张" % cached
            if failed:
                text += "，失败 %d 张" % failed
            if stopped:
                text += "（已停止）"
            self.hint_label.setText(text)
        except RuntimeError:
            return
        item = self._current_item()
        if item:
            self._load_image(item)

    def stop_all(self):
        """关闭图鉴时让后台下载尽快停下，并禁止回调再访问控件。"""
        self._closed = True
        self._download_active = False
        try:
            if self._loader is not None:
                self._loader.close()
        except Exception:
            pass


class _CardPage(_BrowserPage):
    kind = "card"

    def __init__(self, cards, dialog):
        super().__init__(cards, dialog, [
            ("name", "卡名"), ("cost", "费用"), ("type", "类型"), ("char", "角色")
        ])

    def _search_placeholder(self):
        return "搜索卡名 / 效果 / 槽位ID（空格分隔多个关键词）"

    def _add_filters(self, layout):
        self.char_box = QComboBox()
        self.char_box.currentIndexChanged.connect(lambda _: self._refresh())
        layout.addWidget(self.char_box)
        self.type_box = QComboBox()
        self.type_box.currentIndexChanged.connect(lambda _: self._refresh())
        layout.addWidget(self.type_box)

    def _fill_filters(self):
        chars = sorted({c["char"] for c in self._all_rows})
        types = sorted({c["type"] for c in self._all_rows})
        self.char_box.blockSignals(True)
        self.type_box.blockSignals(True)
        self.char_box.addItem(_ALL_CHARS)
        self.char_box.addItems(chars)
        self.type_box.addItem(_ALL_TYPES)
        self.type_box.addItems(types)
        self.char_box.blockSignals(False)
        self.type_box.blockSignals(False)

    def _get_filters(self):
        char = self.char_box.currentText()
        kind = self.type_box.currentText()
        return {
            "char": "" if char in ("", _ALL_CHARS) else char,
            "type": "" if kind in ("", _ALL_TYPES) else kind,
        }

    def _apply_filters(self, rows, filters):
        return card_browser.filter_cards(
            rows,
            query=self.search.text(),
            char=filters["char"],
            type_name=filters["type"],
        )

    def _meta_text(self, item):
        bits = [item["type"]]
        if item["cost"]:
            bits.append("费用 %s" % item["cost"])
        bits.append(item["char"])
        bits.append(item["id"])
        return "　·　".join(bits)


class _EquipPage(_BrowserPage):
    kind = "equip"

    def __init__(self, equipment, dialog):
        super().__init__(equipment, dialog, [
            ("name", "装备名"), ("rarity", "品质"), ("type", "类型"), ("area", "地区")
        ])

    def _search_placeholder(self):
        return "搜索装备名 / 效果（空格分隔多个关键词）"

    def _add_filters(self, layout):
        self.rarity_box = QComboBox()
        self.rarity_box.currentIndexChanged.connect(lambda _: self._refresh())
        layout.addWidget(self.rarity_box)
        self.type_box = QComboBox()
        self.type_box.currentIndexChanged.connect(lambda _: self._refresh())
        layout.addWidget(self.type_box)
        self.area_box = QComboBox()
        self.area_box.currentIndexChanged.connect(lambda _: self._refresh())
        layout.addWidget(self.area_box)

    def _fill_filters(self):
        rarities = [x for x in ("独特", "传说", "稀有", "普通")
                    if x in {e["rarity"] for e in self._all_rows}]
        types = sorted({e["type"] for e in self._all_rows})
        areas = sorted({
            part.strip()
            for e in self._all_rows
            for part in re.split(r"[,，]", e["area"])
            if part.strip()
        })
        for box, first, values in (
            (self.rarity_box, _ALL_RARITY, rarities),
            (self.type_box, _ALL_TYPES, types),
            (self.area_box, _ALL_AREA, areas),
        ):
            box.blockSignals(True)
            box.addItem(first)
            box.addItems(values)
            box.blockSignals(False)

    def _get_filters(self):
        def pick(box, all_label):
            value = box.currentText()
            return "" if value in ("", all_label) else value
        return {
            "rarity": pick(self.rarity_box, _ALL_RARITY),
            "type": pick(self.type_box, _ALL_TYPES),
            "area": pick(self.area_box, _ALL_AREA),
        }

    def _apply_filters(self, rows, filters):
        return card_browser.filter_equipment(
            rows,
            query=self.search.text(),
            rarity=filters["rarity"],
            type_name=filters["type"],
            area=filters["area"],
        )

    def _meta_text(self, item):
        bits = []
        if item.get("category"):
            bits.append("词条 %s" % item["category"])
        bits.extend(x for x in (item["rarity"], item["type"], item["area"],
                                item["source"], item["season"]) if x)
        bits.append(item["id"])
        return "　·　".join(bits)


class _ReinforcePage(_BrowserPage):
    """赛季强化词条页（竞技场 / 光之刻印 / 暗之刻印）；刻印无独立卡图。"""

    kind = "reinforce"

    def __init__(self, reinforces, dialog):
        super().__init__(reinforces, dialog, [
            ("name", "编号"), ("type", "类别"), ("effect", "效果")
        ])

    def _search_placeholder(self):
        return "搜索编号 / 类别 / 效果（空格分隔多个关键词）"

    def _add_filters(self, layout):
        self.type_box = QComboBox()
        self.type_box.currentIndexChanged.connect(lambda _: self._refresh())
        layout.addWidget(self.type_box)

    def _fill_filters(self):
        types = [x for x in ("暗之刻印", "光之刻印", "竞技场")
                 if x in {r["type"] for r in self._all_rows}]
        self.type_box.blockSignals(True)
        self.type_box.addItem("全部类别")
        self.type_box.addItems(types)
        self.type_box.blockSignals(False)

    def _get_filters(self):
        value = self.type_box.currentText()
        return {"type": "" if value in ("", "全部类别") else value}

    def _apply_filters(self, rows, filters):
        return card_browser.filter_reinforces(
            rows, query=self.search.text(), type_name=filters["type"]
        )

    def _meta_text(self, item):
        bits = [item["type"], item["id"]]
        return "　·　".join(x for x in bits if x)

    def _image_url(self, item):
        # 强化词条没有对应的卡图资源，始终显示占位。
        return ""


class _OperatorPage(QWidget):
    """干员页：卡片网格（立绘 + 名字），点选看大图。图源 gamekee 角色图鉴。"""

    kind = "operator"

    def __init__(self, operators, dialog):
        super().__init__()
        self._all_rows = list(operators or [])
        self._view_rows = []
        self._dialog = dialog
        self._image_key = ""
        self._download_active = False
        self._timer = None
        self._closed = False
        self._loader = None
        self._build_ui()
        self._refresh()

    def _build_ui(self):
        from PySide6.QtCore import QTimer
        from PySide6.QtWidgets import QListWidget, QListWidgetItem

        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(8)

        top = QHBoxLayout()
        self.search = QLineEdit()
        self.search.setPlaceholderText("搜索干员名 / ID（空格分隔多个关键词）")
        top.addWidget(self.search, 1)
        self.download_btn = QPushButton("下载图片")
        self.download_btn.setToolTip("把当前显示的干员立绘依次下载到本机缓存；再点可停止")
        self.download_btn.clicked.connect(self._toggle_download)
        top.addWidget(self.download_btn)
        self.download_progress = QProgressBar()
        self.download_progress.setRange(0, 100)
        self.download_progress.setFixedWidth(140)
        self.download_progress.setVisible(False)
        top.addWidget(self.download_progress)
        layout.addLayout(top)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.setChildrenCollapsible(False)

        self.list = QListWidget()
        self.list.setViewMode(QListWidget.ViewMode.IconMode)
        self.list.setResizeMode(QListWidget.ResizeMode.Adjust)
        self.list.setMovement(QListWidget.Movement.Static)
        self.list.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.list.setIconSize(QSize(120, 160))
        self.list.setSpacing(10)
        self.list.itemSelectionChanged.connect(self._show_detail)
        splitter.addWidget(self.list)

        detail = QWidget()
        dl = QVBoxLayout(detail)
        dl.setContentsMargins(10, 0, 0, 0)
        dl.setSpacing(6)
        self.image_label = QLabel(_NO_IMAGE)
        self.image_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.image_label.setMinimumSize(240, 320)
        dl.addWidget(self.image_label, 1)
        self.detail_name = QLabel("—")
        font = self.detail_name.font()
        font.setPointSize(max(13, font.pointSize() + 4))
        font.setBold(True)
        self.detail_name.setFont(font)
        self.detail_name.setWordWrap(True)
        dl.addWidget(self.detail_name)
        self.detail_meta = QLabel("")
        self.detail_meta.setWordWrap(True)
        dl.addWidget(self.detail_meta)
        cbtn = QPushButton("复制干员名")
        cbtn.clicked.connect(self._copy_name)
        dl.addWidget(cbtn)
        splitter.addWidget(detail)
        splitter.setStretchFactor(0, 3)
        splitter.setStretchFactor(1, 2)
        layout.addWidget(splitter, 1)

        self.count_label = QLabel("")
        layout.addWidget(self.count_label)

        self._loader = image_jobs.ImageLoader(self, self._on_image_msg)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(180)
        self._timer.timeout.connect(self._refresh)
        self.search.textChanged.connect(lambda _: self._timer.start())

    def _refresh(self):
        from PySide6.QtGui import QIcon, QPixmap
        from PySide6.QtWidgets import QListWidgetItem

        terms = [t for t in re.split(r"\s+", self.search.text().strip()) if t]
        self._view_rows = [
            r for r in self._all_rows
            if not terms or all(t in (r["name"] + " " + r["id"]) for t in terms)
        ]
        self.list.clear()
        for r in self._view_rows:
            item = QListWidgetItem(r["name"])
            cached = image_cache.image_path("operator", r["image"], download=False)
            if cached:
                pm = QPixmap(cached)
                if not pm.isNull():
                    item.setIcon(QIcon(pm.scaled(
                        120, 160, Qt.AspectRatioMode.KeepAspectRatio,
                        Qt.TransformationMode.SmoothTransformation)))
            item.setData(Qt.ItemDataRole.UserRole, r)
            self.list.addItem(item)
        self.count_label.setText("共 %d 名，当前显示 %d 名" % (
            len(self._all_rows), len(self._view_rows)))

    def _show_detail(self):
        items = self.list.selectedItems()
        if not items:
            self.detail_name.setText("—")
            self.detail_meta.setText("")
            self.image_label.setText(_NO_IMAGE)
            return
        row = items[0].data(Qt.ItemDataRole.UserRole)
        self.detail_name.setText(row["name"])
        self.detail_meta.setText("gamekee 战斗员" + (
            " · content_id %s" % row["content_id"] if row.get("content_id") else ""))
        self._load_image(row)

    def _load_image(self, row):
        if self._closed:
            return
        url = row.get("image", "")
        key = row["name"]
        self._image_key = key
        if not url:
            self.image_label.setText(_NO_IMAGE)
            return
        cached = image_cache.image_path("operator", url, download=False)
        if cached:
            self._apply_pixmap(cached)
            return
        self.image_label.setText("加载中…")
        # 后台普通线程取图，结果经队列回主线程（不跨线程碰 Qt 对象）。
        self._loader.fetch("operator", url, key)

    def _on_image_msg(self, msg):
        if not msg or self._closed:
            return
        if msg[0] == "image":
            self._on_img(msg[1], msg[2])
        elif msg[0] == "progress":
            self._on_dl_progress(msg[1], msg[2])
        elif msg[0] == "done":
            self._on_dl_finished(msg[1], msg[2], msg[3], msg[4])

    def _on_img(self, key, path):
        if self._closed or key != self._image_key:
            return
        try:
            if path:
                self._apply_pixmap(path)
            else:
                self.image_label.setText(_NO_IMAGE)
        except RuntimeError:
            return

    def _apply_pixmap(self, path):
        if self._closed:
            return
        try:
            pm = QPixmap(path)
            if pm.isNull():
                self.image_label.setText(_NO_IMAGE)
                return
            size = self.image_label.size()
            self.image_label.setPixmap(pm.scaled(
                max(1, size.width() - 8), max(1, size.height() - 8),
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation))
        except RuntimeError:
            return

    def _copy_name(self):
        items = self.list.selectedItems()
        if not items:
            return
        name = items[0].data(Qt.ItemDataRole.UserRole)["name"]
        QApplication.clipboard().setText(name)
        self.count_label.setText("已复制：%s" % name)

    def _toggle_download(self):
        if self._closed:
            return
        if self._download_active:
            self._loader.request_stop()
            return
        urls = [r["image"] for r in self._view_rows if r.get("image")]
        if not urls:
            return
        self._download_active = True
        self.download_progress.setVisible(True)
        self._loader.download_many("operator", urls)

    def _on_dl_progress(self, done, total):
        if self._closed:
            return
        try:
            self.download_progress.setVisible(True)
            self.download_progress.setMaximum(max(1, total))
            self.download_progress.setValue(min(done, max(1, total)))
        except RuntimeError:
            return

    def _on_dl_finished(self, added, failed, cached, stopped):
        if self._closed:
            return
        self._download_active = False
        try:
            self.download_progress.setVisible(False)
            self.count_label.setText(
                "下载完成：新增 %d，失败 %d，已有 %d%s"
                % (added, failed, cached, "（已停止）" if stopped else "")
            )
            self._refresh()
        except RuntimeError:
            return

    def stop_all(self):
        self._closed = True
        self._download_active = False
        try:
            if self._loader is not None:
                self._loader.close()
        except Exception:
            pass


class CardBrowserDialog(QDialog):
    """卡牌 / 装备 / 干员 / 赛季强化图鉴主窗口：顶部页签。"""

    def __init__(self, parent=None, cards=None, equipment=None, reinforces=None,
                 operators=None):
        super().__init__(parent)
        self.setWindowTitle("卡牌图鉴")
        self.resize(1120, 760)
        self._cards = cards if cards is not None else card_browser.load_cards()
        self._equipment = (equipment if equipment is not None
                           else card_browser.load_equipment())
        self._reinforces = (reinforces if reinforces is not None
                            else card_browser.load_reinforces())
        self._operators = (operators if operators is not None
                           else card_browser.load_operators())
        self.card_page = _CardPage(self._cards, self)
        self.equip_page = _EquipPage(self._equipment, self)
        self.reinforce_page = _ReinforcePage(self._reinforces, self)
        self.operator_page = _OperatorPage(self._operators, self)
        for page in (self.card_page, self.equip_page, self.reinforce_page,
                     self.operator_page):
            self.finished.connect(page.stop_all)

        tabs = QTabWidget()
        tabs.addTab(self.card_page, "卡牌（%d）" % len(self._cards))
        tabs.addTab(self.equip_page, "装备（%d）" % len(self._equipment))
        tabs.addTab(self.operator_page, "干员（%d）" % len(self._operators))
        tabs.addTab(self.reinforce_page, "赛季强化（%d）" % len(self._reinforces))
        self.tabs = tabs
        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.addWidget(tabs)
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        close_btn = QPushButton("关闭")
        close_btn.clicked.connect(self.accept)
        buttons.addWidget(close_btn)
        layout.addLayout(buttons)

    # 兼容旧仿真使用的属性：默认指向卡牌页。
    @property
    def table(self):
        return self.card_page.table

    @property
    def search(self):
        return self.card_page.search

    @property
    def char_box(self):
        return self.card_page.char_box

    @property
    def type_box(self):
        return self.card_page.type_box

    @property
    def detail_name(self):
        return self.card_page.detail_name

    @property
    def detail_meta(self):
        return self.card_page.detail_meta

    @property
    def detail_effect(self):
        return self.card_page.detail_effect

    @property
    def count_label(self):
        return self.card_page.count_label

    @property
    def hint_label(self):
        return self.card_page.hint_label

    @property
    def download_btn(self):
        return self.card_page.download_btn

    @property
    def download_progress(self):
        return self.card_page.download_progress

    def _refresh(self):
        self.card_page._refresh()
