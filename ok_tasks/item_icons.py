"""装备 / 武器 / 卡牌图标识别。

图标来自随包图鉴资源（equipment_catalog / gk_cards），下载到
``assets/item_icons/<kind>/<名字>.png``；识别方式和主战员一样：
ORB 特征 + 比值筛选，返回最相似的图标名字。
"""

from __future__ import annotations

import os
import pickle

import cv2
import numpy as np

_ICON_ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets", "item_icons")
_CACHE = {}
_ORB = cv2.ORB_create(nfeatures=300)
_BF = cv2.BFMatcher(cv2.NORM_HAMMING)


def _app_root():
    """F:\\ok-kes 安装目录。"""
    here = os.path.dirname(os.path.abspath(__file__))
    return os.path.abspath(
        os.path.join(here, "..", "..", "..", "..", "..")
    )


def missing_root():
    """局内识别到名字但没有图标时，截图先存到这里，下次启动自动补全。"""
    return os.path.join(_app_root(), "missing_icons")


def save_missing_icon(kind, name, image):
    """保存缺失图标到 missing_icons/<kind>/<名字>.png。"""
    filename = _safe_filename(name)
    if not filename or image is None or image.size == 0:
        return None
    folder = os.path.join(missing_root(), kind)
    try:
        os.makedirs(folder, exist_ok=True)
    except Exception:
        return None
    path = os.path.join(folder, filename + ".png")
    if os.path.exists(path):
        return None
    try:
        ok, buffer = cv2.imencode(".png", image)
        if not ok:
            return None
        buffer.tofile(path)
    except Exception:
        return None
    return path


def merge_missing_icons():
    """把 missing_icons 里缺的图标补进图鉴图标库（启动时调用），补全后删除暂存文件。"""
    copied = 0
    removed = 0
    for kind in ("equip", "card"):
        staged_folder = os.path.join(missing_root(), kind)
        if not os.path.isdir(staged_folder):
            continue
        target_folder = os.path.join(_ICON_ROOT, kind)
        os.makedirs(target_folder, exist_ok=True)
        for filename in os.listdir(staged_folder):
            if not filename.lower().endswith(".png"):
                continue
            source = os.path.join(staged_folder, filename)
            target = os.path.join(target_folder, filename)
            if os.path.exists(target):
                # 库里已有：暂存图作废，直接删掉
                try:
                    os.remove(source)
                    removed += 1
                except Exception:
                    pass
                continue
            try:
                import shutil

                shutil.copy2(source, target)
                copied += 1
            except Exception:
                continue
            try:
                os.remove(source)
                removed += 1
            except Exception:
                pass
        if copied or removed:
            _CACHE.pop(kind, None)
            cache_file = os.path.join(target_folder, "_orb_cache.pkl")
            try:
                if os.path.exists(cache_file):
                    os.remove(cache_file)
            except Exception:
                pass
    return copied


def ensure_merged():
    """每个进程只补全一次。"""
    global _MERGED
    if not _MERGED:
        _MERGED = True
        try:
            merge_missing_icons()
        except Exception:
            pass


_MERGED = False


def icon_root():
    return _ICON_ROOT


def icon_entries(kind):
    """返回 [(名字, 图片路径)]，按名字排序。"""
    ensure_merged()
    folder = os.path.join(_ICON_ROOT, kind)
    if not os.path.isdir(folder):
        return []
    entries = []
    for filename in sorted(os.listdir(folder)):
        stem, ext = os.path.splitext(filename)
        if ext.lower() not in (".png", ".jpg", ".jpeg", ".webp"):
            continue
        entries.append((stem, os.path.join(folder, filename)))
    return entries


def _imread(path):
    try:
        return cv2.imdecode(np.fromfile(path, dtype=np.uint8), cv2.IMREAD_COLOR)
    except Exception:
        return None


def _normalize(image, max_side=256):
    """把大图缩到统一尺寸，避免 ORB 在大小差异过大时匹配不上。"""
    if image is None or image.size == 0:
        return image
    height, width = image.shape[:2]
    longest = max(height, width)
    if longest <= max_side:
        return image
    scale = max_side / float(longest)
    return cv2.resize(
        image, (max(1, int(width * scale)), max(1, int(height * scale))),
        interpolation=cv2.INTER_AREA,
    )


