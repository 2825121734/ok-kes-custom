"""卡牌图鉴：在脚本里直接查看随包卡牌目录（deck_code_catalog.json）。

只读模块。所有函数都不修改配置、不访问网络：

* ``load_cards()``     读取目录，返回按角色/类型整理好的卡片列表
* ``filter_cards()``   纯函数过滤（关键词 / 角色 / 类型），便于离线仿真
* ``make_card_browser_callback(task)``  「配置操作」按钮回调，弹对话框

界面库缺失或目录损坏时，只在日志里提示，绝不影响挂机主流程。
"""

from __future__ import annotations

import json
import os
import re

import game_card_names

_CATALOG_PATH = os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "deck_code_catalog.json"
)
_NAMES_PATH = os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "deck_code_names.json"
)
_IMAGE_URLS_PATH = os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "card_image_urls.json"
)
_EQUIPMENT_PATH = os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "equipment_catalog.json"
)
_REINFORCE_PATH = os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "reinforce_catalog.json"
)
# 统一刻印库：gamekee 212 条 + wiki 54 条合并去重（含归一化匹配变体）。
_IMPRINT_PATH = os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "imprint_catalog.json"
)
# gamekee(czn) 图鉴数据：干员立绘 / 卡牌图与卡名（只读缓存，随包发布）。
_GK_OPERATORS_PATH = os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "gk_operators.json"
)
_GK_CARDS_PATH = os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "gk_cards.json"
)

# 目录里少数类型是游戏内部枚举名，展示时换成中文。
_TYPE_ZH = {
    "CARD_ATK": "攻击卡牌",
    "CARD_SKILL": "技能卡牌",
    "CARD_POWER": "能力卡牌",
}

_GENERIC_CHAR = "通用"

# wiki 的装备模块把词条写进名字里（如「协调：黑曜石剑」「绽放：黑曜石剑」），
# 但游戏内显示和配置里填的都是纯名字「黑曜石剑」。只拆这几个已知词条前缀，
# 避免把「命令：108号」这类名字本身的冒号误当成前缀删掉。
_EQUIP_PREFIXES = ("协调", "变异", "畸变", "绽放")


def _split_equip_name(raw):
    """返回 (词条前缀, 游戏内纯名字)；没有已知前缀时前缀为空。"""
    name = str(raw or "").strip()
    for prefix in _EQUIP_PREFIXES:
        for sep in ("：", ":"):
            head = prefix + sep
            if name.startswith(head):
                return prefix, name[len(head):].strip()
    return "", name


def _char_of(card_id, characters):
    """从槽位 ID 反推角色名：c_1005_uni1 → 席琳娜；card_ab_* → 通用。"""
    match = re.match(r"c_(\d+)_", str(card_id or ""))
    if not match:
        return _GENERIC_CHAR
    char_id = match.group(1)
    return characters.get(char_id) or "角色%s" % char_id


def _load_extra_names(characters):
    """目录未收录的角色（如 30136）用截图补名表补几条，至少能查到卡名。

    这些条目没有槽位 ID 和效果文本，类型标为「补名卡牌」，避免与真实数据混淆。
    """
    if not os.path.exists(_NAMES_PATH):
        return []
    try:
        with open(_NAMES_PATH, encoding="utf-8") as handle:
            data = json.load(handle)
    except Exception:
        return []
    rows = []
    for char_id, info in (data.get("characters") or {}).items():
        if not isinstance(info, dict):
            continue
        char_name = characters.get(str(char_id)) or "角色%s" % char_id
        names = []
        names.extend((info.get("slot_hints") or {}).values())
        for key in ("card_names", "memory_cards", "unique_names"):
            names.extend(info.get(key) or [])
        seen = set()
        for raw in names:
            name = str(raw or "").strip()
            if not name or name in seen:
                continue
            seen.add(name)
            official = game_card_names.canonical(name) or name
            rows.append(
                {
                    "id": "",
                    "name": official,
                    "alias": name if name != official else "",
                    "effect": "",
                    "type": "补名卡牌",
                    "cost": "",
                    "char": char_name,
                    "image": "",
                }
            )
    return _correct_rows(rows)


