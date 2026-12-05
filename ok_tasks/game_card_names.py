"""gamekee 卡名 -> 游戏内卡名：按效果对齐，以游戏文本为准。

背景（2026-11-23 用户实测）：攻略里写「光荣的抵抗」，游戏卡面实际叫
「坚守荣光」；内置阵容预设把 wiki 名直接写进「卡牌奖励优先级」，奖励页
OCR 出游戏名后互不包含，自动识别选不中。随包 ``gk_runtime_data.json``
的 ``cards[gid].entries`` 是解码游戏资源时建立的「wiki 卡 -> 游戏条目
（官方名/效果/费用）」映射；本模块用它把 wiki 名换回游戏内名。

规则：
* ``entry_id`` 命中时直接用该条目（最精确）；
* 只有一个条目时直接用它；
* 一个 gid 有多个条目时，用 wiki 卡效果与条目效果做相似度匹配，
  取最接近的一条（避免同名卡的不同变体取错）；
* 官方名只是 wiki 名加括号变体/数字后缀（破碎（屠戮）、月影1）视为
  同一张卡，不改写名字，避免把基础名硬换成变体名；
* 匹配不可靠时返回 None，调用方保留原样，绝不瞎改。

纯标准库、无网络、无 Qt，可离线仿真。
"""
from __future__ import annotations

import difflib
import json
import re
import unicodedata
from pathlib import Path

_FOLDER = Path(__file__).resolve().parent
_CACHE = None
_CANON = None
_MIN_SCORE = 0.34


def _read_json(name):
    try:
        return json.loads((_FOLDER / name).read_text(encoding="utf-8"))
    except Exception:
        return {}


def _norm(text):
    """与 card_browser._card_key / card_name_db 一致的轻量归一。"""
    value = unicodedata.normalize("NFKC", str(text or ""))
    return re.sub(r"[\s\W_]+", "", value).lower()


def _family(text):
    """去掉括号说明后的归一名字：破碎（屠戮）-> 破碎、明灭剑(守护) -> 明灭剑。"""
    value = re.sub(r"[（(][^）)]*[）)]", "", str(text or ""))
    return _norm(value)


def _score(a, b):
    a, b = _norm(a), _norm(b)
    if not a or not b:
        return 0.0
    if a == b:
        return 1.0
    if a in b or b in a:
        return 0.98
    return difflib.SequenceMatcher(None, a, b).ratio()


def _load():
    global _CACHE
    if _CACHE is None:
        runtime = _read_json("gk_runtime_data.json")
        gk = _read_json("gk_cards.json")
        cards = runtime.get("cards") if isinstance(runtime, dict) else {}
        cards = cards if isinstance(cards, dict) else {}
        gk_cards = gk.get("cards") if isinstance(gk, dict) else []
        gk_by_id, gk_by_name = {}, {}
        for item in gk_cards or []:
            if not isinstance(item, dict):
                continue
            gid = str(item.get("id") or "").strip()
            name = str(item.get("name") or "").strip()
            if gid:
                gk_by_id[gid] = item
            if name:
                gk_by_name.setdefault(_norm(name), item)
        _CACHE = (cards, gk_by_id, gk_by_name)
    return _CACHE


def _find_gid(gid, name, cards, gk_by_id, gk_by_name):
    gid = str(gid or "").strip()
    if gid and gid in cards:
        return gid
    key = _norm(name)
    if key:
        rec = gk_by_name.get(key)
        if rec and str(rec.get("id") or "") in cards:
            return str(rec.get("id"))
        for card_id, item in cards.items():
            if _norm(item.get("name")) == key:
                return str(card_id)
    return ""


def _same_family(a, b):
    fa, fb = _family(a), _family(b)
    return bool(fa and fb and (fa == fb or fa in fb or fb in fa))


