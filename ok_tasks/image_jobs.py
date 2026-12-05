# -*- coding: utf-8 -*-
"""图片异步加载（队列版，替换 Qt 线程池 + 跨线程信号）。

为什么改成这样
--------------
2026-11-20 实证：本应用里用 QThreadPool + QRunnable + 跨线程 Signal 取图，
多次出现 Qt6Core.dll 0xc0000005（崩在 QObject::setProperty 内部，典型的
QObject 生命周期/跨线程元对象问题）原生崩溃，pythonw 无控制台、无从排查。

队列方案的边界非常干净：
  · 后台：普通 daemon 线程，只做「读缓存/下载文件」和「往 Queue 塞结果」，
    全程不碰任何 Qt 对象，也不需要 Signal；
  · 主线程：QTimer 每 80ms 取空队列，在 GUI 线程里更新控件。

对外只有 ImageLoader 一个类：
  fetch(kind, url, key)          取单张图（缓存命中直接读盘，否则下载）
  download_many(kind, urls)      批量按顺序下载（带限速、可中止）
  request_stop() / stopping      中止批量下载
  close()                        关闭（对话框销毁前调用，之后不再回调）

消息格式（on_message 收到的 tuple）：
  ("image", key, path)                       单张图结果，path 为空表示失败
  ("progress", done, total)                  批量下载进度
  ("done", added, failed, cached, stopped)   批量下载结束
"""
from __future__ import annotations

import queue
import threading

import image_cache


class ImageLoader:
    def __init__(self, widget, on_message, interval_ms=80):
        from PySide6.QtCore import QTimer

        self._queue = queue.Queue()
        self._stop = threading.Event()
        self._on_message = on_message
        self._closed = False
        self.timer = QTimer(widget)
        self.timer.setInterval(interval_ms)
        self.timer.timeout.connect(self._drain)
        self.timer.start()

    # ---------- 对外 ----------
    def fetch(self, kind, url, key):
        """后台取单张图；结果通过 ("image", key, path) 回到主线程。"""
        if self._closed or not url:
            return
        threading.Thread(
            target=self._fetch, args=(kind, url, key), daemon=True
        ).start()

    def download_many(self, kind, urls):
        """后台按顺序下载一批图；进度/结束都走队列回主线程。"""
        if self._closed:
            return
        self._stop = threading.Event()
        threading.Thread(
            target=self._download, args=(kind, list(urls or ()), self._stop),
            daemon=True,
        ).start()

    def request_stop(self):
        self._stop.set()

    @property
    def stopping(self):
        return self._stop.is_set()

    def close(self):
        """对话框关闭时调用：停掉定时器，此后消息一律丢弃。"""
        self._closed = True
        try:
            self._stop.set()
            self.timer.stop()
        except Exception:
            pass

    # ---------- 线程体（绝不碰 Qt） ----------
    def _fetch(self, kind, url, key):
        path = ""
        try:
            path = image_cache.image_path(kind, url) or ""
        except Exception:
            path = ""
        self._queue.put(("image", key, path))

    def _download(self, kind, urls, stop):
        added = failed = cached = 0
        try:
            added, failed, cached = image_cache.download_many(
                kind,
                urls,
                progress=lambda done, total: self._queue.put(
                    ("progress", done, total)),
                should_stop=stop.is_set,
            )
        except Exception:
            pass
        self._queue.put(("done", added, failed, cached, stop.is_set()))

    # ---------- 主线程轮询 ----------
    def _drain(self):
        for _ in range(100):
            try:
                msg = self._queue.get_nowait()
            except queue.Empty:
                return
            if self._closed:
                continue
            try:
                self._on_message(msg)
            except Exception:
                pass
