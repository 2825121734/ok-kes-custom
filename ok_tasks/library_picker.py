"""配置项「从库选」的数据层：把配置字段映射到卡牌/装备/角色库。

纯逻辑、不依赖 PySide6，方便离线仿真。GUI 对话框在 config_picker_ui.py。

设计：
* 只有 _FIELD_SPECS 白名单里的配置字段才显示「从库选」按钮，其余配置
  一字不动，避免影响原作者的配置界面与挂机主流程。
* 每个字段声明：库类型(char/equip/card)、是否多选、值格式(name/flavor)。
  - name：直接写条目名字（主战员 / 装备 / 卡牌列表）
  - flavor：写「卡名：效果关键字」，仅用于「闪光优先级」
* 选择结果按「替换 / 追加」两种模式合并，追加时去重并保持顺序，
  与现有列表编辑框的行为一致。
"""
from __future__ import annotations

import re

import card_browser
import game_card_names as _game_names

# 配置字段 -> (库类型, 是否多选, 值格式)
_FIELD_SPECS = {
    # 卡牌/装备列表已改用图标选择器（ItemImageSelect），这里只保留记忆卡/刻印等字段
    "指定记忆卡牌": ("memory", False, "name"),
    # 补丁52：效果字段本身也从库里选，写入 first_effect_line 清洗后的
    # 首条效果行（去百分数/括号次数，防局内数值漂移导致永远匹配不上）
    "指定记忆效果": ("memory", False, "effect_line"),
    "刻印效果优先级": ("imprint", True, "effect"),
    # 补丁58：上游「刻印刷取」的主列表也接图鉴选取——原来只有旧刻印字段能
    # 从库选，开了刻印刷取后反而要手打词条，图鉴那套形同作废。
    "刻印优先级": ("imprint", True, "effect"),
    # 刻印优先级按装备位独立：位置专属列表排在通用列表前面
    "刻印1号位优先级": ("imprint", True, "effect"),
    "刻印2号位优先级": ("imprint", True, "effect"),
    "刻印3号位优先级": ("imprint", True, "effect"),
}

ALL_CHARS = "全部角色"

# 库类型 -> (加载函数, 过滤函数, 展示列)
_LOADERS = {
    "char": (card_browser.load_characters, card_browser.filter_characters),
    "equip": (card_browser.load_equipment, card_browser.filter_equipment),
    "card": (card_browser.load_cards, card_browser.filter_cards),
    "card_neutral": (card_browser.load_neutral_cards,
                     card_browser.filter_neutral_cards),
    "memory": (card_browser.load_memory_cards, card_browser.filter_memory_cards),
    "reinforce": (card_browser.load_reinforces, card_browser.filter_reinforces),
    "imprint": (card_browser.load_imprints, card_browser.filter_imprints),
}

# 对话框标题 / 搜索提示
_TITLES = {
    "char": ("从角色库选择主战员", "搜索角色名 / 角色ID"),
    "equip": ("从装备库选择", "搜索装备名 / 效果（空格分隔多个关键词）"),
    "card": ("从卡牌库选择", "搜索卡名 / 效果 / 槽位ID（空格分隔多个关键词）"),
    "card_neutral": ("从中立卡牌库选择",
                     "搜索卡名 / 效果（空格分隔多个关键词）；仅局内通用中立卡"),
    "memory": ("从中立记忆卡库选择", "搜索卡名 / 效果关键字（空格分隔多个关键词）"),
    "reinforce": ("从刻印库选择", "搜索刻印编号 / 类别 / 效果（空格分隔多个关键词）"),
    "imprint": ("从刻印库选择刻印效果", "搜索刻印效果 / 类别 / 编号（空格分隔多个关键词）"),
}


def spec_for_field(key):
    """返回 (库类型, 是否多选, 值格式)；不在白名单返回 None。"""
    return _FIELD_SPECS.get(key)


def is_picker_field(key):
    return key in _FIELD_SPECS


def first_effect_line(card):
    """取卡牌条目的首个非空效果行，并做成可稳定匹配的「指定记忆效果」值。

    记忆卡同名多变体的区分点几乎都在第一条效果（如 记忆：丧失 的
    「己方伤害量增加」vs「自身攻击力」），第二条多为各变体共有的被动，
    所以只取首行。再做两步清洗（补丁52）：
    * 去掉「+8% / 15%」这类百分数：局内强化数值会随加工漂移（11-21 日志
      实证同名卡 +3%/+7%/+8% 都出现过），配置里带具体数值永远匹配不上；
    * 截掉括号里的次数说明：进一步缩短匹配串，降低 OCR 噪声敏感面。
    清洗后为空则退回原行。
    """
    if not card:
        return ""
    effect = str(card.get("effect") or "")
    for line in effect.splitlines():
        line = line.strip()
        if not line:
            continue
        trimmed = re.sub(r"\+?\d+(?:%|％)", "", line)
        paren = re.search(r"[（(]", trimmed)
        if paren:
            trimmed = trimmed[:paren.start()]
        trimmed = trimmed.strip("，,、；;：: ")
        return trimmed or line
    return effect.strip()


def title_for(kind):
    return _TITLES.get(kind, ("从库选择", "搜索"))


def load_options(kind):
    """按库类型加载候选条目列表；未知类型返回空列表。"""
    loader = _LOADERS.get(kind)
    if not loader:
        return []
    try:
        return loader[0]()
    except Exception:
        return []