def load_cards(path=None):
    """读取卡牌目录，返回 dict 列表；读不到时返回空列表。"""
    path = path or _CATALOG_PATH
    with open(path, encoding="utf-8") as handle:
        data = json.load(handle)
    cards = data.get("cards") or {}
    characters = {str(k): str(v) for k, v in (data.get("characters") or {}).items()}
    image_urls = load_image_urls()
    gk_images = load_gk_card_images()  # gamekee 卡图兜底
    gk_effects = load_gk_card_effects()  # gamekee 效果兜底（补名卡等）
    rows = []
    for card_id, item in cards.items():
        if not isinstance(item, dict):
            continue
        raw = str(item.get("name") or "").strip()
        if not raw:
            continue
        # 补丁77：目录里个别卡名还是 wiki 写法（如「审判」游戏内叫「裁决」），
        # 显示/写进配置一律用游戏内名，原写法存 alias 供搜索与旧配置反查。
        # 补丁120：优先按 gid 取游戏文件（gameres 解包）里的名字——用户 12-02
        # 口径「游戏文件优先」；同名不同 gid 的卡（思想碎片→执念残块/执念碎片）
        # 也能分别对齐。图片/效果索引继续用 raw，不受改名影响。
        name = game_card_names.canonical_gid(str(card_id), raw) or raw
        # 补丁120：gid 映射覆盖 canonical 后（如「裁决」->游戏文件「审判」），
        # 把被覆盖掉的旧 canonical 名也并进 alias，确保旧配置/搜索仍可反查。
        alias_names = []
        if raw != name:
            alias_names.append(raw)
        old_canon = game_card_names.canonical(raw) or raw
        if old_canon != name and old_canon not in alias_names:
            alias_names.append(old_canon)
        alias = "／".join(alias_names)
        raw_type = str(item.get("type") or "").strip()
        rows.append(
            {
                "id": str(card_id),
                "name": name,
                "alias": alias,
                "effect": _fix_effect_terms(str(item.get("effect") or "").strip()),
                "type": _TYPE_ZH.get(raw_type, raw_type) or "未分类",
                "cost": str(item.get("cost") or "").strip(),
                "char": _char_of(card_id, characters),
                "image": (image_urls.get(str(card_id), "")
                          or gk_images.get(_card_key(raw), "")
                          or gk_images.get(_card_key(name), "")),
            }
        )
    known = {r["name"] for r in rows}
    rows.extend(r for r in _load_extra_names(characters) if r["name"] not in known)
    for row in rows:
        row.setdefault("image", "")
        row.setdefault("alias", "")
        if not row["effect"]:
            row["effect"] = (gk_effects.get(_card_key(row["name"]), "")
                             or gk_effects.get(_card_key(row["alias"] or ""), ""))
    rows.sort(key=lambda r: (r["char"] == _GENERIC_CHAR, r["char"], r["type"], r["name"]))
    return _correct_rows(rows)


def _load_json_file(path):
    try:
        with open(path, encoding="utf-8") as handle:
            return json.load(handle)
    except Exception:
        return {}


def load_operators():
    """干员库（gamekee 角色图鉴）：[{id,name,image,content_id}]，带立绘。"""
    data = _load_json_file(_GK_OPERATORS_PATH)
    rows = []
    for item in data.get("operators") or []:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name") or "").strip()
        if not name:
            continue
        rows.append({
            "id": str(item.get("id") or ""),
            "name": name,
            "image": str(item.get("image") or "").strip(),
            "content_id": str(item.get("content_id") or ""),
            # 2026-11-22：主名换成游戏内官方名，wiki 旧译名与常见写法放这里，
            # 旧配置（写着 wiki 名）和新配置（写着官方名）都能对上同一条目。
            "game_id": str(item.get("game_id") or ""),
            "aliases": [str(x).strip() for x in (item.get("aliases") or [])
                        if str(x).strip()],
        })
    rows.sort(key=lambda r: r["name"])
    return _correct_rows(rows)


