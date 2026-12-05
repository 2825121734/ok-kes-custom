# -*- coding: utf-8 -*-
"""「运行统计」：本次（自点开始）/ 历史累计的局数、成功次数、保留存档份数。

两个入口：
- make_stats_page()      侧边栏导航页（MainWindow.addSubInterface 持有引用，无 GC 风险）
- make_stats_callback()  配置按钮弹窗（模块级 _WINDOWS 持有引用，防止 Python GC
                          在窗口显示期间销毁 Qt 对象导致原生崩溃）
数据来自 run_stats 的事件计数文件（补丁48，毫秒级读写，不扫描日志）。
"""
from __future__ import annotations

# 持有弹窗的强引用：非模态窗口若无人引用，回调返回后立刻被 GC，
# Qt 正在显示的原生窗口被销毁会直接崩溃进程。
_WINDOWS = []


def _build_widget():
    """构建统计界面，返回 widget。调用方负责持有引用。"""
    from PySide6.QtCore import QEvent, QObject, QTimer
    from PySide6.QtWidgets import (
        QFrame, QHBoxLayout, QLabel, QPushButton, QVBoxLayout,
        QWidget,
    )

    import run_stats

    win = QWidget()
    win.setWindowTitle("运行统计 · 侧边栏")
    win.setMinimumWidth(340)
    win.setStyleSheet(
        "QWidget{background:#f5f6fa;}"
        "QLabel#title{font-size:15px;font-weight:700;color:#1f2430;}"
        "QFrame#card{background:#ffffff;border:1px solid #e3e7ef;border-radius:10px;}"
        "QLabel#big{font-size:26px;font-weight:700;color:#2c46a8;}"
        "QLabel#k{font-size:12px;color:#7b8291;}"
        "QLabel#v{font-size:12px;color:#4a5160;}"
        "QPushButton{background:#ffffff;border:1px solid #dfe3ea;border-radius:8px;"
        "padding:6px 14px;color:#2a3040;}"
        "QPushButton:hover{border:1px solid #4f7cff;color:#3559c7;}"
    )
    root = QVBoxLayout(win)
    root.setContentsMargins(14, 12, 14, 12)
    root.setSpacing(10)

    title = QLabel("运行统计")
    title.setObjectName("title")
    root.addWidget(title)

    values = {}
    cards = QHBoxLayout()
    cards.setSpacing(10)
    # 补丁55：第三张卡片原本读「本地配置方案份数」（跟刷存档无关，一直是
    # 12 这种对不上的数字），改成真正统计「保留下来的存档份数」：
    # 目标存档高于保留阈值才 +1，被删掉/没刷出达标存档都不计。
    for label, key in (("本次跑了（局）", "runs"), ("本次成功（次）", "wins"),
                       ("保留存档（份）", "kept")):
        card = QFrame()
        card.setObjectName("card")
        lay = QVBoxLayout(card)
        lay.setContentsMargins(12, 10, 12, 10)
        lay.setSpacing(2)
        big = QLabel("-")
        big.setObjectName("big")
        cap = QLabel(label)
        cap.setObjectName("k")
        if key == "kept":
            tip = ("点「开始」后，对局结束留在存档里的份数：\n"
                   "只有目标主战员存档高于「保留大于多少TB的存档」才 +1，\n"
                   "被删掉或没刷出达标存档不计。")
            big.setToolTip(tip)
            cap.setToolTip(tip)
            card.setToolTip(tip)
        lay.addWidget(big)
        lay.addWidget(cap)
        cards.addWidget(card, 1)
        values[key] = big
    root.addLayout(cards)

    # 补丁48：第二行展示历史累计（点开始只清零「本次」，累计一直在）
    totals = QHBoxLayout()
    totals.setSpacing(10)
    for label, key in (("累计跑了（局）", "total_runs"),
                       ("累计成功（次）", "total_wins")):
        card = QFrame()
        card.setObjectName("card")
        lay = QVBoxLayout(card)
        lay.setContentsMargins(12, 10, 12, 10)
        lay.setSpacing(2)
        big = QLabel("-")
        big.setObjectName("big")
        cap = QLabel(label)
        cap.setObjectName("k")
        lay.addWidget(big)
        lay.addWidget(cap)
        totals.addWidget(card, 1)
        values[key] = big
    root.addLayout(totals)

    info = QLabel("")
    info.setObjectName("v")
    info.setWordWrap(True)
    root.addWidget(info)

    btns = QHBoxLayout()
    refresh = QPushButton("立即刷新")
    close = QPushButton("关闭")
    btns.addWidget(refresh)
    btns.addStretch(1)
    btns.addWidget(close)
    root.addLayout(btns)

    def render(s):
        values["runs"].setText(str(s["runs"]))
        values["wins"].setText(str(s["wins"]))
        values["kept"].setText(str(s.get("kept", 0)))
        values["total_runs"].setText(str(s["total_runs"]))
        values["total_wins"].setText(str(s["total_wins"]))
        info.setText(
            "本次胜率 %s · 累计胜率 %s\n"
            "累计保留存档 %d 份 · 本地配置方案 %d 份\n"
            "本次开始 %s · 最后计数 %s · 本地时间 %s"
            % (s["rate"], s["total_rate"], s.get("total_kept", 0),
               s.get("profiles", 0), s["session_started"] or "-",
               s["last"] or "-", s["updated"]))

    # 事件计数文件读写毫秒级，正常一次就能取到；取不到时 300ms 快速轮询补上
    spin = QTimer(win)
    spin.setInterval(300)

    def on_refresh():
        # 侧边栏页面切走（不可见）时不做任何统计，回来再补
        if not win.isVisible():
            spin.stop()
            return
        try:
            s = run_stats.snapshot_async()
        except Exception as exc:
            info.setText("读取统计失败：%s" % exc)
            spin.stop()
            return
        if not s:
            info.setText("正在读取统计…")
            if not spin.isActive():
                spin.start()
            return
        spin.stop()
        render(s)

    spin.timeout.connect(on_refresh)

    class _ShowFilter(QObject):
        """页面重新可见时立刻刷新一次，不用等下一个 2 秒周期。"""

        def eventFilter(self, obj, event):
            if event.type() == QEvent.Type.Show:
                QTimer.singleShot(0, on_refresh)
            return False

    show_filter = _ShowFilter(win)
    win.installEventFilter(show_filter)

    refresh.clicked.connect(on_refresh)
    close.clicked.connect(win.close)
    on_refresh()

    timer = QTimer(win)
    timer.timeout.connect(on_refresh)
    timer.start(2000)
    win.destroyed.connect(timer.stop)
    win.destroyed.connect(spin.stop)
    return win


def make_stats_page():
    """侧边栏导航页：引用由 MainWindow 的堆栈窗口持有。"""
    return _build_widget()


def make_stats_callback(task):
    """返回一个可直接接到 config_type 按钮上的 callback（弹窗模式）。"""

    def _run():
        win = None
        for w in list(_WINDOWS):
            try:
                if w.isVisible():
                    w.raise_()
                    w.activateWindow()
                    return
            except RuntimeError:
                pass
            # 不可见（已关闭）或已被销毁的窗口直接清出引用表
            _WINDOWS.remove(w)
        try:
            win = _build_widget()
        except Exception as exc:
            try:
                task.log_info("运行统计：界面构建失败 %s" % exc)
            except Exception:
                pass
            return
        _WINDOWS.append(win)
        win.destroyed.connect(
            lambda *_: (_WINDOWS.remove(win) if win in _WINDOWS else None))
        win.show()

    return _run
