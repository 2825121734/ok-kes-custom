# -*- coding: utf-8 -*-
"""卡牌 / 装备图片的按需下载与本地缓存（只读网络，仅图鉴里使用）。

设计要点
--------
* 只在用户点开图鉴、选中某张卡/装备时才下载对应那一张，绝不为挂机主流程发请求。
* 下载到 ok_tasks/assets/image_cache/{kind}/ 下，文件名是 URL 的 md5 + 扩展名，
  命中缓存直接读盘，不再联网；赛季换图但 URL 不变时缓存仍有效。
* 失败（无网络 / 限流 / 404）一律返回 None，由界面显示占位图，绝不抛异常、
  绝不卡住界面；下载超时 8 秒。
* 全程只用标准库 urllib，不引入 requests/PIL，发布包依赖不变。

对外接口：
  image_path(kind, url) -> str | None   取本地缓存路径（下载或命中）
  download_many(kind, urls, ...)        顺序批量下载（带限速、可中止）
  clear_cache(kind=None) -> int          清缓存，返回删除文件数
  cache_dir(kind) -> str
"""
from __future__ import annotations

import hashlib
import os
import threading
import time
import urllib.request

_KINDS = ("card", "equip", "operator", "gkcard")
_BASE = os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "assets", "image_cache"
)
_TIMEOUT = 8
# 默认懒加载和批量下载共用这一下限：两次真实网络请求至少间隔 0.25 秒。
# 图鉴是只读工具，宁可慢一点，也不要给 wiki 连续请求。
_MIN_INTERVAL = 0.25
_net_lock = threading.Lock()
_last_request = [0.0]
_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
)
_HEADERS = {
    "User-Agent": _UA,
    "Referer": "https://www.gamekee.com/czn/",
    "Accept": "image/avif,image/webp,image/apng,image/svg+xml,image/*,*/*;q=0.8",
    "Accept-Language": "zh-CN,zh;q=0.9",
}
# gamekee 的 cdnimg-v2 域名经常被风控（HTTP 567），老域名 cdnimg 仍可直连。
# 只在下载失败时回退，不改缓存键（URL 的 md5 保持不变）。
_FALLBACK_PREFIX = "https://cdnimg-v2.gamekee.com/"


def _fetch_bytes(url):
    """按原 URL 取图；被风控时自动试老域名。失败返回 None。"""
    primary = str(url)
    fallback = primary.replace(_FALLBACK_PREFIX, "https://cdnimg.gamekee.com/")
    candidates = [primary] + ([fallback] if fallback != primary else [])
    for candidate in candidates:
        try:
            req = urllib.request.Request(candidate, headers=_HEADERS)
            with urllib.request.urlopen(req, timeout=_TIMEOUT) as response:
                data = response.read()
            if data and len(data) <= 8 * 1024 * 1024:
                return data
        except Exception:
            continue
    return None


def cache_dir(kind):
    kind = kind if kind in _KINDS else "card"
    path = os.path.join(_BASE, kind)
    os.makedirs(path, exist_ok=True)
    return path


def _filename(url):
    digest = hashlib.md5(str(url).encode("utf-8")).hexdigest()
    return digest + ".img"


def _pace():
    """保证两次真实下载之间至少间隔 _MIN_INTERVAL 秒。"""
    with _net_lock:
        wait = _MIN_INTERVAL - (time.monotonic() - _last_request[0])
        if wait > 0:
            time.sleep(wait)
        _last_request[0] = time.monotonic()


def image_path(kind, url, download=True):
    """返回本地图片路径；缓存未命中时按需下载，失败返回 None。"""
    if not url:
        return None
    path = os.path.join(cache_dir(kind), _filename(url))
    if os.path.exists(path) and os.path.getsize(path) > 0:
        return path
    if not download:
        return None
    _pace()
    data = _fetch_bytes(url)
    if data is None:
        return None
    tmp = path + ".%d.tmp" % os.getpid()
    try:
        with open(tmp, "wb") as handle:
            handle.write(data)
        os.replace(tmp, path)
    except Exception:
        try:
            os.remove(tmp)
        except OSError:
            pass
        return None
    return path


def download_many(kind, urls, progress=None, should_stop=None):
    """顺序下载一批图片（去重、跳过缓存、统一限速）。

    返回 ``(新增数, 失败数, 已有缓存数)``。``progress(done, total)`` 每处理
    一张回调一次；``should_stop()`` 为真时立即停止。任何异常都被吞掉，
    保证批量下载不会把图鉴界面带崩。
    """
    kind = kind if kind in _KINDS else "card"
    unique = []
    seen = set()
    for raw in urls or ():
        url = str(raw or "").strip()
        if not url or url in seen:
            continue
        seen.add(url)
        unique.append(url)
    total = len(unique)
    added = failed = cached = 0
    for index, url in enumerate(unique, 1):
        if should_stop and should_stop():
            break
        path = os.path.join(cache_dir(kind), _filename(url))
        if os.path.exists(path) and os.path.getsize(path) > 0:
            cached += 1
        elif image_path(kind, url, download=True):
            added += 1
        else:
            failed += 1
        if progress:
            try:
                progress(index, total)
            except Exception:
                pass
    return added, failed, cached


def clear_cache(kind=None):
    """清掉缓存文件；kind=None 清全部。返回删除数量。"""
    kinds = _KINDS if kind is None else (kind,)
    removed = 0
    for name in kinds:
        folder = os.path.join(_BASE, name if name in _KINDS else "card")
        if not os.path.isdir(folder):
            continue
        for entry in os.listdir(folder):
            path = os.path.join(folder, entry)
            try:
                if os.path.isfile(path):
                    os.remove(path)
                    removed += 1
            except Exception:
                pass
    return removed