def load_gk_card_images():
    """gamekee 卡牌图鉴 -> {归一化卡名: 卡图URL}，用于给卡牌库补图。"""
    data = _load_json_file(_GK_CARDS_PATH)
    result = {}
    for item in data.get("cards") or []:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name") or "").strip()
        image = str(item.get("image") or "").strip()
        if not name or not image:
            continue
        # 去掉 (闪光)Lv.N / Lv.N 后缀，按基础卡名建索引。
        base = re.sub(r"[（(]闪光[)）]?Lv\.\d+|Lv\.\d+", "", name).strip()
        for key in (name, base):
            if key:
                result.setdefault(_card_key(key), image)
    return result


def load_gk_card_effects():
    """gamekee 卡牌详情 -> {归一化卡名: 效果全文}，给目录里缺效果的卡兜底。"""
    data = _load_json_file(_GK_CARDS_PATH)
    result = {}
    for item in data.get("cards") or []:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name") or "").strip()
        effect = _fix_effect_terms(str(item.get("effect") or "").strip())
        if not name or not effect:
            continue
        base = re.sub(r"[（(]闪光[)）]?Lv\.\d+|Lv\.\d+", "", name).strip()
        for key in (name, base):
            if key:
                result.setdefault(_card_key(key), effect)
    return result


_CORRECTION_FIELDS = ("name", "effect", "char", "label")


def _correct_rows(rows):
    """把本地文本修正表（configs/文本修正.txt）应用到图鉴条目。"""
    try:
        from text_corrections import apply_corrections_plain
    except Exception:
        return rows
    for row in rows:
        if not isinstance(row, dict):
            continue
        for field in _CORRECTION_FIELDS:
            value = row.get(field)
            if isinstance(value, str) and value:
                fixed = apply_corrections_plain(value)
                if fixed != value:
                    row[field] = fixed
    return rows


def _card_key(text):
    """卡名归一：去空白标点、NFKC、小写，便于跨数据源对齐。"""
    import unicodedata
    value = unicodedata.normalize("NFKC", str(text or ""))
    return re.sub(r"[\s\W_]+", "", value).lower()


def _fix_effect_terms(text):
    """效果文本术语归一（补丁46）：游戏内统一叫「己方」，
    gamekee wiki 部分卡牌误写作「友军」（用户 2026-11-21 确认
    所有记忆卡/卡牌效果里都是己方、没有友军）。仅影响展示文本；
    效果匹配不受影响（equip_imprint 本就把 己方↔友军 当同义词）。"""
    return str(text or "").replace("友军", "己方")


# 旧 deck 角色名 -> gamekee 图鉴标准名（只用于补立绘，不改配置里的名字）。
_CHAR_IMAGE_ALIAS = {
    "奥尔嘉": "奥尔加",
    "希尔德": "希露德",
    "玛莉贝尔": "玛丽贝尔",
    "罗斯薇瑟": "罗丝薇瑟",
    "艾拉贝拉": "阿拉贝拉",
    "菲": "绯",
    "阿尼卡": "安妮卡",
}


def load_characters(path=None):
    """角色库：以 gamekee 干员立绘为主，deck 目录 characters 表补缺。

    返回 [{id,name,meta,image}]；旧角色名按别名表复用同名角色的立绘，
    实在没有立绘的角色仍保留（meta 标角色ID）。
    """
    gk = load_operators()
    image_by_key = {_card_key(op["name"]): op["image"] for op in gk}

    path = path or _CATALOG_PATH
    data = _load_json_file(path)
    # 旧 deck 角色表：名字 -> 旧角色ID（保留兼容，让按旧ID搜索仍可用）
    old_id_by_name = {}
    for char_id, name in (data.get("characters") or {}).items():
        name = str(name or "").strip()
        if name:
            old_id_by_name[_card_key(name)] = str(char_id)

    rows = []
    seen = set()
    for op in gk:
        key = _card_key(op["name"])
        # 主名已是游戏内官方名，旧 deck 角色表里存的是 wiki 名，
        # 所以名字对不上时再用别名反查旧角色 ID（有则沿用，保持 ID 稳定）。
        old_id = old_id_by_name.get(key, "")
        if not old_id:
            for alias in op.get("aliases") or []:
                old_id = old_id_by_name.get(_card_key(alias), "")
                if old_id:
                    break
        rows.append({
            "id": old_id or op["id"], "name": op["name"],
            "meta": "角色ID %s" % (old_id or op["id"]),
            "image": op["image"],
            "aliases": list(op.get("aliases") or []),
        })
        seen.add(key)
        for alias in op.get("aliases") or []:
            seen.add(_card_key(alias))
    for char_id, name in (data.get("characters") or {}).items():
        name = str(name or "").strip()
        if not name or _card_key(name) in seen:
            continue
        image = image_by_key.get(_card_key(name), "")
        if not image:
            image = image_by_key.get(
                _card_key(_CHAR_IMAGE_ALIAS.get(name, "")), "")
        rows.append({
            "id": str(char_id), "name": name,
            "meta": "角色ID %s" % char_id, "image": image,
        })
        seen.add(_card_key(name))
    rows.sort(key=lambda r: (not r["image"], r["name"]))
    return _correct_rows(rows)


