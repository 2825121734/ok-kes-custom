"""配置项「从库选」对话框（PySide6）。被 ConfigCard 的「从库选」按钮调用。

只读库数据；选中后按字段格式生成值，通过「替换 / 追加」写回配置。
界面库缺失或数据损坏时只让本按钮失效，绝不影响配置界面与挂机主流程。
仿真只测 library_picker 的纯逻辑，不 import 本模块，故 Qt 均延迟导入。
"""
from __future__ import annotations

import os

import image_cache
import image_jobs
import library_picker

_NO_IMAGE = "（暂无图片）"

# 这些字段的「从库选」只把当前刷存档主战员的卡作为候选：
# 默认按该角色筛选、初始一个都不勾选、确认前不写配置。
_MEMBER_PICKER_KEYS = (
    "闪光优先级",
    "移除卡牌列表",
    "闪光卡牌列表",
    "复制卡牌列表",
    "需要冥想的卡牌",
)

# 这些字段的「从库选」按“替换”处理：弹窗预勾选当前配置，取消勾选并确定即从配置移除。
_REPLACE_PICKER_KEYS = _MEMBER_PICKER_KEYS + (
    "装备1号位优先级",
    "装备2号位优先级",
    "装备3号位优先级",
)

# 崩溃追踪：把从库选链路的关键步骤按行落盘（崩溃后最后几行就是现场）。
_TRACE_PATH = os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "assets", "picker_trace.log"
)

# faulthandler：原生崩溃（如 Qt6Core 0xc0000005）时把所有线程的 Python
# 调用栈写进文件，否则 pythonw 无控制台、日志层看不到任何原生崩溃信息。
_FAULT_LOG = os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "assets", "faulthandler.log"
)


def _trace(msg):
    try:
        from datetime import datetime

        try:
            if os.path.getsize(_TRACE_PATH) > 512 * 1024:
                os.remove(_TRACE_PATH)  # 上限 512KB，防止无限增长
        except OSError:
            pass
        with open(_TRACE_PATH, "a", encoding="utf-8") as f:
            f.write("%s %s\n" % (
                datetime.now().strftime("%m-%d %H:%M:%S.%f")[:-3], msg))
    except Exception:
        pass


try:
    import faulthandler

    _fault_file = open(_FAULT_LOG, "a", encoding="utf-8", buffering=1)
    faulthandler.enable(_fault_file, all_threads=True)
except Exception:
    _fault_file = None

# 图片加载统一走 image_jobs.ImageLoader（后台普通线程 + 主线程 QTimer 轮询）。
# 这里不再定义 QObject 子类 / 信号：Qt 线程池 + 跨线程 Signal 在本应用里
# 曾引发 Qt6Core.dll 0xc0000005 原生崩溃（2026-11-20 实证）。