def _build_index(kind):
    """构建/加载该类别所有图标的 ORB 描述子缓存。"""
    folder = os.path.join(_ICON_ROOT, kind)
    if not os.path.isdir(folder):
        return []
    entries = icon_entries(kind)
    signature = tuple((name, os.path.getmtime(path)) for name, path in entries)
    cache_path = os.path.join(folder, "_orb_cache.pkl")
    if os.path.exists(cache_path):
        try:
            with open(cache_path, "rb") as handle:
                cached = pickle.load(handle)
            if cached.get("signature") == signature:
                return cached.get("index", [])
        except Exception:
            pass
    index = []
    for name, path in entries:
        image = _imread(path)
        if image is None or image.size == 0:
            continue
        image = _normalize(image)
        gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
        keypoints, descriptors = _ORB.detectAndCompute(gray, None)
        if descriptors is None or len(descriptors) < 6:
            continue
        index.append((name, descriptors))
    try:
        with open(cache_path, "wb") as handle:
            pickle.dump({"signature": signature, "index": index}, handle)
    except Exception:
        pass
    return index


def load_index(kind):
    ensure_merged()
    if kind not in _CACHE:
        _CACHE[kind] = _build_index(kind)
    return _CACHE[kind]


def identify(image, kind, min_matches=8, top_k=3):
    """识别图标，返回 [(名字, 匹配数)]，按匹配数从高到低。"""
    if image is None or image.size == 0:
        return []
    image = _normalize(image)
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY) if image.ndim == 3 else image
    keypoints, descriptors = _ORB.detectAndCompute(gray, None)
    if descriptors is None or len(descriptors) < 4:
        return []
    results = []
    for name, icon_descriptors in load_index(kind):
        try:
            matches = _BF.knnMatch(descriptors, icon_descriptors, k=2)
        except cv2.error:
            continue
        good = [m for m, n in matches if m.distance < 0.75 * n.distance]
        if len(good) >= min_matches:
            results.append((name, len(good)))
    results.sort(key=lambda item: item[1], reverse=True)
    return results[:top_k]


def identify_file(path, kind, **kwargs):
    return identify(_imread(path), kind, **kwargs)


_PREFIXES = (
    "协调：", "协调:", "变异：", "变异:", "畸变：", "畸变:",
    "绽放：", "绽放:", "同调：", "同调:", "命令：", "命令:",
    "协作：", "协作:", "契约：", "契约:",
)


def base_name(name):
    """去掉图鉴里的前缀（协作：/契约：），得到游戏内基础名称。"""
    value = str(name or "").strip()
    for prefix in _PREFIXES:
        if value.startswith(prefix):
            return value[len(prefix):]
    return value


def _safe_filename(name):
    import re

    value = re.sub(r'[\\/:*?"<>|]', "_", str(name or "")).strip()
    return value[:80]


def save_icon(kind, name, image):
    """把游戏内图标样本保存进库（同名已存在则跳过）；返回保存路径或 None。"""
    filename = _safe_filename(name)
    if not filename or image is None or image.size == 0:
        return None
    folder = os.path.join(_ICON_ROOT, kind)
    try:
        os.makedirs(folder, exist_ok=True)
    except Exception:
        return None
    path = os.path.join(folder, filename + ".png")
    if os.path.exists(path):
        return None
    try:
        ok, buffer = cv2.imencode(".png", image)
        if not ok:
            return None
        buffer.tofile(path)
    except Exception:
        return None
    _CACHE.pop(kind, None)
    cache_file = os.path.join(folder, "_orb_cache.pkl")
    try:
        if os.path.exists(cache_file):
            os.remove(cache_file)
    except Exception:
        pass
    return path


def identify_region(frame, region, kind, **kwargs):
    """从整帧画面的归一化区域 (x1, y1, x2, y2) 裁剪后识别。"""
    if frame is None:
        return []
    height, width = frame.shape[:2]
    x1, y1, x2, y2 = region
    crop = frame[
        max(0, int(y1 * height)):min(height, int(y2 * height)),
        max(0, int(x1 * width)):min(width, int(x2 * width)),
    ]
    return identify(crop, kind, **kwargs)