def filter_characters(characters, query=""):
    """角色过滤：关键词全部命中（名字/别名/角色 ID），名字命中排最前。"""
    terms = [t for t in re.split(r"\s+", str(query or "").strip()) if t]
    named = []
    other = []
    for row in characters:
        if not terms:
            other.append(row)
            continue
        aliases = " ".join(row.get("aliases") or [])
        haystack = "\n".join((row["name"], aliases, row["id"]))
        if not all(t in haystack for t in terms):
            continue
        if all(t in row["name"] for t in terms):
            named.append(row)
        else:
            other.append(row)
    return named + other


def load_image_urls():
    """卡图 URL 表：card_id -> 300px 缩略图直链；缺失时返回空 dict。"""
    try:
        with open(_IMAGE_URLS_PATH, encoding="utf-8") as handle:
            data = json.load(handle)
        return {str(k): str(v) for k, v in (data.get("urls") or {}).items()}
    except Exception:
        return {}


def load_equipment():
    """装备库：返回 dict 列表；缺失或损坏时返回空列表。"""
    try:
        with open(_EQUIPMENT_PATH, encoding="utf-8") as handle:
            data = json.load(handle)
    except Exception:
        return []
    rows = []
    for eq_id, item in (data.get("equipment") or {}).items():
        if not isinstance(item, dict):
            continue
        category, name = _split_equip_name(item.get("name"))
        if not name:
            continue
        # 2026-11-22：名字/效果已按游戏本体数据校正，wiki 旧名转存 wiki_name
        # （旧名仍可搜索，也能让写着旧名的配置反查到同一条目）。
        wiki_name = _split_equip_name(item.get("wiki_name"))[1]
        rows.append(
            {
                "id": str(eq_id),
                "name": name,
                "category": category,
                "aliases": [wiki_name] if wiki_name and wiki_name != name else [],
                "rarity": str(item.get("rarity") or "").strip(),
                "type": str(item.get("type") or "").strip(),
                "effect": _fix_effect_terms(str(item.get("effect") or "").strip()),
                "wiki_effect": _fix_effect_terms(
                    str(item.get("wiki_effect") or "").strip()
                ),
                "area": str(item.get("area") or "").strip(),
                "season": str(item.get("season") or "").strip(),
                "source": str(item.get("source") or "").strip(),
                "image": str(item.get("image") or "").strip(),
            }
        )
    # 品质高的排前面，其次按类型、名字。神话是游戏本体的最高品质（2026-11-22
    # 从 gameres 解出），排在独特之后、传说之前。
    rarity_order = {"独特": 0, "神话": 1, "传说": 2, "稀有": 3, "普通": 4}
    rows.sort(
        key=lambda r: (
            rarity_order.get(r["rarity"], 9),
            r["type"],
            r["name"],
        )
    )
    return _correct_rows(rows)