def filter_options(kind, rows, query="", char=""):
    """按库类型过滤候选；未知类型原样返回。

    补丁119：卡牌 / 中立卡库额外支持按角色筛选（「从库选」对话框的角色下拉框）。
    其它库（记忆/装备/刻印/角色）没有 char 字段或过滤函数不接受该参数，
    保持原行为，兼容旧仿真只传 query 的调用方式。
    """
    loader = _LOADERS.get(kind)
    if not loader:
        return list(rows or [])
    try:
        if char and kind in ("card", "card_neutral"):
            return loader[1](rows, query=query, char=char)
        return loader[1](rows, query=query)
    except Exception:
        return list(rows or [])


def char_options(kind, rows):
    """从库选对话框「角色」下拉框的候选项；只有卡牌类库有角色列。"""
    if kind not in ("card", "card_neutral"):
        return []
    names = {
        str(item.get("char") or "").strip()
        for item in (rows or [])
        if isinstance(item, dict) and str(item.get("char") or "").strip()
    }
    return sorted(names)


def columns_for(kind):
    """对话框表格列：[(字段, 表头), ...]。effect 列只做一行速览，完整文本见详情栏。"""
    if kind == "char":
        return [("name", "角色名"), ("meta", "说明")]
    if kind == "equip":
        return [("name", "装备名"), ("rarity", "品质"),
                ("type", "类型"), ("area", "地区"), ("effect", "效果")]
    if kind in ("reinforce", "imprint"):
        return [("name", "刻印"), ("type", "类别"), ("effect", "效果")]
    if kind == "memory":
        return [("name", "卡名"), ("type", "类型"), ("effect", "效果")]
    return [("name", "卡名"), ("cost", "费用"),
            ("type", "类型"), ("char", "角色"), ("effect", "效果")]


def brief_effect(text, limit=30):
    """把效果压成一行用于表格速览；完整文本仍放在 tooltip / 详情栏。"""
    flat = re.sub(r"\s+", " ", str(text or "")).strip()
    return flat if len(flat) <= limit else flat[:limit] + "…"


def detail_text(item, kind=None):
    """生成选中条目的完整详情文本（名字/属性 + 效果全文），供详情栏显示。"""
    name = str(item.get("name") or "").strip()
    if kind == "char":
        return "%s\n%s" % (name, str(item.get("meta") or "").strip())
    labels = (
        ("category", "词条"), ("cost", "费用"), ("rarity", "品质"),
        ("type", "类型"), ("char", "角色"), ("area", "地区"),
        ("season", "赛季"), ("source", "来源"),
    )
    bits = []
    used = set()
    for field, label in labels:
        value = str(item.get(field) or "").strip()
        if value and field not in used:
            used.add(field)
            bits.append("%s %s" % (label, value))
    head = name + ("（%s）" % " · ".join(bits) if bits else "")
    effect = str(item.get("effect") or "").strip()
    return head + ("\n" + effect if effect else "")


def value_of(item, value_format):
    """把一个候选条目转换成要写入配置的值。"""
    if value_format == "flavor":
        return card_browser._flavor_line(item)
    if value_format == "effect":
        # 刻印：存效果文本（脚本 OCR 到刻印文字后按此匹配）。
        return str(item.get("effect") or "").strip()
    if value_format == "effect_line":
        # 指定记忆效果：存清洗后的首条效果行（补丁52）
        return first_effect_line(item)
    return str(item.get("name") or "").strip()


def _current_values(current):
    """当前配置值统一成字符串列表。"""
    if current is None:
        return []
    if isinstance(current, list):
        return [str(x).strip() for x in current if str(x).strip()]
    text = str(current).strip()
    return [text] if text else []


def merge_values(current, picked, value_format, mode="replace", multi=True):
    """把选中的条目合并进当前配置值。

    mode: 'replace' 替换 / 'append' 追加；追加时去重保序。
    单选字段无论 mode 如何都只取第一个选中项。
    """
    picked_values = [value_of(item, value_format) for item in (picked or [])]
    picked_values = [v for v in picked_values if v]

    if not multi:
        return picked_values[0] if picked_values else ""

    if mode == "replace":
        base = []
    else:
        base = _current_values(current)

    result = []
    for value in base + picked_values:
        if value not in result:
            result.append(value)
    return result


def default_selected_names(key, current, known_names=None):
    """从当前配置值反推「已选中名字」集合，用于对话框预勾选。

    闪光优先级是「卡名：关键字」，这里取冒号前的卡名。有些旧配置写成
    「卡名80%」这种带数值、没有冒号的形式，若给出 known_names（库卡名
    集合），会优先反推出库里真实存在的那个卡名，让预选能亮起来。
    """
    spec = spec_for_field(key)
    known = set(known_names or ())
    names = set()
    for value in _current_values(current):
        if spec and spec[2] == "flavor":
            value = value.split("：", 1)[0].split(":", 1)[0].strip()
            if value not in known and known:
                # 去掉结尾的数值/百分号，尝试命中库卡名（如「缕光芒80%」->「缕光芒」）
                import re
                stripped = re.sub(r"[0-9%＋+\-]+$", "", value).strip()
                if stripped in known:
                    value = stripped
        # 补丁60：旧配置写着 wiki 名时，预勾选仍要亮在游戏内名的条目上
        # （光荣的抵抗 -> 坚守荣光）；库里仍用旧名的场合保持原样。
        game = _game_names.canonical(value)
        if game != value and (game in known or not known):
            value = game
        if value:
            names.add(value)
    return names
