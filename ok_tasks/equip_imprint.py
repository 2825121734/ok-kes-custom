# -*- coding: utf-8 -*-
"""装备赛季刻印识别与选择决策（纯逻辑层，可离线仿真）。

游戏内装备详情里，刻印是「紫色圆形图标 + 一行文字」，位于基础效果下方。
这行文字也是普通文本，OCR 会一起识别出来，因此本模块不新增任何 OCR 区域：
只把「待安装装备 / 当前装备」的描述文本做归一化后，与用户配置的
「刻印效果优先级」里的刻印效果做模糊匹配。

关键点：gamekee / wiki 的刻印措辞与游戏内是同义词差异
（墓地↔坟墓、己方↔友军、伤害总量提升↔伤害量增加、条件句措辞不同），
但「时/，之后的结果片段（含数值）」高度一致。故以归一化后的
「结果片段 signature」为主匹配键，条件句差异自动规避。

决策语义（严格贴合用户描述「有刻印优先刻印，没刻印靠装备」）：
  · 配置为空 → 返回 None（装备选择完全走原逻辑，默认零影响）
  · 待安装装备没识别到刻印 → 返回 None（交回原装备名/品质逻辑）
  · 待安装装备命中刻印 → 优先安装；仅当「当前装备」已有更高优先级
    刻印时才否决（对应「只有刻印才会覆盖刻印」）
"""
from __future__ import annotations

import json
import os
import re
import unicodedata

_CATALOG_PATH = os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "imprint_catalog.json"
)

# 同义词（先长后短）。作用在去标点前，聚焦「结果句」常见的措辞差异。
_SYNONYMS = (
    ("伤害总量提升", "伤害量增加"),
    ("数量大于等于", "有"),
    ("大于等于", "以上"),
    ("墓地", "坟墓"),
    ("己方", "友军"),
    ("机率", "几率"),
    ("増加", "增加"),
    ("提升", "增加"),
    ("時", "时"),
    ("張", "张"),
    ("％", "%"),
    ("，", ","),
)

# 只保留：中文 / 数字 / 字母 / + / %。其余（标点、空白、括号、全角符号）全部去掉。
_KEEP = re.compile(r"[^0-9A-Za-z\u4e00-\u9fff+%]+")
# 效果句尾部的可省略修饰，OCR 可能漏读括号内容
_TAIL_MOD = re.compile(r"(不可叠加|最多\d+%|每回合\d+次|每场战斗\d+次|各效果每回合\d+次)+$")
# 条件句分隔符：取最后一个分隔之后的结果片段
_CLAUSE_SPLIT = re.compile(r"[时，,；;。]")


def normalize(text):
    """把一段 OCR / 刻印文本归一化成可比较的稳定形式。"""
    if not text:
        return ""
    t = unicodedata.normalize("NFKC", str(text)).lower()
    for a, b in _SYNONYMS:
        t = t.replace(a, b)
    t = t.replace("的", "")  # 「友军的」↔「友军」；效果句里「的」无实义
    return _KEEP.sub("", t)


def effect_signature(effect):
    """取刻印效果「条件句之后」的结果片段并归一化。

    例如「坟墓有15张以上的卡牌时,自身攻击卡牌暴击伤害+15%（不可叠加）」
      -> 「自身攻击卡牌暴击伤害+15%不可叠加」
    条件从句（措辞差异最大）被自动切掉，只留稳定的效果句。
    """
    raw = str(effect or "")
    parts = _CLAUSE_SPLIT.split(raw)
    tail = parts[-1].strip() if parts else raw
    if not tail:
        tail = raw
    return normalize(tail)


def make_variants(effect):
    """为一条刻印预计算匹配键，供运行时快速比对。"""
    sig = effect_signature(effect)
    core = _TAIL_MOD.sub("", sig)  # 去掉可省略的尾部修饰
    norm = normalize(effect)
    numbers = sorted(set(re.findall(r"\d+%|\d+张|\d+", norm)))
    variants = []
    for v in (sig, core):
        if len(v) >= 3 and v not in variants:
            variants.append(v)
    return {
        "norm": norm,
        "signature": sig,
        "core": core,
        "numbers": numbers,
        "variants": variants,
    }


def _hit(text_norm, entry):
    """一段归一化 OCR 文本是否命中某条刻印。"""
    for v in entry.get("variants") or []:
        if v and v in text_norm:
            return True
    # 数字指纹兜底：所有数值都出现，且有中文锚点片段重叠
    nums = entry.get("numbers") or []
    if nums and all(n in text_norm for n in nums):
        zh = re.findall(r"[\u4e00-\u9fff]{3,}", entry.get("core") or "")
        if any(z[:3] in text_norm for z in zh):
            return True
    return False


def load_catalog(path=None):
    """返回 {effect文本: entry} 的反查表 + 原始条目列表。目录损坏时返回空。"""
    try:
        with open(path or _CATALOG_PATH, encoding="utf-8") as fh:
            data = json.load(fh)
    except Exception:
        return {}, []
    items = data.get("imprints") or {}
    by_effect = {}
    entries = []
    for key, entry in items.items():
        if not isinstance(entry, dict):
            continue
        entries.append(entry)
        eff = str(entry.get("effect") or "").strip()
        if eff:
            by_effect.setdefault(eff, entry)
    return by_effect, entries


def _entry_for(effect, by_effect):
    """把用户配置里的一条 effect 文本映射到目录条目；找不到就即时生成变体。"""
    entry = by_effect.get(str(effect or "").strip())
    if entry is None:
        entry = {"effect": str(effect or ""), **make_variants(effect)}
    return entry


def match_imprint(text, priority_effects, by_effect=None):
    """在一段 OCR 文本里找出命中的优先刻印。

    返回 [(rank, effect, entry), ...]，rank 是在 priority_effects 中的索引
    （越小越优先），按 rank 升序。没命中返回 []。
    """
    if by_effect is None:
        by_effect, _ = load_catalog()
    tn = normalize(text)
    if not tn:
        return []
    hits = []
    for rank, eff in enumerate(priority_effects or []):
        entry = _entry_for(eff, by_effect)
        if _hit(tn, entry):
            hits.append((rank, eff, entry))
    return hits


def decide_by_imprint(new_text, cur_text, priority_effects, by_effect=None):
    """刻印决策主入口。

    返回 (should_install: bool, reason: str)，或 None 表示「交回原装备逻辑」。
    配置为空 / 待安装装备没识别到刻印 时一律返回 None —— 默认零影响。
    """
    if not priority_effects:
        return None
    if by_effect is None:
        by_effect, _ = load_catalog()
    new_hits = match_imprint(new_text, priority_effects, by_effect)
    if not new_hits:
        return None  # 没刻印 → 完全靠装备名/品质
    new_rank = new_hits[0][0]
    cur_hits = match_imprint(cur_text, priority_effects, by_effect)
    if cur_hits and cur_hits[0][0] < new_rank:
        # 当前装备位已有更高优先级刻印：装新装备会用较差刻印覆盖它
        return (False, "当前刻印优先级更高，避免覆盖")
    return (True, "命中刻印优先级#%d" % (new_rank + 1))