def resolve(gid="", name="", effect="", desc="", entry_id=""):
    """返回 ``{gid, entry_id, name, wiki_name, desc, cost, score, changed}``。

    ``changed`` 表示官方名确实与 wiki 名不同（不是括号变体/数字后缀），
    调用方据此决定是否替换配置/展示里的名字。
    """
    cards, gk_by_id, gk_by_name = _load()
    found = _find_gid(gid, name, cards, gk_by_id, gk_by_name)
    if not found:
        return None
    rec = cards[found]
    entries = rec.get("entries") if isinstance(rec.get("entries"), dict) else {}
    if not entries:
        return None
    wiki = str(rec.get("name") or name or "").strip()
    eid = str(entry_id or "").strip()
    score = 1.0
    if eid in entries:
        chosen = eid
    elif len(entries) == 1:
        chosen = next(iter(entries))
    else:
        text = str(effect or desc or "").strip()
        if not text:
            gk_rec = gk_by_id.get(found) or gk_by_name.get(_norm(name)) or {}
            text = str(gk_rec.get("effect") or "").strip()
        if not text:
            names = [str(e.get("name") or "").strip() for e in entries.values()
                     if isinstance(e, dict) and str(e.get("name") or "").strip()]
            if not names or not all(_same_family(n, names[0]) for n in names):
                return None
            chosen = next(iter(entries))
        else:
            scored = []
            for key, ent in entries.items():
                if not isinstance(ent, dict):
                    continue
                basis = str(ent.get("desc") or "").strip()
                if not basis:
                    basis = str(ent.get("name") or "").strip()
                scored.append((_score(text, basis), key))
            if not scored:
                return None
            scored.sort(key=lambda x: (-x[0], x[1]))
            score, chosen = scored[0]
            if score < _MIN_SCORE:
                return None
    ent = entries.get(chosen)
    if not isinstance(ent, dict):
        return None
    official = str(ent.get("name") or "").strip()
    if not official:
        return None
    return {
        "gid": found,
        "entry_id": chosen,
        "name": official,
        "wiki_name": wiki,
        "desc": str(ent.get("desc") or "").strip(),
        "cost": ent.get("cost"),
        "score": round(float(score), 3),
        "changed": (not _same_family(official, wiki))
                   and _norm(official) != _norm(wiki)
                   and (not name or _norm(official) != _norm(name)),
    }


def game_name(card):
    """从预设/配置里的卡牌 dict 直接取游戏内名；解析失败返回 None。"""
    if not isinstance(card, dict):
        return None
    return resolve(gid=card.get("gid") or card.get("id"),
                   name=card.get("name"),
                   effect=card.get("effect") or "",
                   desc=card.get("desc") or "",
                   entry_id=card.get("entry_id") or "")


def canonical(text):
    """把 wiki 名或游戏名统一成游戏内名（仅真正改名的卡，括号变体不动）。

    用于「基础牌库保留/移除」这类卡名比较：内置 base_deck 里可能还写着
    wiki 名，而预设卡名已换成游戏名，比较前两边都过一遍本函数即可对齐。
    """
    global _CANON
    if _CANON is None:
        cards, _, _ = _load()
        mapping = {}
        for item in cards.values():
            wiki = str(item.get("name") or "").strip()
            entries = item.get("entries") or {}
            for ent in entries.values():
                if not isinstance(ent, dict):
                    continue
                official = str(ent.get("name") or "").strip()
                if (not official or _same_family(official, wiki)
                        or _norm(official) == _norm(wiki)):
                    continue
                mapping[_norm(wiki)] = official
                mapping[_norm(official)] = official
        _CANON = mapping
    name = str(text or "").strip()
    return _CANON.get(_norm(name), name)


# 补丁120：游戏文件（gameres 解包 card@name@TSV）优先的卡名精确映射。
# 按 gid 定位，避免「思想碎片」两个不同 gid 对应不同游戏名（执念残块/执念碎片）
# 被一张名字表压成同一个值。只收库里能对上 gid、且确实与库名不同的条目；
# 「未知：xxx」是解包残缺占位，不纳入。
# 用户 2026-12-02 口径：游戏文件优先，网站（gamekee/wiki）先不用。
_GID_GAME_NAMES = {
    "c_1049_cre13": "三条「0」",
    "c_1049_cre14": "三条「1」",
    "c_1049_cre17": "任务：三条「0」",
    "c_1049_cre18": "任务：三条「1」",
    "card_ab_00030": "执念残块",
    "card_ab_00031": "执念碎片",
    "card_ab_00032": "执念",
    "card_ab_00034": "执念余烬",
    "card_arena_00007": "审判",
    "card_ds02_00003": "遗忘墓地",
    "card_ds02_assualt_00003": "变异：遗忘墓地",
    "card_mon_assualt_00001": "协调：虚无吞噬者",
    "card_mon_assualt_00003": "绽放：忧郁的契父",
    "card_mon_assualt_00004": "绽放：阴森的契母",
    "card_mon_assualt_00005": "畸变：卡瓦利机兵",
    "card_mon_assualt_00006": "畸变：主宰者",
    "card_mon_assualt_00007": "绽放：毁灭者",
    "card_mon_assualt_00008": "绽放：光束射手",
    "card_mon_assualt_00009": "协调：翅翼人面兽",
    "card_mon_assualt_00010": "协调：狼群韦恩",
    "card_mon_assualt_00011": "绽放：暗影之爪",
    "card_mon_assualt_00012": "协调：受难使徒",
    "card_mon_assualt_00013": "绽放：恶灵火蜥蜴",
    "card_mon_assualt_00014": "协调：精灵凤凰",
    "card_mon_assualt_00015": "协调：精灵凯福克斯",
    "card_mon_assualt_00017": "绽放：深渊虫",
    "card_mon_assualt_00019": "畸变：甲虫",
    "card_mon_assualt_00020": "绽放：尖兵统领",
    "card_mon_assualt_00021": "协调：七臂怪",
    "card_mon_assualt_00024": "协调：腐烂收割者",
    "card_mon_assualt_00026": "扭曲：冷酷的契父",
    "card_mon_assualt_00027": "畸变：失落吞噬者",
    "card_mon_assualt_00028": "扭曲：维因罗德",
    "card_ne_assualt_00036": "绽放：重整旗鼓",
}


