# -*- coding: utf-8 -*-
"""运行时在线爬取 gamekee(czn) 阵容广场，重建 party_presets.json。

给「存档配置 · 阵容预设库」里的「爬取最新阵容」按钮用：
  · 只依赖随包 JSON（gk_operators/gk_cards/gk_imprints/deck_code_* /equip_name_map）；
  · 请求走 urllib，后台线程里执行，不碰任何 Qt 对象；
  · 进度与结果通过 queue 回主线程（见 party_presets_ui 里的 CrawlJob）。

接口：
  crawl(force=False, progress=None, should_stop=None) -> dict
    返回 {"total": int, "saved": int, "new": int, "message": str}

和仓库根目录的 gk_fetch_lineups.py 用同一套接口/清洗规则，但路径全部相对
本文件（发布包里没有 gk_raw/ 目录），并把构造逻辑内嵌，避免依赖工作区脚本。
"""
from __future__ import annotations

import json
import os
import random
import re
import time
import urllib.request

import game_card_names

try:  # 角色名别名：gamekee 的旧译名 -> 游戏内官方名
    import member_alias
except Exception:  # pragma: no cover
    member_alias = None

HERE = os.path.dirname(os.path.abspath(__file__))
PRESET_PATH = os.path.join(HERE, "party_presets.json")
CACHE_DIR = os.path.join(HERE, "gk_cache")

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36")
HEADERS = {
    "User-Agent": UA,
    "X-Requested-With": "XMLHttpRequest",
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "zh-CN,zh;q=0.9",
    "Referer": "https://www.gamekee.com/czn/party-index",
    "game-alias": "czn",
    "Lang": "zh-cn",
    "device-num": "1",
    "web-source": "web",
}
CUT = 1793462400  # 2026-11-01 00:00 GMT+8
SLEEP = 1.2        # 每次请求之间的礼貌间隔（秒），带 0~0.6s 抖动


