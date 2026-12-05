"""卡名数据库：把目录里的槽位家族变成「别名组」，给卡名匹配兜底。

背景（2026-11-16 用户实测）：游戏卡面上显示的是基础卡名（如「锁定目标」），
而卡牌目录里灵光一闪变体有各自的名字（如「捕捉目标」）。配置里写了变体名、
画面上 OCR 出基础名时，原有的「互相包含 + 编辑距离≤1」匹配必然失配 ——
捕捉目标/锁定目标编辑距离为 2，冥想、奖励、复制、闪光选择全部漏配。

本模块完全离线、纯标准库：
* ``deck_code_catalog.json``  槽位/变体 ID -> 卡名（同槽位 = 同一家族 = 互为别名）
* ``deck_code_names.json``    截图补名表（补名表里的 slot_hints 也进家族）

只被 utils 的匹配函数在「直接包含匹配失败后」调用，任何异常都不影响主流程。
"""

from __future__ import annotations

import difflib
import json
import re
import unicodedata
from pathlib import Path

_FOLDER = Path(__file__).resolve().parent

# 变体后缀：灵光一闪(rsp1..5)/觉醒(lbk)/变异(mut) 都视为同一槽位家族。
# pot（交战射击 vs 交叉射击）是独立的强化基础牌，不算别名，避免误配。
_VARIANT_SUFFIX = re.compile(r"_(?:rsp\d+|lbk|mut\d*)$")

_CATALOG = None
_OVERRIDES = None
# 归一化卡名 -> 所在家族的归一化卡名集合（含自身）
_ALIAS = {}
# 归一化卡名列表，用于 OCR 错字纠错兜底
_KNOWN = []


def _load_json(name):
    try:
        data = json.loads((_FOLDER / name).read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _normalize(text):
    """与 utils._card_name_key 同思路的轻量归一化：NFKC、去空白标点、转小写。"""
    if not text:
        return ""
    value = unicodedata.normalize("NFKC", str(text))
    return re.sub(r"[\s\W_]+", "", value).lower()


def _ensure_loaded():
    global _CATALOG, _OVERRIDES, _ALIAS, _KNOWN
    if _CATALOG is not None:
        return
    _CATALOG = _load_json("deck_code_catalog.json")
    _OVERRIDES = _load_json("deck_code_names.json")

    families = {}

    def _family_of(slot_id):
        return _VARIANT_SUFFIX.sub("", str(slot_id or ""))

    def _add(slot_id, name):
        name = str(name or "").strip()
        if not name:
            return
        key = _normalize(name)
        if not key:
            return
        families.setdefault(_family_of(slot_id), set()).add(key)

    for slot_id, item in (_CATALOG.get("cards") or {}).items():
        if isinstance(item, dict):
            _add(slot_id, item.get("name"))

    overrides = (_OVERRIDES.get("characters") or {}) if _OVERRIDES else {}
    for info in overrides.values():
        if not isinstance(info, dict):
            continue
        for slot_id, name in (info.get("slot_hints") or {}).items():
            _add(slot_id, name)
        for name in (info.get("card_names") or []):
            # 补名表没有槽位对应的卡名：单独成组（至少参与纠错词库）。
            _add(f"solo_{_normalize(name)}", name)
        for name in (info.get("memory_cards") or []):
            _add(f"solo_{_normalize(name)}", name)
        for name in (info.get("unique_names") or []):
            _add(f"solo_{_normalize(name)}", name)

    # 旧目录卡名 -> Wiki 卡名的兼容组（同一 Card id 改名），
    # 让写着旧名的老配置继续能匹配游戏卡面。
    legacy = _load_json("deck_code_legacy_aliases.json")
    for index, group in enumerate(legacy.get("groups") or []):
        if not isinstance(group, (list, tuple)):
            continue
        keys = {_normalize(name) for name in group if name}
        keys.discard("")
        if len(keys) < 2:
            continue
        families[f"legacy_{index}"] = keys

    # gamekee 卡名 <-> deck 卡名兼容组（全角/半角、闪光等级后缀等差异），
    # 让写着任一套名字的配置都能命中游戏卡面。
    gk_alias = _load_json("gk_aliases.json")
    for index, group in enumerate(gk_alias.get("groups") or []):
        if not isinstance(group, (list, tuple)):
            continue
        keys = {_normalize(name) for name in group if name}
        keys.discard("")
        if len(keys) < 2:
            continue
        families[f"gk_{index}"] = keys

    # 补丁60：wiki 卡名 <-> 游戏内卡名（解码游戏条目时建立的按效果对齐映射）。
    # 旧配置写着「光荣的抵抗 / 永劫之火」，画面 OCR 是「坚守荣光 / 永劫火种」
    # 时不再漏配；与槽位家族走同一套 names_related 兜底。
    try:
        from game_card_names import aliases as _game_aliases
        for index, group in enumerate(_game_aliases()):
            if not isinstance(group, (list, tuple)):
                continue
            keys = {_normalize(name) for name in group if name}
            keys.discard("")
            if len(keys) < 2:
                continue
            families[f"game_{index}"] = keys
    except Exception:
        pass

    _ALIAS = {
        key: frozenset(group)
        for group in families.values()
        for key in group
    }
    _KNOWN = sorted(_ALIAS)


def known_names():
    """数据库里收录的全部卡名（归一化后），用于调试与纠错。"""
    _ensure_loaded()
    return list(_KNOWN)


def alias_group(name):
    """返回与给定卡名同槽位家族的归一化卡名集合（不含已知卡名时返回空集）。"""
    _ensure_loaded()
    return set(_ALIAS.get(_normalize(name)) or ())


def correct_name(text):
    """把 OCR 读出的卡名纠正成数据库里最接近的已知卡名。

    只在「完全不在词库」时才纠错，且要求最佳匹配唯一并明显高于第二名，
    避免把「剑雨」这类短名硬拗成别的卡。无法确定时原样返回归一化文本。
    """
    _ensure_loaded()
    key = _normalize(text)
    if not key or key in _ALIAS:
        return key
    close = difflib.get_close_matches(key, _KNOWN, n=2, cutoff=0.75)
    if len(close) == 1:
        return close[0]
    if len(close) == 2:
        best = difflib.SequenceMatcher(None, key, close[0]).ratio()
        second = difflib.SequenceMatcher(None, key, close[1]).ratio()
        if best - second >= 0.08:
            return close[0]
    return key


def names_related(configured, recognized, allow_containment=True):
    """配置卡名与画面识别卡名是否指同一张卡（别名组 + 纠错兜底）。

    调用方应先自己做直接包含匹配；本函数只负责「包含失败后」的兜底：
    1) 两者在同一个槽位家族（如 锁定目标 ↔ 捕捉目标）；
    2) 把识别名纠错成词库卡名后再看是否与配置名互相包含。
    ``allow_containment=False`` 供冥想这类自带编辑距离防误配的场景使用，
    此时不再放宽普通包含，只按别名家族与纠错结果判定。
    """
    _ensure_loaded()
    a = _normalize(configured)
    b = _normalize(recognized)
    if not a or not b:
        return False
    if allow_containment and (a in b or b in a):
        return True
    group_a = _ALIAS.get(a)
    if group_a and b in group_a:
        return True
    group_b = _ALIAS.get(b)
    if group_a and group_b and (group_a & group_b):
        return True
    fixed = correct_name(b)
    if fixed != b:
        return a in fixed or fixed in a
    return False