class ConfigPickerDialog:
    """可调用对象：exec() 返回 (accepted, merged_value)。"""

    def __init__(self, key, current, spec, parent=None, default_char=None, ignore_current=False,
                 force_replace=False):
        self.key = key
        self.current = current
        self.kind, self.multi, self.value_format = spec
        self.parent = parent
        self.default_char = default_char
        self.ignore_current = ignore_current
        self.force_replace = force_replace
        self._closed = False
        self.dialog = None
        self.table = None
        self.search = None
        self.mode_box = None
        self.char_box = None  # 补丁119：卡牌库「从库选」的角色筛选下拉框
        self.count_label = None
        self.detail = None
        self.image_label = None
        self._image_key = ""
        self._rows = []
        self._view_rows = []
        self._timer = None
        self._loader = None
        # 补丁62：多选勾选用复选框状态作为唯一数据源，行高亮只用于看详情。
        # _refresh 重建表格时用 _refreshing 屏蔽 itemChanged，避免误计数。
        self._refreshing = False
        self._count_text = ""

    def exec(self):
        from PySide6.QtCore import Qt, QTimer
        from PySide6.QtGui import QPixmap
        from PySide6.QtWidgets import (
            QComboBox, QDialog, QHBoxLayout, QHeaderView, QLabel,
            QLineEdit, QPlainTextEdit, QPushButton, QTableWidget, QVBoxLayout,
        )

        title, placeholder = library_picker.title_for(self.kind)
        options = library_picker.load_options(self.kind)
        columns = library_picker.columns_for(self.kind)
        value_field = ("effect" if self.value_format in ("effect", "effect_line")
                       else "name")
        known_names = {str(o.get(value_field) or "").strip() for o in options}
        if self.value_format == "effect_line":
            # 补丁52：指定记忆效果按「清洗后的首条效果行」预勾选，
            # 与写入配置的值一致（带数值的原文匹配不上清洗值）
            known_names = {
                n for n in (library_picker.first_effect_line(o) for o in options)
                if n
            }
        if self.ignore_current:
            selected_names = set()
        else:
            selected_names = library_picker.default_selected_names(
                self.key, self.current, known_names
            )

        dialog = QDialog(self.parent)
        dialog.setWindowTitle("%s — %s" % (title, self.key))
        dialog.resize(1120, 720)
        self.dialog = dialog
        self._user_role = Qt.ItemDataRole.UserRole
        self._loader = image_jobs.ImageLoader(dialog, self._on_image_msg)

        layout = QVBoxLayout(dialog)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(8)

        top = QHBoxLayout()
        self.search = QLineEdit()
        self.search.setPlaceholderText(placeholder)
        top.addWidget(self.search, 1)
        # 补丁119：卡牌库（闪光移除 / 移除卡牌列表等）加「角色」筛选下拉框，
        # 方便按角色定位新卡（如「角色30138」的 5 张新卡）。记忆/装备/刻印
        # 等库没有角色列，不显示该下拉框。
        chars = library_picker.char_options(self.kind, options)
        if chars:
            self.char_box = QComboBox()
            self.char_box.addItem(library_picker.ALL_CHARS)
            self.char_box.addItems(chars)
            if self.default_char:
                index = self.char_box.findText(self.default_char)
                if index > 0:
                    self.char_box.setCurrentIndex(index)
            self.char_box.currentIndexChanged.connect(lambda _: self._refresh())
            top.addWidget(self.char_box)
        if self.multi:
            self.mode_box = QComboBox()
            # 补丁62：默认「追加」——之前默认「替换」，用户连续勾几次后
            # 新的一次把前面已填入的整列表覆盖，表现为「只能填一张」。
            self.mode_box.addItems(["追加到当前列表", "替换当前列表"])
            if self.force_replace:
                self.mode_box.setCurrentText("替换当前列表")
                self.mode_box.setEnabled(False)
            top.addWidget(self.mode_box)
        layout.addLayout(top)

        from PySide6.QtWidgets import QAbstractItemView
        self.table = QTableWidget(0, len(columns))
        self.table.setHorizontalHeaderLabels([c[1] for c in columns])
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        # 补丁62：多选字段用首列复选框勾选，行高亮只负责显示详情；
        # 单选字段沿用原来的整行选择。
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setAlternatingRowColors(True)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        effect_col = next(
            (i for i, (field, _) in enumerate(columns) if field == "effect"), -1
        )
        for col in range(1, len(columns)):
            if col == effect_col:
                header.setSectionResizeMode(col, QHeaderView.ResizeMode.Interactive)
                self.table.setColumnWidth(col, 320)
            else:
                header.setSectionResizeMode(col, QHeaderView.ResizeMode.ResizeToContents)
        layout.addWidget(self.table, 1)

        detail_row = QHBoxLayout()
        detail_row.setSpacing(10)
        self.image_label = QLabel(_NO_IMAGE)
        self.image_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.image_label.setFixedSize(200, 240)
        detail_row.addWidget(self.image_label)

        self.detail = QPlainTextEdit()
        self.detail.setReadOnly(True)
        self.detail.setPlaceholderText("选中一行查看完整效果")
        detail_row.addWidget(self.detail, 1)
        layout.addLayout(detail_row)

        self.count_label = QLabel("")
        layout.addWidget(self.count_label)

        if self.multi:
            pick_row = QHBoxLayout()
            pick_row.addStretch(1)
            all_btn = QPushButton("勾选当前显示项")
            none_btn = QPushButton("清空勾选")
            all_btn.clicked.connect(lambda: self._set_all_checked(True))
            none_btn.clicked.connect(lambda: self._set_all_checked(False))
            pick_row.addWidget(all_btn)
            pick_row.addWidget(none_btn)
            layout.addLayout(pick_row)

        buttons = QHBoxLayout()
        buttons.addStretch(1)
        ok_btn = QPushButton("填入配置")
        cancel_btn = QPushButton("取消")
        buttons.addWidget(ok_btn)
        buttons.addWidget(cancel_btn)
        layout.addLayout(buttons)

        self._rows = options
        _trace("exec open key=%s kind=%s rows=%d" % (self.key, self.kind, len(options)))
        self._timer = QTimer(dialog)
        self._timer.setSingleShot(True)
        self._timer.setInterval(180)
        self._timer.timeout.connect(self._refresh)
        self.search.textChanged.connect(lambda _: self._timer.start())
        # 只绑 currentCellChanged：itemSelectionChanged 会与之重复触发，
        # 导致同一选中项被处理两次、同一图片任务被起两次。
        self.table.currentCellChanged.connect(lambda *_: self._show_detail())
        self.table.itemChanged.connect(self._update_count)
        ok_btn.clicked.connect(dialog.accept)
        cancel_btn.clicked.connect(dialog.reject)

        self._refresh()
        if selected_names:
            self._select_by_names(selected_names)
            # 补丁119：预勾选完成后再刷一次，让配置里已选中的条目置顶。
            self._refresh()
        self._show_detail()

        try:
            accepted = dialog.exec()
            _trace("exec return key=%s accepted=%r" % (self.key, accepted))
        finally:
            # 对话框已关闭：停掉轮询定时器，后续队列里的图片结果一律丢弃。
            self._closed = True
            try:
                if self._loader is not None:
                    self._loader.close()
            except Exception:
                pass
        if accepted != QDialog.Accepted:
            return False, self.current, []
        picked = self._selected_items()
        mode_text = self.mode_box.currentText() if self.mode_box else "替换当前列表"
        merge_mode = "append" if "追加" in mode_text else "replace"
        merged = library_picker.merge_values(
            self.current, picked, self.value_format, merge_mode, self.multi
        )
        return True, merged, picked

    def _checked_item_ids(self):
        """当前勾选条目的 id() 集合（多选看复选框，单选看整行选择）。"""
        from PySide6.QtCore import Qt
        if self.table is None:
            return set()
        if not self.multi:
            return {
                id(self._view_rows[idx.row()])
                for idx in self.table.selectionModel().selectedRows()
                if idx.row() < len(self._view_rows)
            }
        result = set()
        for row in range(self.table.rowCount()):
            cell = self.table.item(row, 0)
            if cell is None or row >= len(self._view_rows):
                continue
            if cell.checkState() == Qt.CheckState.Checked:
                result.add(id(self._view_rows[row]))
        return result

    def _refresh(self):
        from PySide6.QtCore import Qt
        from PySide6.QtWidgets import QTableWidgetItem

        prev_checked = self._checked_item_ids()
        char = ""
        if self.char_box is not None:
            value = self.char_box.currentText()
            char = "" if value in ("", library_picker.ALL_CHARS) else value
        self._view_rows = library_picker.filter_options(
            self.kind, self._rows, self.search.text(), char=char
        )
        # 补丁119：已勾选的条目置顶（闪光移除 / 移除卡牌列表等对话框）。
        # 过滤后按 prev_checked 把已勾选排到前面，未勾选保持原顺序；
        # 只在有多选复选框时生效，单选/记忆卡等沿用原顺序。
        if self.multi and prev_checked:
            checked_rows = [r for r in self._view_rows if id(r) in prev_checked]
            other_rows = [r for r in self._view_rows if id(r) not in prev_checked]
            self._view_rows = checked_rows + other_rows
        columns = library_picker.columns_for(self.kind)
        self._refreshing = True
        self.table.setUpdatesEnabled(False)
        try:
            self.table.setRowCount(len(self._view_rows))
            for row, item in enumerate(self._view_rows):
                for col, (field, _label) in enumerate(columns):
                    if field == "effect":
                        full = str(item.get("effect") or "")
                        cell = QTableWidgetItem(library_picker.brief_effect(full))
                        cell.setToolTip(full)
                    else:
                        cell = QTableWidgetItem(str(item.get(field, "")))
                    if col == 0:
                        cell.setData(self._user_role, item)
                        if self.multi:
                            # 补丁62：首列复选框即可见勾选标记，也不再受
                            # 行选择模式限制——Ctrl/Shift 不再是多选前提。
                            cell.setFlags(cell.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                            checked = id(item) in prev_checked
                            cell.setCheckState(
                                Qt.CheckState.Checked if checked
                                else Qt.CheckState.Unchecked
                            )
                        else:
                            # QTableWidgetItem 默认就带 checkable 位，单选字段
                            # 必须显式清掉，否则会出现勾了也不生效的复选框。
                            cell.setFlags(
                                cell.flags() & ~Qt.ItemFlag.ItemIsUserCheckable)
                    self.table.setItem(row, col, cell)
        finally:
            self.table.setUpdatesEnabled(True)
            self._refreshing = False
        self._update_count()

    def _update_count(self, *_args):
        if self._refreshing or self.table is None or self.count_label is None:
            return
        checked = len(self._checked_item_ids())
        extra = "，已勾选 %d 项" % checked if self.multi else ""
        self._count_text = "共 %d 项，当前显示 %d 项%s" % (
            len(self._rows), self.table.rowCount(), extra)
        self.count_label.setText(self._count_text)

    def _set_all_checked(self, checked):
        from PySide6.QtCore import Qt
        if self.table is None:
            return
        self._refreshing = True
        try:
            for row in range(self.table.rowCount()):
                cell = self.table.item(row, 0)
                if cell is not None:
                    cell.setCheckState(
                        Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked)
        finally:
            self._refreshing = False
        self._update_count()

    def _show_detail(self):
        """选中行变化时，在详情栏显示该项的完整卡名/属性/效果文本。"""
        if self.detail is None or self.table is None:
            return
        row = self.table.currentRow()
        if row < 0:
            selected = self.table.selectionModel().selectedRows()
            row = selected[0].row() if selected else -1
        item = self._view_rows[row] if 0 <= row < len(self._view_rows) else None
        if item is None:
            self.detail.setPlainText("")
            self.detail.setPlaceholderText("选中一行查看完整效果")
            self._image_key = ""
            if self.image_label is not None:
                self.image_label.setText(_NO_IMAGE)
            return
        self.detail.setPlaceholderText("")
        self.detail.setPlainText(library_picker.detail_text(item, self.kind))
        _trace("detail key=%s item=%r" % (self.key, item.get("name")))
        self._load_image(item)

    def _load_image(self, item):
        """按选中项加载卡图/装备图；角色库无图，显示占位。"""
        if self._closed:
            return
        url = str(item.get("image") or "").strip()
        key = "%s|%s" % (item.get("id", ""), item.get("name", ""))
        self._image_key = key
        if not url or self._loader is None:
            if self.image_label is not None:
                self.image_label.setText(_NO_IMAGE)
            return
        if self.kind == "equip":
            kind = "equip"
        elif self.kind == "char":
            kind = "operator"
        else:
            kind = "card"
        cached = image_cache.image_path(kind, url, download=False)
        if cached:
            _trace("image cache-hit key=%s kind=%s" % (key, kind))
            self._apply_pixmap(cached)
            return
        if self.image_label is not None:
            self.image_label.setText("加载中…")
        self._loader.fetch(kind, url, key)
        _trace("image fetch key=%s kind=%s" % (key, kind))

    def _on_image_msg(self, msg):
        """ImageLoader 在主线程回调：只在这里碰 Qt 控件。"""
        if not msg:
            return
        if msg[0] == "image":
            self._on_image_loaded(msg[1], msg[2])

    def _on_image_loaded(self, key, path):
        _trace("image loaded key=%s path=%r closed=%s" % (key, bool(path), self._closed))
        if self._closed or key != self._image_key:
            return
        try:
            if path:
                self._apply_pixmap(path)
            elif self.image_label is not None:
                self.image_label.setText(_NO_IMAGE)
        except RuntimeError:
            # 对话框的 C++ 对象已销毁（用户提前关闭），忽略回调即可。
            return

    def _apply_pixmap(self, path):
        if self.image_label is None or self._closed:
            return
        from PySide6.QtGui import QPixmap
        from PySide6.QtCore import Qt as _Qt
        try:
            pixmap = QPixmap(path)
            if pixmap.isNull():
                _trace("pixmap null %r" % path[-40:])
                self.image_label.setText(_NO_IMAGE)
                return
            size = self.image_label.size()
            scaled = pixmap.scaled(
                max(1, size.width() - 8), max(1, size.height() - 8),
                _Qt.AspectRatioMode.KeepAspectRatio,
                _Qt.TransformationMode.SmoothTransformation,
            )
            self.image_label.setPixmap(scaled)
            _trace("pixmap ok %r %dx%d" % (path[-40:], pixmap.width(), pixmap.height()))
        except RuntimeError:
            _trace("pixmap RuntimeError %r" % path[-40:])
            return

    def _select_by_names(self, names):
        from PySide6.QtCore import Qt
        value_field = ("effect" if self.value_format in ("effect", "effect_line")
                       else "name")
        self._refreshing = True
        try:
            for row in range(self.table.rowCount()):
                cell = self.table.item(row, 0)
                raw = cell.data(self._user_role) if cell is not None else None
                if raw is None:
                    continue
                if str(raw.get(value_field) or "").strip() not in names:
                    continue
                if self.multi:
                    cell.setCheckState(Qt.CheckState.Checked)
                else:
                    self.table.selectRow(row)
        finally:
            self._refreshing = False
        self._update_count()

    def _selected_items(self):
        from PySide6.QtCore import Qt
        result = []
        if self.multi:
            for row in range(self.table.rowCount()):
                cell = self.table.item(row, 0)
                if cell is None or cell.checkState() != Qt.CheckState.Checked:
                    continue
                raw = cell.data(self._user_role)
                if raw is not None:
                    result.append(raw)
            return result
        for idx in self.table.selectionModel().selectedRows():
            cell = self.table.item(idx.row(), 0)
            raw = cell.data(self._user_role) if cell is not None else None
            if raw is not None:
                result.append(raw)
        return result


def attach_picker_button(widget, config, key, task):
    """给配置项 widget 追加一个「从库选」按钮；非白名单字段什么都不做。"""
    spec = library_picker.spec_for_field(key)
    if not spec:
        return
    try:
        from PySide6.QtWidgets import QPushButton

        btn = QPushButton("从库选")
        btn.setToolTip("从卡牌 / 装备 / 角色库里点选，自动填入该配置")

        def _on_click():
            _trace("btn click key=%s kind=%s" % (key, spec[0] if spec else "?"))
            try:
                member = ""
                if key in _MEMBER_PICKER_KEYS:
                    member = str(config.get("刷存档主战员") or "").strip()
                dialog = ConfigPickerDialog(
                    key,
                    config.get(key),
                    spec,
                    widget,
                    default_char=member or None,
                    force_replace=key in _REPLACE_PICKER_KEYS,
                )
                ok, merged, picked = dialog.exec()
                if not ok:
                    return
                config[key] = merged
                if key == "指定记忆卡牌":
                    # 补丁52：从库选记忆卡时同步填「指定记忆效果」。
                    # 记忆卡同名多变体（己方/自身、+8%/+15%…），只填卡名时
                    # 选卡页拿到哪个变体算哪个，加工页没有目标效果可匹配
                    # 只能直接加工——用户以为没加工。选了哪个变体就把该
                    # 变体的首个效果行写进「指定记忆效果」，加工页才能
                    # 精准重洗到它。
                    effect_line = library_picker.first_effect_line(
                        picked[0] if picked else None
                    )
                    if effect_line:
                        old_effect = str(config.get("指定记忆效果") or "").strip()
                        config["指定记忆效果"] = effect_line
                        task.log_info(
                            "从库选：指定记忆效果 已同步为「%s」%s"
                            % (
                                effect_line[:30],
                                "" if old_effect
                                else "（原为空，此前无法精准加工重洗）",
                            )
                        )
                        try:
                            import config_io
                            config_io.refresh_task_config_widgets(task)
                        except Exception:
                            pass
                elif key == "指定记忆效果":
                    # 补丁52：效果字段本身从库选（值已是清洗后的效果行）。
                    # 「指定记忆卡牌」为空时联动补上对应卡名，让选卡页
                    # 也能按名字优先；已有卡名则不动，尊重用户手填。
                    card_name = str(
                        picked[0].get("name") if picked else ""
                    ).strip()
                    if card_name and not str(
                        config.get("指定记忆卡牌") or ""
                    ).strip():
                        config["指定记忆卡牌"] = card_name
                        task.log_info(
                            "从库选：指定记忆卡牌 已联动为「%s」" % card_name
                        )
                        try:
                            import config_io
                            config_io.refresh_task_config_widgets(task)
                        except Exception:
                            pass
                update = getattr(widget, "update_value", None)
                if callable(update):
                    update()
                try:
                    task.log_info("从库选：%s 已更新为 %s" % (
                        key, merged if isinstance(merged, str) else "、".join(str(x) for x in merged)
                    ))
                except Exception:
                    pass
            except Exception as exc:
                try:
                    from PySide6.QtWidgets import QMessageBox
                    QMessageBox.warning(widget, "从库选", "打开或写入失败：\n%s" % exc)
                except Exception:
                    pass

        btn.clicked.connect(_on_click)
        widget.add_widget(btn, stretch=0)
    except Exception:
        # 界面库缺失时静默失效，不影响原有配置控件
        pass