def load_reinforces():
    """赛季强化词条库（竞技场 / 光之刻印 / 暗之刻印）；缺失或损坏时返回空列表。"""
    try:
        with open(_REINFORCE_PATH, encoding="utf-8") as handle:
            data = json.load(handle)
    except Exception:
        return []
    rows = []
    for entry_id, item in (data.get("reinforce") or {}).items():
        if not isinstance(item, dict):
            continue
        effect = _fix_effect_terms(str(item.get("effect") or "").strip())
        name = str(item.get("name") or entry_id).strip()
        if not name:
            continue
        rows.append({
            "id": str(entry_id),
            "name": name,
            "type": str(item.get("type") or "").strip(),
            "effect": effect,
        })
    type_order = {"暗之刻印": 0, "光之刻印": 1, "竞技场": 2}
    rows.sort(key=lambda r: (type_order.get(r["type"], 9), r["id"]))
    return _correct_rows(rows)


def filter_reinforces(reinforces, query="", type_name=""):
    """强化词条过滤：关键词全部命中（名字/类型/效果），再按类型筛选。"""
    terms = [t for t in re.split(r"\s+", str(query or "").strip()) if t]
    result = []
    for item in reinforces:
        if type_name and item["type"] != type_name:
            continue
        if terms:
            haystack = "\n".join((item["name"], item["type"], item["effect"]))
            if not all(term in haystack for term in terms):
                continue
        result.append(item)
    return result


def load_imprints():
    """统一刻印库（gamekee 光/暗刻印/神之锤/重铸 + wiki 赛季强化，去重）。

    返回 [{id,name,type,effect}]，与 load_reinforces 结构一致，可直接用于从库选。
    「刻印效果优先级」配置项从本库选，写进配置的是 effect 全文（游戏内可识别）。
    """
    try:
        with open(_IMPRINT_PATH, encoding="utf-8") as handle:
            data = json.load(handle)
    except Exception:
        return []
    rows = []
    for entry_id, item in (data.get("imprints") or {}).items():
        if not isinstance(item, dict):
            continue
        effect = _fix_effect_terms(str(item.get("effect") or "").strip())
        if not effect:
            continue
        rows.append({
            "id": str(entry_id),
            "name": str(item.get("name") or effect[:14]).strip(),
            "type": str(item.get("type") or "").strip(),
            "effect": effect,
        })
    type_order = {"暗之刻印": 0, "光之刻印": 1, "重铸": 2,
                  "神之锤-神话": 3, "神之锤-传说": 4, "神之锤-稀有": 5,
                  "竞技场": 6}
    rows.sort(key=lambda r: (type_order.get(r["type"], 9), r["id"]))
    return _correct_rows(rows)


def filter_imprints(imprints, query="", type_name=""):
    """刻印过滤：关键词全部命中（编号/类别/效果），再按类别筛选。"""
    terms = [t for t in re.split(r"\s+", str(query or "").strip()) if t]
    result = []
    for item in imprints:
        if type_name and item["type"] != type_name:
            continue
        if terms:
            haystack = "\n".join((item["id"], item["name"], item["type"],
                                  item["effect"]))
            if not all(term in haystack for term in terms):
                continue
        result.append(item)
    return result


def load_memory_cards():
    """记忆卡库（gamekee 卡牌图鉴 kind=记忆 且卡名带「记忆：」前缀）。

    2026-11-21 起不再按卡名去重：同一张记忆卡在 wiki 里有多个效果变体
    （如 4 个「记忆：强制」各带不同触发效果），全部保留展示，
    「记忆卡牌应该都是有多个效果的」即指这些变体（用户 2026-11-21 澄清）。
    kind=记忆但名字不带「记忆：」的是赛季中立卡，归 load_neutral_cards。
    """
    data = _load_json_file(_GK_CARDS_PATH)
    effects = {}
    try:
        for row in load_cards():
            effects.setdefault(_card_key(row["name"]), row["effect"])
    except Exception:
        pass
    rows = []
    for item in data.get("cards") or []:
        if not isinstance(item, dict):
            continue
        if str(item.get("kind") or "").strip() != "记忆":
            continue
        name = str(item.get("name") or "").strip()
        if not name or not name.startswith("记忆"):
            continue
        key = _card_key(name)
        # 名字用**游戏内数据表的名字**展示（gamedb 卡牌名：强制/埋怨/金色）。
        # gk_cards.json 里的 wiki 译名（强迫/怨怼/金光）留作别名，
        # 搜索框填哪个都能搜到（补丁76，用户 2026-11-24 要求直接照游戏内名）。
        display = game_card_names.memory_card_display_name(name)
        rows.append({
            "id": str(item.get("id") or ""),
            "name": display,
            "alias": name if name != display else "",
            "type": "记忆卡牌",
            "effect": (_fix_effect_terms(str(item.get("effect") or "").strip())
                       or effects.get(key, "")),
            "image": str(item.get("image") or "").strip(),
        })
    rows.sort(key=lambda r: r["name"])
    return _correct_rows(rows)


