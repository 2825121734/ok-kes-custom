# -*- coding: utf-8 -*-
"""法典设置：把「获得法典 / 合成法典」的四项配置收进一个弹窗入口。

补丁65：原来 ChaosMode 配置面板里有四项法典相关配置（下限、上限、拉黑、
难度），界面显得臃肿。这里用一个「法典设置」按钮承载，底层配置键不变，
运行逻辑（utils_chaos）不需要任何改动。

模块级 _WINDOWS 持有弹窗强引用：非模态窗口若无人引用，回调返回后立刻被 GC，
Qt 正在显示的原生窗口被销毁会直接崩溃进程（与 run_stats_ui 同样处理）。
"""

from __future__ import annotations

import re

_WINDOWS = []

KEY_LOW = "存储数据保存上限大于多少"
KEY_HIGH = "存储数据保存上限小于多少"
KEY_BLACKLIST = "拉黑法典"
KEY_DIFFICULTY = "法典合成难度"


def as_int(value, default):
    """配置可能被手改成字符串/非法值，读界面时统一回落默认值。"""
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return default


def as_words(value):
    """配置里的拉黑词条可能是列表，也可能是逗号分隔的字符串。"""
    if isinstance(value, (list, tuple)):
        return [str(w).strip() for w in value if str(w).strip()]
    if value is None:
        return []
    return [w.strip() for w in re.split(r"[,，;；、]", str(value)) if w.strip()]


def words_to_text(words):
    return "，".join(as_words(words))


def read_config(config):
    """从 task.config 读出四项界面初值。"""
    return {
        KEY_LOW: as_int(config.get(KEY_LOW, 120), 120),
        KEY_HIGH: as_int(config.get(KEY_HIGH, 0), 0),
        KEY_DIFFICULTY: as_int(config.get(KEY_DIFFICULTY, 0), 0),
        KEY_BLACKLIST: words_to_text(config.get(KEY_BLACKLIST, [])),
    }


def parse_dialog_values(low, high, difficulty, blacklist_text):
    """把界面控件值转成要写回 task.config 的四项配置。"""
    words = as_words(blacklist_text)
    return {
        KEY_LOW: as_int(low, 120),
        KEY_HIGH: as_int(high, 0),
        KEY_DIFFICULTY: as_int(difficulty, 0),
        KEY_BLACKLIST: words,
    }


def _build_widget(task):
    """构建并返回设置弹窗；调用方负责持有引用并显示。"""
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import (
        QDialog, QFormLayout, QFrame, QHBoxLayout, QLabel, QLineEdit,
        QPushButton, QSpinBox, QVBoxLayout,
    )

    values = read_config(task.config)

    win = QDialog()
    win.setWindowTitle("法典设置")
    win.setMinimumWidth(430)
    win.setStyleSheet(
        "QDialog{background:#f5f6fa;}"
        "QLabel#tip{color:#6b7280;font-size:12px;}"
        "QFrame{background:#ffffff;border:1px solid #e3e7ef;border-radius:8px;}"
        "QSpinBox,QLineEdit{border:1px solid #dfe3ea;border-radius:6px;padding:4px 8px;"
        "background:#ffffff;color:#1f2430;}"
        "QPushButton{border:1px solid #dfe3ea;border-radius:6px;padding:6px 18px;"
        "background:#ffffff;color:#2a3040;}"
        "QPushButton:hover{border:1px solid #4f7cff;color:#3559c7;}"
    )

    layout = QVBoxLayout(win)

    tip = QLabel(
        "获得法典：只取保存上限在「下限~上限」之间的法典；上限 0 表示不限。\n"
        "合成法典：难度 0 表示保持游戏当前值，其它值会自动点 + / - 调到目标。\n"
        "拉黑法典：按词条匹配，多个关键词用逗号分隔；命中就换下一张，"
        "全都命中则不选并重新刷新。"
    )
    tip.setObjectName("tip")
    tip.setWordWrap(True)
    layout.addWidget(tip)

    card = QFrame()
    form = QFormLayout(card)

    low = QSpinBox()
    low.setObjectName("codex_low")
    low.setRange(0, 170)
    low.setValue(values[KEY_LOW])
    form.addRow("保存上限下限", low)

    high = QSpinBox()
    high.setObjectName("codex_high")
    high.setRange(0, 200)
    high.setValue(values[KEY_HIGH])
    form.addRow("保存上限上限（0不限）", high)

    difficulty = QSpinBox()
    difficulty.setObjectName("codex_difficulty")
    difficulty.setRange(0, 12)
    difficulty.setValue(values[KEY_DIFFICULTY])
    form.addRow("合成难度（0不动）", difficulty)

    blacklist = QLineEdit()
    blacklist.setObjectName("codex_blacklist")
    blacklist.setText(values[KEY_BLACKLIST])
    blacklist.setPlaceholderText("例如：疾病4，痛苦4")
    form.addRow("拉黑法典词条", blacklist)

    layout.addWidget(card)

    buttons = QHBoxLayout()
    buttons.addStretch(1)
    save_btn = QPushButton("保存")
    save_btn.setObjectName("codex_save")
    cancel_btn = QPushButton("取消")
    cancel_btn.setObjectName("codex_cancel")
    buttons.addWidget(cancel_btn)
    buttons.addWidget(save_btn)
    layout.addLayout(buttons)

    def save():
        parsed = parse_dialog_values(
            low.value(), high.value(), difficulty.value(), blacklist.text()
        )
        for key, value in parsed.items():
            try:
                task.config[key] = value
            except Exception as exc:  # pragma: no cover - 配置落盘失败只记日志
                try:
                    task.log_info(f"法典设置：写入 {key} 失败 {exc}")
                except Exception:
                    pass
        try:
            task.log_info(
                "法典设置已保存：下限=%s 上限=%s 难度=%s 拉黑=%s"
                % (
                    parsed[KEY_LOW], parsed[KEY_HIGH], parsed[KEY_DIFFICULTY],
                    "、".join(parsed[KEY_BLACKLIST]) or "无",
                )
            )
        except Exception:
            pass
        win.accept()

    save_btn.clicked.connect(save)
    cancel_btn.clicked.connect(win.reject)
    return win


def make_codex_settings_callback(task):
    """返回一个可直接接到 config_type 按钮上的 callback（弹窗模式）。"""

    def _run():
        from PySide6 import QtWidgets  # noqa: F401 - 缺库时走 ChaosMode 兜底

        for w in list(_WINDOWS):
            try:
                if w.isVisible():
                    w.raise_()
                    w.activateWindow()
                    return
            except RuntimeError:
                pass
            if w not in _WINDOWS:  # pragma: no cover - 极端情况防御
                continue
            _WINDOWS.remove(w)
        try:
            win = _build_widget(task)
        except Exception as exc:
            try:
                task.log_info(f"法典设置：界面构建失败 {exc}")
            except Exception:
                pass
            return
        _WINDOWS.append(win)
        win.show()

    return _run
