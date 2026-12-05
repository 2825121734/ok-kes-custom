"""OCR 文本修正库：把常见 OCR 错字替换成正确文本。

游戏 OCR 常把形近字认错（丢一笔、5 看成 3、把「己方」认成「己」等）。
放宽匹配阈值去兜这些错，代价是会把同名不同效果的卡一起命中；
这里改成「先修文本、再严格匹配」：维护一张「认错串 => 正确串」的表，
在文本归一化阶段先替换，再交给严格匹配，既不漏也不误。

文件位置（按顺序探测，找到几个就读几个并合并）：
  <当前工作目录>/configs/文本修正.json
  <ok_tasks 的上级目录>/configs/文本修正.json
  <当前工作目录>/configs/文本修正.txt
  <ok_tasks 的上级目录>/configs/文本修正.txt

两种格式都支持：
  文本修正.json —— [{"traditional": "错字", "simplified": "正确"}]
  文本修正.txt  —— 每行「错字 => 正确」，# 开头为注释

替换按「长串优先」执行，避免短词先吃掉长词的一部分。
任一侧为空、或两侧修完相同（如只是简繁差异）的条目不参与替换。
"""
from __future__ import annotations

import json
import re
import time
from pathlib import Path

try:
    from opencc import OpenCC

    try:
        _jp2t = OpenCC('jp2t')
    except Exception:
        class _IdentityConverter:
            def convert(self, text):
                return text

        _jp2t = _IdentityConverter()
    _t2s = OpenCC('t2s')
except Exception:
    class _IdentityConverter:
        def convert(self, text):
            return text

    _jp2t = _IdentityConverter()
    _t2s = _IdentityConverter()

_JSON_NAME = "文本修正.json"
_TXT_NAME = "文本修正.txt"

# 每 2 秒才重新 stat 一次，避免每帧每个文本框都打系统调用
_CACHE_TTL = 2.0
_cache = []
_cache_signature = None
_cache_checked_at = 0.0
_compiled = None
_compiled_signature = None


def base_normalize(text):
    """只做 jp2t/t2s，不应用人工修正（用于归一化修正条目本身）。"""
    return _t2s.convert(_jp2t.convert(str(text or "")))


def _candidate_dirs():
    """返回可能存放修正库的 configs 目录（去重，保持顺序）。"""
    here = Path(__file__).resolve().parent
    dirs = [
        Path.cwd() / "configs",
        here.parent / "configs",
        here / "configs",
        Path.cwd().parent / "working" / "configs",
    ]
    unique = []
    for directory in dirs:
        if directory not in unique:
            unique.append(directory)
    return unique


def _candidate_files():
    files = []
    for directory in _candidate_dirs():
        files.append(directory / _JSON_NAME)
        files.append(directory / _TXT_NAME)
    return files


def corrections_path():
    """返回首个已存在的修正库文件；都不存在时返回首选写入路径。"""
    for path in _candidate_files():
        if path.is_file():
            return path
    return _candidate_dirs()[0] / _JSON_NAME


def _signature():
    items = []
    for path in _candidate_files():
        try:
            items.append((str(path), path.stat().st_mtime))
        except OSError:
            continue
    return tuple(items)


def _read_json(path):
    rows = []
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except Exception:
        return rows
    if not isinstance(data, list):
        return rows
    for item in data:
        if not isinstance(item, dict):
            continue
        source = str(item.get("traditional", "") or "").strip()
        target = str(item.get("simplified", "") or "").strip()
        if source and target:
            rows.append((source, target))
    return rows


def _read_txt(path):
    rows = []
    try:
        content = path.read_text(encoding="utf-8-sig")
    except Exception:
        return rows
    for line in content.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        match = re.match(r"^(.+?)\s*(?:=>|->|→|＝|=)\s*(.+)$", line)
        if not match:
            continue
        source = match.group(1).strip()
        target = match.group(2).strip()
        if source and target:
            rows.append((source, target))
    return rows


def _load():
    """读取所有修正库文件并合并，按文件 mtime 做 2 秒节流缓存。"""
    global _cache, _cache_signature, _cache_checked_at
    now = time.monotonic()
    if (
        _cache_signature is not None
        and now - _cache_checked_at < _CACHE_TTL
    ):
        return _cache
    _cache_checked_at = now
    signature = _signature()
    if signature == _cache_signature:
        return _cache
    rows = []
    for path in _candidate_files():
        if not path.is_file():
            continue
        if path.suffix.lower() == ".json":
            rows.extend(_read_json(path))
        else:
            rows.extend(_read_txt(path))
    _cache = rows
    _cache_signature = signature
    return _cache


def load_corrections():
    """返回 [{"traditional": 错字, "simplified": 正确}, ...]。"""
    return [
        {"traditional": source, "simplified": target}
        for source, target in _load()
    ]


def _mappings():
    """编译成 (错字, 正确) 列表，长串优先，且只保留真正有差异的条目。"""
    global _compiled, _compiled_signature
    signature = _cache_signature
    if _compiled is not None and _compiled_signature == signature:
        return _compiled
    mappings = []
    seen = set()
    for source, target in _load():
        key = re.sub(r"\s+", "", base_normalize(source))
        value = re.sub(r"\s+", "", base_normalize(target))
        if not key or not value or key == value:
            continue
        if (key, value) in seen:
            continue
        seen.add((key, value))
        mappings.append((key, value))
    # 长串优先，避免「攻击卡」先于「攻击卡牌」命中导致后半截留下
    mappings.sort(key=lambda pair: len(pair[0]), reverse=True)
    _compiled = mappings
    _compiled_signature = signature
    return mappings


def apply_corrections(text):
    """去空白后按长串优先替换；没有配置时不产生任何开销。"""
    value = str(text or "")
    mappings = _mappings()
    if not mappings:
        return value
    # 换行/OCR 断行会把一个词拆成两段，先去掉所有空白再替换
    value = re.sub(r"\s+", "", value)
    for source, target in mappings:
        if source in value:
            value = value.replace(source, target)
    return value


def apply_corrections_plain(text):
    """按长串优先替换，但保留原有空白（用于图鉴/配置里展示的文本）。"""
    value = str(text or "")
    mappings = _mappings()
    if not mappings:
        return value
    for source, target in mappings:
        if source in value:
            value = value.replace(source, target)
    return value


def save_corrections(rows):
    """把条目写回首选位置的 JSON（程序内暂未提供编辑界面，手工改文件即可）。"""
    cleaned = []
    for item in rows:
        if not isinstance(item, dict):
            continue
        source = str(item.get("traditional", "") or "").strip()
        target = str(item.get("simplified", "") or "").strip()
        if source and target:
            cleaned.append({"traditional": source, "simplified": target})
    path = _candidate_dirs()[0] / _JSON_NAME
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(cleaned, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    global _cache_signature, _cache_checked_at, _compiled, _compiled_signature
    _cache_signature = None
    _cache_checked_at = 0.0
    _compiled = None
    _compiled_signature = None
    return cleaned