def canonical_gid(gid, name):
    """按 gid 返回游戏文件名；不在精确表里的退回原 canonical(name)。

    与 canonical(text) 的区别：这张表按 gid 索引，能把「思想碎片」这类
    同名不同 gid 的卡分别映射到不同的游戏名。
    """
    official = _GID_GAME_NAMES.get(str(gid or "").strip())
    if official:
        return official
    return canonical(name)


_MEMORY_POOL = None

# 记忆卡名以**游戏内数据表**为准（不是 wiki/攻略译名）。
# 来源：游戏安装目录 gameres 解包出的卡牌名表，见工作区
# gamedb_out/卡牌名.tsv（2026-11-22 解码，README-解码说明.txt 有流程），
# 其中 card_ds05_* 就是这 10 张记忆卡（12-02 更新新增第 11 张 记忆：约定，见下）。三处差异都是「游戏 vs wiki」不一致：
#     游戏：强制   埋怨   金色   ← 局内 OCR 读出来的就是这三个
#     wiki：强迫   怨怼   金光   ← 资源数据 gk_cards.json 里的写法
# 所以 OCR 从来没有认错（全天「记忆：强制」227 次、置信度 0.975~0.982），
# 是脚本以前拿 wiki 名当规范名，才显得「一整天没认到强制」。
# 这里直接照抄游戏内名做池子，wiki 名降级别名，卡库/配置/日志/选卡四处
# 用的都是游戏里真实显示的名字。
_GAMEDB_MEMORY_CARDS = (
    ("card_ds05_a_b1_1_1", "记忆：压抑"),
    ("card_ds05_a_b2_1_1", "记忆：渴望"),
    ("card_ds05_a_b3_1_1", "记忆：王国"),
    ("card_ds05_a_b4_1_1", "记忆：金色"),
    ("card_ds05_a_b5_1_1", "记忆：埋怨"),
    ("card_ds05_a_b6_1_1", "记忆：女子"),
    ("card_ds05_a_b7_1_1", "记忆：贪婪"),
    ("card_ds05_a_b8_1_1", "记忆：万花筒"),
    ("card_ds05_b_c1_1_1", "记忆：丧失"),
    ("card_ds05_b_c2_1_1", "记忆：强制"),
    # 补丁116（2026-12-02）：游戏更新新增第 11 张记忆卡。
    # 从 12-02 gameres text_zhs 表读到 card@name@card_ds05_b_c3_1_1 = 记忆：约定
    # （旧 11-22 解码只有 b_c1/b_c2，本次更新补上 b_c3）。
    ("card_ds05_b_c3_1_1", "记忆：约定"),
)

# 记忆卡同族别名：游戏内名 -> 资源数据（wiki）里的写法。
# 这些卡在 gk_cards.json 里叫另一个名字，旧配置也可能是 wiki 名，
# 既要能对齐成同一张卡，又不能把两边当成两张。
_MEMORY_ALIASES = {
    "记忆：强制": ("记忆：强迫",),
    "记忆：埋怨": ("记忆：怨怼",),
    "记忆：金色": ("记忆：金光",),
}


