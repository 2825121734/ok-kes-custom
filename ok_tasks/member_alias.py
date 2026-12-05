# -*- coding: utf-8 -*-
"""角色名别名匹配：同一角色的不同译名/OCR 写法视为同一个主战员。

2026-11-22 起以游戏本体文本为准：每组第一个是游戏内官方名（脚本 OCR 读到的
就是它），后面是 wiki 旧译名与玩家常见写法，保证老配置仍然匹配。
别名组由 sync_char_names.py 从「游戏角色表 x deck_code_catalog.characters」
重建，勿手改。
"""
from __future__ import annotations

import unicodedata

# 每组第一个是规范名（游戏内官方名），其余是同角色的异译 / OCR 写法。
_GROUPS = [
    ("尼娅", "妮雅",),
    ("卢克", "路克",),
    ("赛琳娜", "席琳娜",),
    ("卡利佩", "卡莉佩",),
    ("特莱莎", "德蕾莎",),
    ("麦格纳",),
    ("安妮卡", "阿尼卡",),
    ("艾米尔", "艾美",),
    ("凛", "琳",),
    ("卢卡斯",),
    ("奥莱娅", "奥尔莱亚",),
    ("梅铃",),
    ("玛丽贝儿", "玛丽贝尔", "玛莉贝尔",),
    ("维罗妮卡", "维若妮卡",),
    ("米卡",),
    ("贝丽尔", "百丽儿",),
    ("蕾诺娅", "蕾欧娜",),
    ("雨果",),
    ("卡修斯", "凯西乌斯",),
    ("欧文",),
    ("娜嘉",),
    ("阿黛尔海特", "阿黛海特",),
    ("蕾伊",),
    ("友纪",),
    ("千鹤",),
    ("黛安娜",),
    ("小春",),
    ("凯隆",),
    ("泰妮布里雅",),
    ("九", "奈音",),
    ("绯", "菲",),
    ("赛雷妮尔", "赛雷尼尔",),
    ("蒂菲拉",),
    ("海德玛丽",),
    ("莉妲", "丽塔",),
    ("希露德", "希尔德",),
    ("阿拉贝拉", "艾拉贝拉",),
    ("奥尔加", "奥尔嘉",),
    ("罗丝薇瑟", "罗斯薇瑟",),
    ("布蕾兹贝尔",),
]

_CANON = {}
for _group in _GROUPS:
    for _name in _group:
        _CANON[_name] = _group[0]


def canonical(name):
    """返回规范化角色名；未登记的写法原样返回。"""
    value = unicodedata.normalize("NFKC", str(name or "")).strip()
    return _CANON.get(value, value)


def normalize(name):
    """只做空白/全角归一化，不做别名替换。"""
    return unicodedata.normalize("NFKC", str(name or "")).strip()


def same_member(target, observed):
    """配置里的目标名与画面 OCR 名是否指同一个角色。

    依次尝试：规范化后相等/包含 → 同别名组 → 规范名与对方包含。
    两边任一为空一律 False，避免空串包含匹配把所有人命中。
    """
    a, b = normalize(target), normalize(observed)
    if not a or not b:
        return False
    if a == b:
        return True
    # 包含匹配只在两边都不少于 3 个字时生效：官方名单里有「九」「绯」
    # 这种单字名，包含匹配会把「九条」「蒂菲拉」之类全部命中。
    if len(a) >= 3 and len(b) >= 3 and (a in b or b in a):
        return True
    ca, cb = _CANON.get(a), _CANON.get(b)
    if ca and cb and ca == cb:
        return True
    if ca and len(ca) >= 3 and len(b) >= 3 and (ca in b or b in ca):
        return True
    if cb and len(cb) >= 3 and len(a) >= 3 and (cb in a or a in cb):
        return True
    return False