def filter_memory_cards(cards, query=""):
    """记忆卡过滤：关键词全部命中（卡名/别名/效果），卡名命中的排前面。

    别名就是 wiki 译名（如 记忆：强迫 ↔ 游戏内 记忆：强制），
    搜索框填哪一种都能命中同一张卡。
    """
    terms = [t for t in re.split(r"\s+", str(query or "").strip()) if t]
    named = []
    other = []
    for card in cards:
        if terms:
            names = card["name"] + (card.get("alias") or "")
            haystack = "\n".join((names, card["effect"]))
            if not all(term in haystack for term in terms):
                continue
            if all(term in names for term in terms):
                named.append(card)
            else:
                other.append(card)
        else:
            other.append(card)
    return named + other


def filter_equipment(equipment, query="", rarity="", type_name="", area=""):
    """装备过滤：关键词全部命中，再按品质/类型/地区筛选。名字命中排最前。"""
    terms = [t for t in re.split(r"\s+", str(query or "").strip()) if t]
    named = []
    other = []
    for item in equipment:
        if rarity and item["rarity"] != rarity:
            continue
        if type_name and item["type"] != type_name:
            continue
        if area and area not in item["area"]:
            continue
        if terms:
            # 词条前缀（协调/变异/畸变/绽放）从名字里拆出后仍参与搜索，
            # 搜「协调 黑曜石剑」也能找到，但复制出来的名字是纯游戏名。
            # wiki 旧名也进搜索域：老玩家习惯用旧译名，仍应搜得到。
            search_name = " ".join(
                x for x in (item.get("category", ""), item["name"],
                            " ".join(item.get("aliases") or [])) if x
            )
            haystack = "\n".join(
                (search_name, item["effect"], item.get("wiki_effect", ""),
                 item["type"], item["rarity"], item["area"])
            )
            if not all(term in haystack for term in terms):
                continue
            (named if all(t in search_name for t in terms) else other).append(item)
        else:
            other.append(item)
    return named + other


def filter_cards(cards, query="", char="", type_name=""):
    """按关键词（空格分隔、全部命中）、角色、类型过滤。

    卡名本身命中关键词的排在前面（其次才是效果/ID 命中的），
    这样搜「锁定目标」时先看到叫这个名字的卡，而不是效果里碰巧提到它的卡。
    """
    terms = [t for t in re.split(r"\s+", str(query or "").strip()) if t]
    named = []
    other = []
    for card in cards:
        if char and card["char"] != char:
            continue
        if type_name and card["type"] != type_name:
            continue
        if terms:
            alias = card.get("alias") or ""
            haystack = "\n".join(
                (card["name"], alias, card["effect"], card["id"], card["type"])
            )
            if not all(term in haystack for term in terms):
                continue
            if all(term in (card["name"] + alias) for term in terms):
                named.append(card)
            else:
                other.append(card)
        else:
            other.append(card)
    return named + other


def _flavor_line(card, limit=14):
    """生成「卡名：效果关键字」，与导入游戏卡组码的闪光优先级写法一致。"""
    key = re.sub(r"\s+", "", card.get("effect") or "")[:limit]
    return "%s：%s" % (card["name"], key) if key else card["name"]


# 局内通用中立卡：随包目录的类型名；赛季中立卡在 gamekee 数据里
# 归「欲望卡牌」体系（kind=记忆）但名字不带「记忆：」前缀
_NEUTRAL_CARD_TYPES = ("中立卡牌",)