def gamedb_memory_cards():
    """游戏内记忆卡的 (gid, 游戏内名)，照 gamedb 表顺序（12-02 起 11 张）。"""
    return list(_GAMEDB_MEMORY_CARDS)


def memory_card_aliases():
    """记忆卡规范名（卡面写法）-> 同族别名（资源数据/wiki 写法）。"""
    return {k: tuple(v) for k, v in _MEMORY_ALIASES.items()}


def memory_card_display_name(name):
    """资源数据名 / 旧配置名 → 游戏卡面名；没有别名关系的原样返回。

    例：资料写「记忆：强迫」，卡面写「记忆：强制」→ 返回「记忆：强制」。
    反向（已经是卡面名）也稳定返回卡面名，方便两边都过一遍再比较。
    """
    text = str(name or "").strip()
    key = _norm(text)
    if not key:
        return text
    for canon, variants in _MEMORY_ALIASES.items():
        if key == _norm(canon):
            return canon
        for variant in variants:
            if key == _norm(variant):
                return canon
    return text


def memory_card_names():
    """游戏内记忆卡名池（**游戏内名**，共 11 张，直接取自 gamedb 表）。

    池子不再从 gk_cards.json 的 wiki 名推算——那张表叫「强迫/怨怼/金光」，
    和局内 OCR 读到的「强制/埋怨/金色」对不上，正是 2026-11-24 全天选不中卡的
    根因。现在池子就是游戏里真实显示的 10 个名字，OCR 读对了就能直接命中。
    """
    global _MEMORY_POOL
    if _MEMORY_POOL is None:
        _MEMORY_POOL = [name for _, name in _GAMEDB_MEMORY_CARDS]
    return _MEMORY_POOL


def _lcs_ratio(a, b):
    """最长公共子序列长度 / a 的长度（0~1）。"""
    if not a:
        return 0.0
    m, n = len(a), len(b)
    prev = [0] * (n + 1)
    for i in range(1, m + 1):
        curr = [0] * (n + 1)
        ch = a[i - 1]
        for j in range(1, n + 1):
            curr[j] = prev[j - 1] + 1 if ch == b[j - 1] else max(prev[j], curr[j - 1])
        prev = curr
    return prev[n] / m


def align_to_pool(text, pool=None, min_score=0.72, margin=0.08):
    """把卡名对齐回池子里的规范名；对不上（或并列）返回 ""。

    池子是游戏内 11 张记忆卡名（见 _GAMEDB_MEMORY_CARDS）。OCR 读到的
    「强制/埋怨/金色」本来就是游戏内名，直接 1.0 命中；wiki 写法
    「强迫/怨怼/金光」由 _MEMORY_ALIASES 也按 1.0 命中，旧配置不用改。
    剩下真正读偏的情况（少一个字、形近字）交给相似度：
    归一后完全相同 = 1.0；互相包含 = 0.98；否则 LCS / 目标名长度。
    要求最高分 ≥ min_score 且领先第二名 ≥ margin——池子里「压抑/贪婪/渴望」
    这类同长度名字只差一个字，不设领先度就会互相抢。
    """
    key = _norm(text)
    if not key:
        return ""
    names = pool if pool is not None else memory_card_names()
    scored = []
    for name in names:
        variants = (name,) + tuple(_MEMORY_ALIASES.get(name) or ())
        score = 0.0
        for variant in variants:
            target = _norm(variant)
            if not target:
                continue
            if target == key:
                best = 1.0
            elif target in key or key in target:
                best = 0.98
            else:
                best = _lcs_ratio(target, key)
            if best > score:
                score = best
        scored.append((score, name))
    if not scored:
        return ""
    scored.sort(key=lambda item: -item[0])
    best_score, best_name = scored[0]
    if best_score == 1.0:
        return best_name
    if best_score < min_score:
        return ""
    if len(scored) > 1 and best_score - scored[1][0] < margin:
        return ""
    return best_name


def aliases():
    """wiki 名 <-> 游戏内名的别名组，供 card_name_db 兼容旧配置。"""
    cards, _, _ = _load()
    groups = []
    for item in cards.values():
        wiki = str(item.get("name") or "").strip()
        entries = item.get("entries") or {}
        names = [str(e.get("name") or "").strip() for e in entries.values()
                 if isinstance(e, dict) and str(e.get("name") or "").strip()]
        if not wiki or not names:
            continue
        group = [wiki]
        for n in names:
            if n not in group:
                group.append(n)
        if len(group) > 1:
            groups.append(group)
    return groups