def _load(filename, default):
    try:
        with open(os.path.join(HERE, filename), encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def _clean_desc(text):
    value = str(text or "").replace("\ufeff", "")
    value = re.sub(r"\*[a-z]+:\[(.*?)\]\*", r"\1", value, flags=re.S)
    value = value.replace("#", "").replace("*", "")
    # 补丁46：游戏内统一叫「己方」，wiki 部分卡牌误写「友军」
    value = value.replace("友军", "己方")
    return re.sub(r"\s+", " ", value).strip()


def _abs_img(url):
    url = (url or "").strip()
    return "https:" + url if url.startswith("//") else url


def _get(path, timeout=30):
    os.makedirs(CACHE_DIR, exist_ok=True)
    time.sleep(SLEEP + random.uniform(0, 0.6))
    req = urllib.request.Request("https://www.gamekee.com" + path, headers=HEADERS)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        data = r.read().decode("utf-8", "replace")
    obj = json.loads(data)
    if obj.get("code") not in (0, None):
        raise RuntimeError("api code=%s %s" % (obj.get("code"), obj.get("msg")))
    return obj


# ---------------- 词典（随包 JSON，无需 gk_raw/） ----------------

_NAME_ALIAS = {
    "罗丝薇瑟": "罗斯薇瑟", "绯": "菲", "希露德": "希尔德",
    "安妮卡": "阿尼卡", "奥尔加": "奥尔嘉", "阿拉贝拉": "艾拉贝拉",
    "玛丽贝尔": "玛莉贝尔",
}
_CARD_ALIAS = {
    "万众英雄": "万人英雄", "童话中的朋友": "童话中的朋友们",
    "抽取&释放": "抽取＆释放",
}


def _card_key(name):
    """卡名比较用的统一键：旧别名 + wiki↔游戏内名（补丁60）。"""
    value = _CARD_ALIAS.get(str(name or "").strip(), str(name or "").strip())
    return game_card_names.canonical(value)


def _runtime_data():
    """一次读入随包紧凑词典（由 gk_raw 在开发期生成）。"""
    return _load("gk_runtime_data.json", {}) or {}


def _name_index(data=None):
    """content_id -> {name, icon}：含角色与装备。"""
    data = data if data is not None else _runtime_data()
    return data.get("names") or {}


def _term_index(data=None):
    """闪光/刻印词条 id -> 名称。"""
    data = data if data is not None else _runtime_data()
    return data.get("terms") or {}


def _card_index(data=None):
    """gid -> {name, image, entries, unique}。"""
    data = data if data is not None else _runtime_data()
    return data.get("cards") or {}


def _equip_map():
    data = _load("equip_name_map.json", {}) or {}
    return {str(k).strip(): str(v).strip() for k, v in data.items()
            if str(k).strip() and str(v).strip()}


def _base_decks(data=None):
    """角色基础 8 张：随包紧凑词典里已算好（含 entrycard 补齐的角色）。"""
    data = data if data is not None else _runtime_data()
    return data.get("base") or {}


def _counted(seq):
    order, hit = [], {}
    for x in seq:
        if not x:
            continue
        if x in hit:
            hit[x] += 1
        else:
            hit[x] = 1
            order.append(x)
    return [(x, hit[x]) for x in order]


def _deck_patch(cards):
    names, dupes, flashed, uniques, priority = [], [], [], [], []
    for c in cards:
        nm = str(c.get("name") or "").strip()
        if not nm:
            continue
        if nm not in names:
            names.append(nm)
        if int(c.get("count") or 1) > 1 and nm not in dupes:
            dupes.append(nm)
        if c.get("flash") and nm not in flashed:
            flashed.append(nm)
        if c.get("unique") and nm not in uniques:
            uniques.append(nm)
        if nm not in priority:
            desc = str(c.get("desc") or "").strip()
            kw = re.sub(r"[^一-鿿]", "", desc)[:10]
            priority.append((nm + "：" + kw) if len(kw) >= 4 else nm)
    for nm in names:
        if not any(p.split("：")[0] == nm for p in priority):
            priority.append(nm)
    return {
        "闪光优先级": priority,
        "闪光卡牌列表": names,
        "复制卡牌列表": dupes,
        "需要冥想的卡牌": flashed + [n for n in uniques if n not in flashed] or names,
    }


def _build_member(b, names, terms, card_db, base_decks, equip_map):
    try:
        src = json.loads(b.get("group_member_source") or "{}")
    except Exception:
        src = {}
    if not isinstance(src, dict):
        src = {}
    main = src.get("main")
    info = names.get(str(main)) or {}
    main_eq = list(src.get("equipment") or [])
    rep1 = list(src.get("equipment_rep_1") or [])
    rep2 = list(src.get("equipment_rep_2") or [])
    slots = []
    for i in range(max(3, len(main_eq), len(rep1), len(rep2))):
        main_name = (names.get(str(main_eq[i] if i < len(main_eq) else 0)) or {}).get("name") or ""
        main_name = equip_map.get(main_name, main_name)
        reps = []
        for seq in (rep1, rep2):
            nm = (names.get(str(seq[i] if i < len(seq) else 0)) or {}).get("name") or ""
            nm = equip_map.get(nm, nm)
            if nm and nm != main_name and nm not in reps:
                reps.append(nm)
        if main_name or reps:
            slots.append({"slot": i + 1, "name": main_name, "rep": reps})

    rendered = ((b.get("czn_group_member") or {}).get("card") or [])
    src_cards = [c for c in (src.get("card") or []) if isinstance(c, dict)]
    cards = []
    member_flash = []
    for i, sc in enumerate(src_cards):
        rc = rendered[i] if i < len(rendered) and isinstance(rendered[i], dict) else {}
        gid = str(sc.get("id") or rc.get("id") or "0")
        rec = rc.get("card") if isinstance(rc.get("card"), dict) else {}
        db = card_db.get(gid) or {}
        nm = rec.get("name_cn") or rec.get("name") or db.get("name") or ""
        eid = str(sc.get("entry_id") or "0")
        ent = (db.get("entries") or {}).get(eid) or {}
        desc = _clean_desc(ent.get("desc") or "")
        cost = ent.get("cost")
        # 补丁60：wiki 卡名按游戏条目效果对齐回游戏内名。
        # 「光荣的抵抗」->「坚守荣光」这类差异不修，写进配置后奖励页永远
        # 认不出来；优先用 entry_id，站点没给（0）时按效果挑最接近的条目。
        resolved = game_card_names.resolve(gid=gid, name=nm, desc=desc,
                                           entry_id=eid)
        if resolved and resolved.get("changed"):
            nm = resolved["name"]
        # 补丁77：记忆卡名按游戏内写法（强迫->强制、怨怼->埋怨、金光->金色）
        nm = game_card_names.memory_card_display_name(nm)
        if resolved and resolved.get("changed"):
            if not desc and resolved.get("desc"):
                desc = _clean_desc(resolved["desc"])
            if cost in (None, "") and resolved.get("cost") not in (None, ""):
                cost = resolved["cost"]
        card_flash = []
        for key in ("czn_entry_id", "god_czn_entry_id",
                    "czn_entry_id_rep_1", "god_czn_entry_id_rep_1",
                    "czn_entry_id_rep_2", "god_czn_entry_id_rep_2"):
            tid = str(sc.get(key) or "0")
            if tid != "0" and terms.get(tid) and terms[tid] not in card_flash:
                card_flash.append(terms[tid])
        for key in ("czn_entry", "god_czn_entry"):
            node = rc.get(key) or {}
            label = (node.get("name_cn") or node.get("name") or "") if isinstance(node, dict) else ""
            if label and label not in card_flash:
                card_flash.append(label)
        for word in card_flash:
            if word not in member_flash:
                member_flash.append(word)
        cards.append({
            "gid": gid, "entry_id": eid, "name": nm,
            "image": _abs_img(rec.get("cover") or db.get("image") or ""),
            "desc": desc, "cost": cost, "count": 1, "flash": card_flash,
            "unique": bool(db.get("unique")) or "独特" in (
                (rec.get("card_kind_data") or {}).get("name") or ""),
        })
    grouped = []
    for c in cards:
        key = (c["gid"], c["entry_id"])
        if grouped and grouped[-1]["_k"] == key:
            grouped[-1]["count"] += 1
        else:
            row = dict(c)
            row["_k"] = key
            grouped.append(row)
    for row in grouped:
        row.pop("_k", None)
    cards = grouped
    # 补丁77：成员名统一成游戏内官方名（妮雅->尼娅、席琳娜->赛琳娜…），
    # 否则阵容广场里挑出来的配置写的是 wiki 名，和画面 OCR 对不上。
    member_name = info.get("name") or ""
    if member_alias is not None and member_name:
        official = member_alias.canonical(member_name)
        if official:
            member_name = official
    member = {
        "content_id": str(main or ""), "name": member_name,
        "image": _abs_img(info.get("icon") or ""),
        "builder": b.get("title") or "", "equipment": slots, "flash": member_flash,
        "cards": cards,
        "card_count": sum(int(c.get("count") or 1) for c in cards) or len(src_cards),
        "deck_code": b.get("deck_code") or "",
        "friend": (names.get(str(src.get("friend")) or "") or {}).get("name") or "",
        "pt": src.get("pt") or 0,
    }
    base = base_decks.get(str(main)) or None
    member["base_deck"] = base or {"start": [], "flash": [], "source": ""}
    kept = {_card_key(c.get("name")) for c in cards}
    removed, seen = [], set()
    if base and cards:
        for grp in ("start", "flash"):
            for n in (base.get(grp) or []):
                key = _card_key(n)
                if key not in kept and key not in seen:
                    seen.add(key)
                    removed.append(n)
    member["remove_cards"] = removed
    patch = _deck_patch(cards)
    if removed:
        patch["移除卡牌列表"] = removed
    member["deck_config"] = patch
    return member


def _build_preset(d, names, terms, card_db, base_decks, equip_map):
    team = d.get("czn_group_team_member") or {}
    builders = team.get("builders") or []
    members, equipment, friends, flash, cards_all = [], [], [], [], []
    for b in builders:
        m = _build_member(b, names, terms, card_db, base_decks, equip_map)
        if m["name"] or m["equipment"] or m["flash"]:
            members.append(m)
        cards_all.extend(m["cards"])
        for s in m["equipment"]:
            for nm in [s["name"]] + list(s["rep"]):
                if nm and nm not in equipment:
                    equipment.append(nm)
        if m["friend"] and m["friend"] not in friends:
            friends.append(m["friend"])
        for w in m["flash"]:
            if w and w not in flash:
                flash.append(w)

    def uniq(seq):
        out, seen = [], set()
        for x in seq:
            if x and x not in seen:
                seen.add(x)
                out.append(x)
        return out

    author = d.get("author") or {}
    title = d.get("title") or ""
    text = (title or "") + " " + str(d.get("desc") or "")
    world = ""
    for key in ("S5上期", "S5", "S4下半", "S4上半", "S4"):
        if key in text:
            world = key
            break
    if not world and "全力战" in text:
        world = "全力战"
    if not world and "爬塔" in text:
        world = "爬塔"
    return {
        "id": str(d.get("id") or ""), "title": title, "name": title,
        "desc": d.get("desc") or "", "tier": (d.get("t_level") or "").upper(),
        "updated": d.get("updated_at") or 0, "created": d.get("created_at") or 0,
        "likes": d.get("like_count") or 0, "views": d.get("view_count") or 0,
        "author": author.get("name") or author.get("nickname") or "",
        "members": members, "equipment": uniq(equipment), "friends": uniq(friends),
        "flash": uniq(flash), "cards": cards_all,
        "card_count": sum(m["card_count"] for m in members),
        "deck_code": next((m["deck_code"] for m in members if m["deck_code"]), ""),
        "world": world,
        "url": "https://www.gamekee.com/czn/party-index/%s" % (d.get("id") or ""),
    }


def crawl(force=False, progress=None, should_stop=None):
    """在线抓取并重建预设文件。progress(msg) 在主线程回调外只塞队列。"""
    def say(msg):
        if progress:
            progress(msg)

    stopped = lambda: bool(should_stop and should_stop())
    data = _runtime_data()
    names, terms = _name_index(data), _term_index(data)
    card_db, base_decks, equip_map = _card_index(data), _base_decks(data), _equip_map()
    say("读取随包词典：条目 %d / 闪光 %d / 卡牌 %d / 基础牌库 %d" % (
        len(names), len(terms), len(card_db), len(base_decks)))

    existing = []
    try:
        with open(PRESET_PATH, encoding="utf-8") as f:
            existing = (json.load(f) or {}).get("lineups") or []
    except Exception:
        pass
    by_id = {str(p.get("id")): p for p in existing if isinstance(p, dict)}

    rows, seen = [], set()
    for page in (1, 2):
        if stopped():
            return {"total": 0, "saved": 0, "new": 0, "message": "已取消"}
        say("读取阵容列表 第 %d 页…" % page)
        j = _get("/v1/teamLineup/page-list?data_type=1&team_type=1&limit=30"
                 "&page_no=%d&order_by=update_time&keyword=&content_id=" % page)
        for r in j.get("data") or []:
            lid = str(r.get("id"))
            if lid and lid not in seen:
                seen.add(lid)
                rows.append(r)
    keep = [r for r in rows if (r.get("updated_at") or 0) >= CUT]
    say("列表共 %d 套，2026-11 及以后 %d 套" % (len(rows), len(keep)))

    presets, new_count = [], 0
    for idx, r in enumerate(keep):
        if stopped():
            return {"total": 0, "saved": 0, "new": 0, "message": "已取消"}
        lid = str(r["id"])
        cache_path = os.path.join(CACHE_DIR, "lineup_%s.json" % lid)
        d = None
        if not force:
            try:
                with open(cache_path, encoding="utf-8") as f:
                    cached = json.load(f).get("data") or {}
                if (cached.get("updated_at") or 0) >= (r.get("updated_at") or 0):
                    d = cached
            except Exception:
                pass
        if d is None:
            say("抓取详情 %d/%d：%s" % (idx + 1, len(keep), str(r.get("title") or lid)[:22]))
            try:
                j = _get("/v1/teamLineup/detail?id=%s" % lid)
                d = j.get("data") or r
                os.makedirs(CACHE_DIR, exist_ok=True)
                with open(cache_path + ".tmp", "w", encoding="utf-8") as f:
                    json.dump(j, f, ensure_ascii=False)
                os.replace(cache_path + ".tmp", cache_path)
            except Exception as exc:
                say("详情 %s 抓取失败（用列表数据）：%s" % (lid, exc))
                d = r
        p = _build_preset(d, names, terms, card_db, base_decks, equip_map)
        if lid not in by_id:
            new_count += 1
        presets.append(p)

    presets.sort(key=lambda p: (-(p.get("updated") or 0), -(p.get("likes") or 0)))
    out = {
        "build": time.strftime("%Y-%m-%d %H:%M:%S"),
        "source": "gamekee.com/czn/party-index （阵容广场，2026-11 及以后更新；运行时爬取）",
        "lineups": presets,
    }
    tmp = PRESET_PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=1)
    os.replace(tmp, PRESET_PATH)
    msg = "爬取完成：共 %d 套，其中新增 %d 套" % (len(presets), new_count)
    say(msg)
    return {"total": len(presets), "saved": len(presets),
            "new": new_count, "message": msg}


if __name__ == "__main__":
    import sys
    result = crawl(force="--force" in sys.argv,
                   progress=lambda m: print(m))
    print(result["message"])