def load_neutral_cards():
    """局内通用中立卡库（「卡牌奖励优先级」的从库选来源）。

    两个来源合并（用户 2026-11-21 澄清：独特卡、记忆：卡牌都不算中立牌）：
    1. 随包卡牌目录 type=中立卡牌（常驻中立卡）；
    2. gamekee 欲望卡牌体系里的赛季中立卡（最后的发狂、欲望显现：xx 等，
       kind=记忆但名字不带「记忆：」前缀）。
    按卡名去重，同名保留效果文本最长的一条。
    """
    rows = []
    seen = {}
    for row in load_cards():
        name = str(row.get("name") or "").strip()
        if row.get("type") not in _NEUTRAL_CARD_TYPES:
            continue
        if not name or name.startswith("记忆"):
            continue
        effect = str(row.get("effect") or "").strip()
        if name in seen:
            if len(effect) > len(seen[name].get("effect") or ""):
                seen[name]["effect"] = effect
            continue
        item = dict(row)
        item.setdefault("char", _GENERIC_CHAR)
        seen[name] = item
        rows.append(item)
    data = _load_json_file(_GK_CARDS_PATH)
    for item in data.get("cards") or []:
        if not isinstance(item, dict):
            continue
        if str(item.get("kind") or "").strip() != "记忆":
            continue
        name = str(item.get("name") or "").strip()
        if not name or name.startswith("记忆"):
            continue
        effect = _fix_effect_terms(str(item.get("effect") or "").strip())
        # 补丁60：wiki 名按游戏内条目对齐后再入中立库。目录里已有游戏名时
        # seen 会去重，保留目录那条（效果更全），不再出现两套卡名。
        resolved = game_card_names.resolve(name=name, effect=effect)
        if resolved and resolved.get("changed"):
            name = resolved["name"]
        else:
            # 补丁77：按效果对不上游戏条目时，再用卡名别名表的规范名兜底
            # （如 wiki「审判」在游戏内叫「裁决」），避免中立库里留两套写法。
            official = game_card_names.canonical(name)
            if official and official != name:
                name = official
        if name in seen:
            prev = seen[name]
            if len(effect) > len(prev.get("effect") or ""):
                prev["effect"] = effect
            continue
        row = {
            "id": str(item.get("id") or ""),
            "name": name,
            "effect": effect,
            "type": "中立卡牌",
            "cost": "",
            "char": _GENERIC_CHAR,
            "image": str(item.get("image") or "").strip(),
        }
        seen[name] = row
        rows.append(row)
    rows.sort(key=lambda r: r["name"])
    return _correct_rows(rows)


def filter_neutral_cards(rows, query="", char="", type_name=""):
    """中立卡库过滤：直接复用卡牌库的关键词/类型过滤。"""
    return filter_cards(rows, query=query, char=char, type_name=type_name)


def make_card_browser_callback(task):
    """「配置操作」里的「卡牌图鉴」按钮回调。"""

    def _run():
        try:
            from PySide6.QtWidgets import QMessageBox

            from card_browser_ui import CardBrowserDialog
        except Exception as exc:  # pragma: no cover - 界面库缺失
            try:
                task.log_info("卡牌图鉴：界面模块不可用 %s" % exc)
            except Exception:
                pass
            return
        try:
            _browser_trace("dialog open")
            dialog = CardBrowserDialog()
            dialog.exec()
            _browser_trace("dialog close")
        except Exception as exc:  # pragma: no cover - 防御
            try:
                task.log_info("卡牌图鉴打开失败：%s" % exc)
                QMessageBox.warning(None, "卡牌图鉴", "打开失败：\n%s" % exc)
            except Exception:
                pass

    return _run


def _browser_trace(msg):
    """图鉴链路追踪：落盘到 assets/picker_trace.log（与从库选同一文件）。"""
    try:
        from datetime import datetime

        path = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                            "assets", "picker_trace.log")
        with open(path, "a", encoding="utf-8") as f:
            f.write("%s [entry] %s\n" % (
                datetime.now().strftime("%m-%d %H:%M:%S.%f")[:-3], msg))
    except Exception:
        pass
