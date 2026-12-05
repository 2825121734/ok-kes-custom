# -*- coding: utf-8 -*-
"""阵容预设库（存档配置）—— gamekee 阵容广场搬进脚本。

界面：左侧卡片墙（角色头像 + 标题 + T0 + 更新日期），右侧可编辑的
「配置名字 / 世界 / 要刷的装备 / 卡牌闪光 / 卡组码 / 备注」，
底部可保存为本地预设，或直接应用成一份本地配置（写入脚本用）。

数据来源：
  · party_presets.json        随包内置（gamekee 2026-11 及以后更新的阵容）
  · assets/party_presets_user.json  用户改过的字段（覆盖内置）

图片加载走 image_jobs.ImageLoader（后台普通线程 + 主线程轮询），
不使用 Qt 线程池与跨线程信号 —— 见 image_jobs 模块头部的崩溃记录。
"""
from __future__ import annotations

import json
import os

import game_card_names as _game_names

_PRESET_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                            "party_presets.json")
_USER_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                          "assets", "party_presets_user.json")

_TIERS = ("S5上期", "S5", "S4下半", "S4上半", "全力战", "爬塔", "梦之边境", "自动")

_CARD_W, _CARD_H = 208, 198


# ---------------- 数据 ----------------

def load_presets():
    """内置预设 + 用户覆盖，返回 list（按更新时间倒序）。"""
    rows = []
    try:
        with open(_PRESET_PATH, encoding="utf-8") as f:
            rows = (json.load(f) or {}).get("lineups") or []
    except Exception:
        rows = []
    overrides = {}
    try:
        with open(_USER_PATH, encoding="utf-8") as f:
            overrides = json.load(f) or {}
    except Exception:
        overrides = {}
    out = []
    for p in rows:
        item = dict(p)
        item.setdefault("equipment", [])
        item.setdefault("flash", [])
        item.setdefault("members", [])
        item.setdefault("deck_code", "")
        item.setdefault("note", "")
        item["name"] = item.get("title") or item.get("name") or "未命名阵容"
        item["world"] = item.get("world") or ""
        ov = overrides.get(str(item.get("id"))) or {}
        if isinstance(ov, dict):
            for key in ("name", "world", "equipment", "flash", "deck_code", "note"):
                if key in ov:
                    item[key] = ov[key]
            # 逐角色覆盖（装备/闪光/卡组码），角色数量对不上就整段忽略
            ovm = ov.get("members")
            if isinstance(ovm, list) and len(ovm) == len(item["members"]):
                merged = []
                for idx, raw in enumerate(item["members"]):
                    m = dict(raw)
                    o = ovm[idx] if isinstance(ovm[idx], dict) else {}
                    if isinstance(o.get("equipment"), list) and o["equipment"]:
                        m["equipment"] = [dict(s) for s in o["equipment"]
                                          if isinstance(s, dict)]
                    if isinstance(o.get("flash"), list):
                        m["flash"] = list(o["flash"])
                    if "deck_code" in o:
                        m["deck_code"] = o["deck_code"] or ""
                    if isinstance(o.get("cards"), list):
                        m["cards"] = [dict(c) for c in o["cards"]
                                      if isinstance(c, dict)]
                    if isinstance(o.get("deck_config"), dict):
                        m["deck_config"] = dict(o["deck_config"])
                    if isinstance(o.get("base_deck"), dict):
                        bd = dict(m.get("base_deck") or {})
                        for k in ("start", "flash", "source"):
                            if k in o["base_deck"]:
                                bd[k] = o["base_deck"][k]
                        m["base_deck"] = bd
                    if isinstance(o.get("remove_cards"), list):
                        m["remove_cards"] = [str(x) for x in o["remove_cards"]
                                             if str(x).strip()]
                    merged.append(m)
                item["members"] = merged
        out.append(item)
    out.sort(key=lambda x: (-(x.get("updated") or 0), -(x.get("likes") or 0)))
    return out


def _member_override(m):
    """把界面工作副本收敛成可落盘的纯数据。"""
    eqs = []
    for s in (m.get("equipment") or []):
        reps = [str(x) for x in (s.get("rep") or []) if x]
        reps_on = list(s.get("rep_on") or [])
        eqs.append({
            "slot": int(s.get("slot") or (len(eqs) + 1)),
            "name": s.get("name") or "",
            "rep": reps,
            "on": bool(s.get("on", True)),
            "rep_on": [bool(i < len(reps_on) and reps_on[i]) for i in range(len(reps))],
        })
    return {
        "content_id": str(m.get("content_id") or ""),
        "name": m.get("name") or "",
        "image": m.get("image") or "",
        "builder": m.get("builder") or "",
        "equipment": eqs,
        "flash": [str(x) for x in (m.get("flash") or []) if str(x).strip()],
        "cards": [dict(c) for c in (m.get("cards") or []) if isinstance(c, dict)],
        "deck_config": dict(m.get("deck_config") or {}),
        "base_deck": dict(m.get("base_deck") or {}),
        "remove_cards": [str(x) for x in (m.get("remove_cards") or []) if str(x).strip()],
        "deck_code": m.get("deck_code") or "",
        "card_count": int(m.get("card_count") or 0),
        "friend": m.get("friend") or "",
    }


def make_member_state(member):
    """内置/覆盖数据 → 界面工作副本（带勾选状态）。"""
    slots = []
    for i, s in enumerate(member.get("equipment") or []):
        if not isinstance(s, dict):
            continue
        reps = [str(x) for x in (s.get("rep") or []) if x]
        rep_on = list(s.get("rep_on") or [])
        slots.append({
            "slot": int(s.get("slot") or (i + 1)),
            "name": s.get("name") or "",
            "rep": reps,
            "on": bool(s.get("on", True)),
            "rep_on": [bool(j < len(rep_on) and rep_on[j]) for j in range(len(reps))],
        })
    return {
        "content_id": str(member.get("content_id") or ""),
        "name": member.get("name") or "",
        "image": member.get("image") or "",
        "builder": member.get("builder") or "",
        "equipment": slots,
        "flash": [str(x) for x in (member.get("flash") or []) if str(x).strip()],
        "cards": [dict(c) for c in (member.get("cards") or [])
                  if isinstance(c, dict)],
        "deck_config": dict(member.get("deck_config") or {}),
        "base_deck": dict(member.get("base_deck") or {}),
        "remove_cards": [str(x) for x in (member.get("remove_cards") or [])
                         if str(x).strip()],
        "deck_code": member.get("deck_code") or "",
        "card_count": int(member.get("card_count") or 0),
        "friend": member.get("friend") or "",
    }


# gamekee 与旧目录个别卡名写法不同（同一张卡），比较「保留/移除」时归一化。
_CARD_ALIAS = {
    "万众英雄": "万人英雄",
    "童话中的朋友": "童话中的朋友们",
    "抽取&释放": "抽取＆释放",
}


def _card_key(name):
    value = str(name or "").strip()
    value = _CARD_ALIAS.get(value, value)
    # 补丁60：内置 base_deck 可能还写着 wiki 名（光荣的抵抗），
    # 出牌顺序里的卡名已按游戏文本对齐（坚守荣光），比较前统一到游戏名。
    return _game_names.canonical(value)


def _official_card(card):
    """把预设里的 wiki 卡名换成游戏内名（按效果对齐，失败保留原样）。"""
    if not isinstance(card, dict):
        return card
    row = dict(card)
    resolved = _game_names.game_name(card)
    if resolved and resolved.get("changed"):
        row["name"] = resolved["name"]
        if not str(row.get("desc") or "").strip() and resolved.get("desc"):
            row["desc"] = resolved["desc"]
        if row.get("cost") in (None, "") and resolved.get("cost") not in (None, ""):
            row["cost"] = resolved["cost"]
    return row


def member_deck_patch(member):
    """当前角色的出牌顺序 -> 卡组配置字段。

    优先用数据层算好的 deck_config；卡组被改动后则本地重算，保证界面看到的
    xN、卡名和写进配置的字段一致。只返回目标配置里确实存在的键。
    """
    import re
    cards = [_official_card(c) for c in (member.get("cards") or [])
             if isinstance(c, dict)]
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
            desc = str(c.get("desc") or "")
            kw = re.sub(r"[^一-鿿]", "", desc)[:10]
            priority.append((nm + "：" + kw) if len(kw) >= 4 else nm)
    for nm in names:
        if not any(p.split("：")[0] == nm for p in priority):
            priority.append(nm)
    patch = {
        "闪光优先级": priority,
        "闪光卡牌列表": names,
        "复制卡牌列表": dupes,
        "需要冥想的卡牌": flashed + [n for n in uniques if n not in flashed] or names,
    }
    # 补丁59：出牌顺序里「真正能在局内拿到」的牌才是卡牌奖励目标——
    # 独特卡开局就在牌组里，记忆卡由「指定记忆卡牌」单独处理，都不该进这里。
    # 例：S5 蒂菲拉那套红框标出的「记忆：强迫 / 光荣的抵抗 / 装备包」，
    # 前者写指定记忆卡牌，后两者写卡牌奖励优先级。
    rewards, memory_names = [], []
    for c in cards:
        nm = str(c.get("name") or "").strip()
        if not nm:
            continue
        if "记忆：" in nm:
            key = nm.split("记忆：", 1)[1].strip()
            if key and key not in memory_names:
                memory_names.append(key)
            continue
        if c.get("unique"):
            continue
        count = max(1, int(c.get("count") or 1))
        entry = nm + ("x%d" % count if count > 1 else "")
        if entry not in rewards:
            rewards.append(entry)
    if rewards:
        patch["卡牌奖励优先级"] = rewards
    if memory_names:
        # 只写卡名关键字（如「强迫」），同名多效果变体不在这里瞎猜；
        # 「指定记忆效果」留给从库选，避免选错变体。
        patch["指定记忆卡牌"] = memory_names[0]
    # 基础牌库 8 张里没进这套构筑的 = 局内要移除的牌（按卡名去重）。
    # 游戏内按卡名删牌，同名牌写一次即可；数据层已算好，界面改卡后本地重算。
    base = member.get("base_deck") or {}
    cards = [c for c in cards if str(c.get("name") or "").strip()]
    if base.get("start") or base.get("flash"):
        if cards:  # 没抓到出牌顺序时不猜，避免把 8 张全标成「要移除」
            kept = {_card_key(c.get("name")) for c in cards}
            removed, seen = [], set()
            for grp in ("start", "flash"):
                for n in (base.get(grp) or []):
                    nm, key = str(n).strip(), _card_key(n)
                    if nm and key not in kept and key not in seen:
                        seen.add(key)
                        removed.append(nm)
            if removed:
                patch["移除卡牌列表"] = removed
    elif member.get("remove_cards"):
        patch["移除卡牌列表"] = list(member["remove_cards"])
    return patch


def member_base_lines(member):
    """基础牌库 8 张：起始/闪光两组，标注「保留 / 移除」。

    返回 [(组名, 卡名, 是否保留), ...]，供界面分两栏显示，也让仿真能直接断言。
    """
    base = member.get("base_deck") or {}
    if not (base.get("start") or base.get("flash")):
        return []
    kept = {_card_key(c.get("name"))
            for c in (member.get("cards") or []) if isinstance(c, dict)}
    has_cards = bool(kept)
    out = []
    for grp, label in (("start", "起始"), ("flash", "闪光")):
        for nm in (base.get(grp) or []):
            nm = str(nm).strip()
            if nm:
                # 没抓到出牌顺序时标记为「未知」，不误判成要移除。
                out.append((label, nm, True if not has_cards else _card_key(nm) in kept))
    return out


def member_flash_lines(member, with_count=True):
    """闪光词条去重保序；重复的加 ×N（代表多张卡都要这个闪光）。"""
    order, hit = [], {}
    for w in (member.get("flash") or []):
        w = str(w).strip()
        if not w:
            continue
        if w in hit:
            hit[w] += 1
        else:
            hit[w] = 1
            order.append(w)
    out = []
    for w in order:
        n = hit[w]
        out.append("%s ×%d" % (w, n) if (with_count and n > 1) else w)
    return out


def member_equipment_names(member, checked_only=False):
    """按号位拉平装备名（可选只要勾选的）。"""
    out = []
    for s in (member.get("equipment") or []):
        nm = s.get("name") or ""
        if nm and (not checked_only or s.get("on", True)):
            out.append(nm)
        reps_on = list(s.get("rep_on") or [])
        for i, r in enumerate(s.get("rep") or []):
            if not r:
                continue
            if checked_only and not (i < len(reps_on) and reps_on[i]):
                continue
            out.append(r)
    return out


def save_user_preset(preset):
    """把一套预设的可编辑字段写到用户覆盖文件。"""
    data = {}
    try:
        with open(_USER_PATH, encoding="utf-8") as f:
            data = json.load(f) or {}
    except Exception:
        data = {}
    data[str(preset.get("id"))] = {
        "name": preset.get("name") or "",
        "world": preset.get("world") or "",
        "equipment": list(preset.get("equipment") or []),
        "flash": list(preset.get("flash") or []),
        "deck_code": preset.get("deck_code") or "",
        "note": preset.get("note") or "",
        "members": [_member_override(m) for m in (preset.get("members") or [])],
    }
    os.makedirs(os.path.dirname(_USER_PATH), exist_ok=True)
    tmp = _USER_PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    os.replace(tmp, _USER_PATH)
    return True


def reset_user_presets():
    try:
        if os.path.exists(_USER_PATH):
            os.remove(_USER_PATH)
        return True
    except Exception:
        return False


def filter_presets(rows, query):
    q = (query or "").strip().lower()
    if not q:
        return list(rows)
    keys = [k for k in q.split() if k]
    out = []
    for r in rows:
        hay = " ".join([
            str(r.get("name") or ""), str(r.get("world") or ""),
            str(r.get("title") or ""), str(r.get("desc") or ""),
            " ".join(str(m.get("name") or "") for m in r.get("members") or []),
            " ".join(str(x) for x in r.get("equipment") or []),
            " ".join(str(x) for x in r.get("flash") or []),
            str(r.get("tier") or ""),
        ]).lower()
        if all(k in hay for k in keys):
            out.append(r)
    return out


def _fmt_date(ts):
    import datetime
    try:
        return datetime.datetime.fromtimestamp(int(ts)).strftime("%m/%d")
    except Exception:
        return ""


# ---------------- 在线爬取（后台线程 + 主线程轮询，不碰 Qt 线程池） ----------------

class CrawlJob:
    """把 gk_live_fetch.crawl() 放到普通 daemon 线程里跑。

    线程里只做网络 + 写 json + 往 Queue 塞消息；Qt 控件一律留在主线程，
    QTimer 每 120ms 把队列取空后回调。和 image_jobs.ImageLoader 同一套模式，
    规避本应用里 QThreadPool/跨线程 Signal 触发的 Qt 原生崩溃。
    """

    def __init__(self, widget, on_message, interval_ms=120):
        from PySide6.QtCore import QTimer

        self._queue = __import__("queue").Queue()
        self._stop = __import__("threading").Event()
        self._on_message = on_message
        self._closed = False
        self._running = False
        self.timer = QTimer(widget)
        self.timer.setInterval(interval_ms)
        self.timer.timeout.connect(self._drain)

    @property
    def running(self):
        return self._running

    def start(self, force=False):
        if self._closed or self._running:
            return False
        import threading

        self._stop = threading.Event()
        self._running = True
        self.timer.start()
        threading.Thread(
            target=self._run, args=(bool(force), self._stop), daemon=True
        ).start()
        return True

    def request_stop(self):
        self._stop.set()

    def close(self):
        self._closed = True
        try:
            self._stop.set()
            self.timer.stop()
        except Exception:
            pass

    def _run(self, force, stop):
        try:
            import gk_live_fetch

            def say(msg):
                self._queue.put(("progress", str(msg)))

            result = gk_live_fetch.crawl(
                force=force, progress=say, should_stop=stop.is_set)
            self._queue.put(("done", result))
        except Exception as exc:
            self._queue.put(("error", str(exc)))
        finally:
            self._queue.put(("finished",))

    def _drain(self):
        q = self._queue
        while True:
            try:
                msg = q.get_nowait()
            except Exception:
                return
            if self._closed:
                continue
            if msg and msg[0] == "finished":
                self._running = False
                self.timer.stop()
            try:
                self._on_message(msg)
            except Exception:
                pass


# ---------------- 界面 ----------------

def make_party_presets_callback(task, mode="chaos"):
    """「存档配置」按钮：打开阵容预设库。"""

    def _run():
        try:
            from PySide6.QtCore import Qt, QSize, QRect, QRectF, QTimer
            from PySide6.QtGui import QColor, QFont, QIcon, QPainter, QPainterPath, QPixmap
            from PySide6.QtWidgets import (
                QAbstractItemView, QCheckBox, QComboBox, QDialog, QGridLayout,
                QHBoxLayout, QLabel, QLineEdit, QListView, QListWidget,
                QListWidgetItem, QMessageBox, QPlainTextEdit, QPushButton,
                QScrollArea, QSplitter, QStyle, QStyledItemDelegate,
                QToolButton, QVBoxLayout, QWidget,
            )
        except Exception as exc:
            task.log_info("阵容预设：界面库不可用 %s" % exc)
            return

        import image_jobs

        rows = load_presets()
        if not rows:
            try:
                QMessageBox.information(
                    None, "阵容预设",
                    "没有找到内置阵容数据（party_presets.json）。\n"
                    "可以先用「批量导入卡组码」保存自己的方案。")
            except Exception:
                pass
            return

        # ---- 卡片绘制：头像三联 + 标题 + T0/日期 ----
        class CardDelegate(QStyledItemDelegate):
            def sizeHint(self, option, index):
                return QSize(_CARD_W, _CARD_H)

            def paint(self, painter, option, index):
                preset = index.data(Qt.ItemDataRole.UserRole)
                if not isinstance(preset, dict):
                    return
                painter.save()
                painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
                rect = QRectF(option.rect.adjusted(7, 7, -7, -7))
                selected = bool(option.state & QStyle.StateFlag.State_Selected)
                hover = bool(option.state & QStyle.StateFlag.State_MouseOver)

                border = QColor("#4f7cff") if selected else QColor("#e3e6ec")
                bg = QColor("#eef3ff") if selected else (
                    QColor("#fafbff") if hover else QColor("#ffffff"))
                path = QPainterPath()
                path.addRoundedRect(rect, 12, 12)
                painter.setPen(border)
                painter.setBrush(bg)
                painter.drawPath(path)

                # 头像区
                imgs = index.data(Qt.ItemDataRole.UserRole + 1) or []
                top = rect.top() + 10
                box = 58
                gap = 5
                total = box * 3 + gap * 2
                left = rect.left() + (rect.width() - total) / 2
                for i in range(3):
                    cell = QRectF(left + i * (box + gap), top, box, box)
                    clip = QPainterPath()
                    clip.addRoundedRect(cell, 9, 9)
                    painter.save()
                    painter.setClipPath(clip)
                    pix = imgs[i] if i < len(imgs) else None
                    if pix is None or pix.isNull():
                        painter.fillRect(cell, QColor("#eef1f6"))
                        name = ""
                        mem = preset.get("members") or []
                        if i < len(mem):
                            name = str(mem[i].get("name") or "")[:1]
                        if name:
                            painter.setPen(QColor("#9aa1b0"))
                            f = QFont()
                            f.setPointSize(16)
                            painter.setFont(f)
                            painter.drawText(cell, Qt.AlignmentFlag.AlignCenter, name)
                    else:
                        scaled = pix.scaled(
                            int(box), int(box),
                            Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                            Qt.TransformationMode.SmoothTransformation)
                        painter.drawPixmap(
                            int(cell.left() - (scaled.width() - box) / 2),
                            int(cell.top() - (scaled.height() - box) / 2),
                            scaled)
                    painter.restore()

                # 标题（最多两行）
                text_rect = QRectF(rect.left() + 11, top + box + 8,
                                   rect.width() - 22, 36)
                painter.setPen(QColor("#1f2430"))
                f = QFont()
                f.setPointSize(10)
                f.setBold(True)
                painter.setFont(f)
                fm = painter.fontMetrics()
                title = str(preset.get("name") or "")
                width = int(text_rect.width())
                cut = 0
                while cut < len(title) and fm.horizontalAdvance(title[:cut + 1]) <= width:
                    cut += 1
                # 第二行只剩一两个字很难看，把第一行最后几个字挪下去
                if 0 < len(title) - cut <= 2 and cut > 3:
                    cut -= 3 - (len(title) - cut)
                line1 = title[:cut]
                rest = title[cut:]
                if rest and fm.horizontalAdvance(rest) > width:
                    rest = fm.elidedText(rest, Qt.TextElideMode.ElideRight, width)
                painter.drawText(QRectF(text_rect.left(), text_rect.top(),
                                        text_rect.width(), 18),
                                 Qt.AlignmentFlag.AlignLeft, line1)
                if rest:
                    painter.setPen(QColor("#5a6270"))
                    painter.drawText(QRectF(text_rect.left(), text_rect.top() + 19,
                                            text_rect.width(), 18),
                                     Qt.AlignmentFlag.AlignLeft, rest)

                # 底部徽章：T0 + 日期 + 点赞
                by = rect.bottom() - 26
                badge = QRectF(rect.left() + 12, by, 34, 19)
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(QColor("#ff5a3c"))
                painter.drawRoundedRect(badge, 9, 9)
                painter.setPen(QColor("#ffffff"))
                f2 = QFont()
                f2.setPointSize(8)
                f2.setBold(True)
                painter.setFont(f2)
                painter.drawText(badge, Qt.AlignmentFlag.AlignCenter,
                                 str(preset.get("tier") or "T?"))

                painter.setPen(QColor("#7b8291"))
                f3 = QFont()
                f3.setPointSize(8)
                painter.setFont(f3)
                painter.drawText(
                    QRectF(badge.right() + 8, by, 70, 19),
                    Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                    "%s更新" % _fmt_date(preset.get("updated")))
                likes = int(preset.get("likes") or 0)
                painter.drawText(
                    QRectF(rect.right() - 60, by, 48, 19),
                    Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight,
                    "♥ %d" % likes)
                painter.restore()

        dlg = QDialog()
        dlg.setWindowTitle("存档配置 · 阵容预设库")
        dlg.resize(1200, 830)
        dlg.setStyleSheet(
            "QDialog{background:#f5f6fa;}"
            "QLabel#h1{font-size:17px;font-weight:700;color:#1f2430;}"
            "QLabel#sub{color:#7b8291;font-size:12px;}"
            "QLabel#field{color:#5a6270;font-size:12px;}"
            "QLineEdit,QPlainTextEdit,QComboBox{background:#ffffff;border:1px solid #e3e6ec;"
            "border-radius:8px;padding:6px 8px;color:#1f2430;}"
            "QLineEdit:focus,QPlainTextEdit:focus,QComboBox:focus{border:1px solid #4f7cff;}"
            "QPushButton{background:#ffffff;border:1px solid #dfe3ea;border-radius:8px;"
            "padding:7px 14px;color:#2a3040;}"
            "QPushButton:hover{border:1px solid #4f7cff;color:#3559c7;}"
            "QPushButton#primary{background:#4f7cff;border:1px solid #4f7cff;color:#ffffff;font-weight:600;}"
            "QPushButton#primary:hover{background:#3f6bef;}"
            "QListWidget#cards{background:transparent;border:none;}"
            "QScrollArea#eqbox{background:#ffffff;border:1px solid #e3e6ec;border-radius:8px;}"
            "QToolButton#member{background:#ffffff;border:2px solid #e6e9ef;border-radius:12px;"
            "padding:5px 2px 3px 2px;color:#2a3040;font-size:12px;}"
            "QToolButton#member:hover{border:2px solid #b9c9ff;background:#f7f9ff;}"
            "QToolButton#member:checked{background:#eef3ff;border:2px solid #4f7cff;"
            "color:#2c46a8;font-weight:600;}"
            "QLabel#sec{color:#1f2430;font-size:13px;font-weight:600;}"
            "QLabel#slot{color:#7b8291;font-size:11px;font-weight:600;}"
            "QLabel#keep{color:#18864b;font-size:12px;padding:1px 2px;}"
            "QLabel#remove{color:#c0392b;font-size:12px;padding:1px 2px;}"
            "QLabel#hint{color:#8a92a3;font-size:11px;}"
            "QLabel#tagon{color:#4f7cff;font-size:11px;font-weight:600;}"
            "QCheckBox{color:#2a3040;font-size:12px;spacing:6px;}"
            "QCheckBox::indicator{width:14px;height:14px;border:1px solid #cfd5e0;"
            "border-radius:4px;background:#ffffff;}"
            "QCheckBox::indicator:checked{background:#4f7cff;border:1px solid #4f7cff;}"
            "QSplitter::handle{background:transparent;width:10px;}"
            "QScrollBar:vertical{background:transparent;width:8px;margin:2px;}"
            "QScrollBar::handle:vertical{background:#d7dbe4;border-radius:4px;min-height:24px;}"
            "QScrollBar::add-line,QScrollBar::sub-line{height:0;}"
        )
        root = QVBoxLayout(dlg)
        root.setContentsMargins(16, 14, 16, 14)
        root.setSpacing(10)

        head = QHBoxLayout()
        title_box = QVBoxLayout()
        h1 = QLabel("阵容预设 · 存档配置")
        h1.setObjectName("h1")
        sub = QLabel("来自 gamekee 阵容广场（2026-11 及以后更新的 %d 套）" % len(rows))
        sub.setObjectName("sub")
        title_box.addWidget(h1)
        title_box.addWidget(sub)
        head.addLayout(title_box)
        head.addStretch(1)
        crawl_status = QLabel("")
        crawl_status.setObjectName("hint")
        head.addWidget(crawl_status)
        search = QLineEdit()
        search.setPlaceholderText("搜索：阵容名 / 角色 / 世界 / 装备")
        search.setFixedWidth(280)
        head.addWidget(search)
        root.addLayout(head)

        split = QSplitter(Qt.Orientation.Horizontal)
        root.addWidget(split, 1)

        cards = QListWidget()
        cards.setObjectName("cards")
        cards.setViewMode(QListView.ViewMode.IconMode)
        cards.setResizeMode(QListView.ResizeMode.Adjust)
        cards.setMovement(QListView.Movement.Static)
        cards.setSpacing(6)
        cards.setUniformItemSizes(True)
        cards.setItemDelegate(CardDelegate(cards))
        cards.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        cards.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        split.addWidget(cards)

        panel = QWidget()
        panel_lay = QVBoxLayout(panel)
        panel_lay.setContentsMargins(4, 0, 0, 0)
        panel_lay.setSpacing(8)

        name_edit = QLineEdit()
        name_edit.setPlaceholderText("配置名字")
        f = QFont()
        f.setPointSize(12)
        f.setBold(True)
        name_edit.setFont(f)
        name_edit.setMinimumHeight(34)
        panel_lay.addWidget(name_edit)

        meta = QLabel("")
        meta.setObjectName("sub")
        panel_lay.addWidget(meta)

        world_row = QHBoxLayout()
        lb_world = QLabel("世界")
        lb_world.setObjectName("field")
        lb_world.setFixedWidth(64)
        world = QComboBox()
        world.setEditable(True)
        world.addItems([""] + list(_TIERS))
        world_row.addWidget(lb_world)
        world_row.addWidget(world, 1)
        panel_lay.addLayout(world_row)

        mem_head = QHBoxLayout()
        members_lb = QLabel("角色 · 点一个来刷")
        members_lb.setObjectName("field")
        mem_head.addWidget(members_lb)
        mem_head.addStretch(1)
        mem_pick = QLabel("")
        mem_pick.setObjectName("tagon")
        mem_head.addWidget(mem_pick)
        panel_lay.addLayout(mem_head)

        members_bar = QWidget()
        members_row = QHBoxLayout(members_bar)
        members_row.setContentsMargins(0, 0, 0, 0)
        members_row.setSpacing(8)
        panel_lay.addWidget(members_bar)

        eq_head = QHBoxLayout()
        eq_lb = QLabel("要刷的装备")
        eq_lb.setObjectName("sec")
        eq_head.addWidget(eq_lb)
        eq_head.addStretch(1)
        eq_count = QLabel("")
        eq_count.setObjectName("sub")
        eq_head.addWidget(eq_count)
        panel_lay.addLayout(eq_head)

        eq_box = QWidget()
        eq_box.setStyleSheet("background:#ffffff;")
        eq_grid = QGridLayout(eq_box)
        eq_grid.setContentsMargins(8, 6, 8, 6)
        eq_grid.setHorizontalSpacing(10)
        eq_grid.setVerticalSpacing(3)
        eq_holder = QScrollArea()
        eq_holder.setObjectName("eqbox")
        eq_holder.setWidgetResizable(True)
        eq_holder.setFixedHeight(106)
        eq_holder.setWidget(eq_box)
        panel_lay.addWidget(eq_holder)
        eq_checks = []
        eq_widgets = []     # (slot_index, "main"/"rep", rep_index, checkbox)

        flash_head = QHBoxLayout()
        flash_lb = QLabel("卡牌闪光")
        flash_lb.setObjectName("sec")
        flash_head.addWidget(flash_lb)
        flash_head.addStretch(1)
        flash_count = QLabel("")
        flash_count.setObjectName("sub")
        flash_head.addWidget(flash_count)
        panel_lay.addLayout(flash_head)

        flash = QPlainTextEdit()
        flash.setPlaceholderText("这个角色要刷的闪光词条，每行一条")
        flash.setMaximumHeight(72)
        panel_lay.addWidget(flash)

        deck_head = QHBoxLayout()
        deck_lb = QLabel("出牌顺序 · 卡组")
        deck_lb.setObjectName("sec")
        deck_head.addWidget(deck_lb)
        deck_head.addStretch(1)
        deck_count = QLabel("")
        deck_count.setObjectName("sub")
        deck_head.addWidget(deck_count)
        panel_lay.addLayout(deck_head)

        deck_cards = QListWidget()
        deck_cards.setObjectName("deckcards")
        deck_cards.setViewMode(QListView.ViewMode.IconMode)
        deck_cards.setFlow(QListView.Flow.LeftToRight)
        deck_cards.setWrapping(False)
        deck_cards.setResizeMode(QListView.ResizeMode.Adjust)
        deck_cards.setMovement(QListView.Movement.Static)
        deck_cards.setSpacing(6)
        deck_cards.setIconSize(QSize(50, 74))
        deck_cards.setFixedHeight(96)
        deck_cards.setHorizontalScrollMode(
            QAbstractItemView.ScrollMode.ScrollPerPixel)
        deck_cards.setVerticalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        deck_cards.setStyleSheet(
            "#deckcards{background:#ffffff;border:1px solid #e3e6ec;"
            "border-radius:8px;padding:4px;}"
            "#deckcards::item{background:#f7f8fb;border:1px solid #e6e9ef;"
            "border-radius:6px;margin:2px;}")
        panel_lay.addWidget(deck_cards)

        # 基础牌库 8 张：起始4 + 闪光4，标出哪些保留、哪些要移除。
        base_head = QHBoxLayout()
        base_lb = QLabel("基础牌库 · 起始4 / 闪光4")
        base_lb.setObjectName("sec")
        base_head.addWidget(base_lb)
        base_head.addStretch(1)
        base_count = QLabel("")
        base_count.setObjectName("sub")
        base_head.addWidget(base_count)
        panel_lay.addLayout(base_head)

        base_box = QWidget()
        base_box.setStyleSheet("background:#ffffff;border:1px solid #e3e6ec;"
                               "border-radius:8px;")
        base_grid = QGridLayout(base_box)
        base_grid.setContentsMargins(8, 5, 8, 5)
        base_grid.setHorizontalSpacing(8)
        base_grid.setVerticalSpacing(2)
        panel_lay.addWidget(base_box)
        base_labels = []

        code_row = QHBoxLayout()
        code_lb = QLabel("卡组码")
        code_lb.setObjectName("field")
        code_lb.setFixedWidth(64)
        code = QLineEdit()
        code.setPlaceholderText("这个角色的卡组码（游戏内「存储数据」复制，没有就留空）")
        code_row.addWidget(code_lb)
        code_row.addWidget(code, 1)
        panel_lay.addLayout(code_row)

        note_lb = QLabel("备注 / 打法")
        note_lb.setObjectName("field")
        panel_lay.addWidget(note_lb)
        note = QPlainTextEdit()
        note.setPlaceholderText("阵容说明、操作要点")
        note.setMinimumHeight(96)
        panel_lay.addWidget(note, 1)

        split.addWidget(panel)
        split.setStretchFactor(0, 1)
        split.setStretchFactor(1, 1)
        split.setSizes([470, 700])

        btns = QHBoxLayout()
        save_btn = QPushButton("保存修改")
        apply_btn = QPushButton("应用为本地配置")
        apply_btn.setObjectName("primary")
        web_btn = QPushButton("打开原网页")
        batch_btn = QPushButton("批量导入卡组码")
        reset_btn = QPushButton("恢复默认")
        crawl_btn = QPushButton("爬取最新阵容")
        crawl_btn.setToolTip(
            "在线从 gamekee 阵容广场抓取最新/新增阵容，重建内置预设库；"
            "运行中不影响已保存的本地方案")
        close_btn = QPushButton("关闭")
        btns.addWidget(reset_btn)
        btns.addWidget(crawl_btn)
        btns.addStretch(1)
        btns.addWidget(web_btn)
        btns.addWidget(batch_btn)
        btns.addWidget(save_btn)
        btns.addWidget(apply_btn)
        btns.addWidget(close_btn)
        root.addLayout(btns)

        state = {"current": None, "dirty": False, "members": [], "idx": 0}
        pixmaps = {}      # content_id -> QPixmap
        member_widgets = []   # (content_id, QToolButton)

        def _chip_icon(name, cid):
            """头像图标：没下载完先用首字占位。"""
            pix = pixmaps.get(cid)
            if pix is not None and not pix.isNull():
                return QIcon(pix.scaled(
                    58, 58, Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                    Qt.TransformationMode.SmoothTransformation))
            ph = QPixmap(58, 58)
            ph.fill(QColor("#e9edf5"))
            painter = QPainter(ph)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            painter.setPen(QColor("#9aa1b0"))
            f = QFont()
            f.setPointSize(17)
            painter.setFont(f)
            painter.drawText(QRect(0, 0, 58, 58), Qt.AlignmentFlag.AlignCenter,
                             (name or "?")[:1])
            painter.end()
            return QIcon(ph)

        def _card_icon(c):
            """卡图占位：费用 + 首字，等图片到了再替换。"""
            nm = str(c.get("name") or "?")
            cost = str(c.get("cost") or "0")
            ph = QPixmap(50, 74)
            ph.fill(QColor("#eef1f6"))
            painter = QPainter(ph)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            painter.setPen(QColor("#9aa1b0"))
            f = QFont()
            f.setPointSize(14)
            painter.setFont(f)
            painter.drawText(QRect(2, 2, 16, 16), Qt.AlignmentFlag.AlignCenter, cost)
            f.setPointSize(11)
            painter.setFont(f)
            painter.drawText(QRect(0, 24, 50, 28), Qt.AlignmentFlag.AlignCenter, nm[:2])
            painter.end()
            return QIcon(ph)

        def on_image(msg):
            if not msg or msg[0] != "image":
                return
            key, path = msg[1], msg[2]
            if not path or not os.path.exists(path):
                return
            pix = QPixmap(path)
            if pix.isNull():
                return
            pixmaps[key] = pix
            # 更新卡片
            for i in range(cards.count()):
                item = cards.item(i)
                pre = item.data(Qt.ItemDataRole.UserRole) or {}
                imgs = []
                changed = False
                for m in pre.get("members") or []:
                    cid = str(m.get("content_id") or "")
                    p = pixmaps.get(cid)
                    imgs.append(p)
                    if cid == key:
                        changed = True
                if imgs and any(p is not None for p in imgs):
                    item.setData(Qt.ItemDataRole.UserRole + 1, imgs)
            # 更新出牌顺序缩略图（key 形如 card:673）
            for i in range(deck_cards.count()):
                item = deck_cards.item(i)
                if str(item.data(Qt.ItemDataRole.UserRole + 3) or "") != str(key):
                    continue
                item.setIcon(QIcon(pix.scaled(
                    50, 74, Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                    Qt.TransformationMode.SmoothTransformation)))
            # 更新右侧角色小卡头像
            for cid, btn in member_widgets:
                if cid == key:
                    try:
                        btn.setIcon(_chip_icon(str(btn.property("member_name") or ""), cid))
                    except RuntimeError:
                        pass
            cards.viewport().update()

        loader = image_jobs.ImageLoader(dlg, on_image)

        def refresh_cards():
            cards.clear()
            for pre in filter_presets(rows, search.text()):
                item = QListWidgetItem()
                item.setData(Qt.ItemDataRole.UserRole, pre)
                item.setSizeHint(QSize(_CARD_W, _CARD_H))
                cards.addItem(item)
            sub.setText(
                "来自 gamekee 阵容广场（2026-11 及以后更新的 %d 套）· 当前显示 %d 套"
                " · 先选阵容，再点角色头像选要刷的那一个" % (len(rows), cards.count()))
            if cards.count():
                cards.setCurrentRow(0)

        def render_members():
            while members_row.count():
                item = members_row.takeAt(0)
                wdg = item.widget() if item is not None else None
                if wdg is not None:
                    wdg.setParent(None)
                    wdg.deleteLater()
            member_widgets.clear()
            for i, m in enumerate(state["members"]):
                cid = str(m.get("content_id") or "")
                name = str(m.get("name") or "")
                btn = QToolButton()
                btn.setObjectName("member")
                btn.setText(name or "?")
                btn.setCheckable(True)
                btn.setAutoExclusive(True)
                btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextUnderIcon)
                btn.setIconSize(QSize(58, 58))
                btn.setIcon(_chip_icon(name, cid))
                btn.setFixedSize(100, 106)
                btn.setCursor(Qt.CursorShape.PointingHandCursor)
                btn.setToolTip("点这里 → 只看/只套用 %s 的装备和卡牌" % (name or "该角色"))
                btn.setProperty("member_name", name)
                if i == state["idx"]:
                    btn.setChecked(True)
                btn.clicked.connect(lambda _=False, k=i: pick_member(k))
                members_row.addWidget(btn)
                member_widgets.append((cid, btn))
                url = str(m.get("image") or "")
                if url and cid and cid not in pixmaps:
                    loader.fetch("operator", url, cid)
            members_row.addStretch(1)

        def render_spin():
            mems = state["members"]
            if not mems:
                return
            i = max(0, min(int(state["idx"]), len(mems) - 1))
            state["idx"] = i
            mem = mems[i]
            name = mem.get("name") or "该角色"
            eq_lb.setText("要刷的装备 · %s" % name)
            flash_lb.setText("卡牌闪光 · %s" % name)
            mem_pick.setText("当前角色：%s" % name)
            apply_btn.setToolTip(
                "立即把「%s」写进当前配置并刷新界面：主战员=该角色，"
                "装备用该角色的 1/2/3 号位，卡组用该角色的出牌顺序，"
                "并写入基础牌库推导出的「移除卡牌列表」" % name)
            save_btn.setToolTip("三位角色可分别改装备/闪光/卡组；基础牌库8张与移除列表会一起存")

            while eq_grid.count():
                item = eq_grid.takeAt(0)
                wdg = item.widget() if item is not None else None
                if wdg is not None:
                    wdg.setParent(None)
                    wdg.deleteLater()
            eq_checks.clear()
            eq_widgets.clear()
            slots = mem.get("equipment") or []
            for col, s in enumerate(slots):
                head = QLabel("%d号位" % int(s.get("slot") or (col + 1)))
                head.setObjectName("slot")
                head.setFixedHeight(16)
                head.setAlignment(Qt.AlignmentFlag.AlignLeft
                                  | Qt.AlignmentFlag.AlignVCenter)
                eq_grid.addWidget(head, 0, col)
                row = 1
                nm = s.get("name") or "（空）"
                cb = QCheckBox(nm if len(nm) <= 9 else nm[:9] + "…")
                cb.setToolTip(nm)
                cb.setProperty("full_name", nm)
                cb.setChecked(bool(s.get("on", True)))
                cb.setEnabled(bool(s.get("name")))
                eq_grid.addWidget(cb, row, col)
                eq_checks.append(cb)
                eq_widgets.append((col, "main", 0, cb))
                row += 1
                rep_on = list(s.get("rep_on") or [])
                for k, r in enumerate(s.get("rep") or []):
                    rcb = QCheckBox()
                    txt = "备 · " + str(r)
                    rcb.setText(txt if len(txt) <= 11 else txt[:11] + "…")
                    rcb.setToolTip("备选装备：%s（勾上才算要刷）" % r)
                    rcb.setProperty("full_name", r)
                    rcb.setChecked(bool(k < len(rep_on) and rep_on[k]))
                    rcb.setStyleSheet("color:#7b8291;")
                    eq_grid.addWidget(rcb, row, col)
                    eq_checks.append(rcb)
                    eq_widgets.append((col, "rep", k, rcb))
                    row += 1
            for col in range(max(3, len(slots))):
                eq_grid.setColumnStretch(col, 1)
            eq_grid.setRowStretch(0, 0)
            eq_grid.setRowStretch(eq_grid.rowCount(), 1)   # 内容顶部对齐
            reps = sum(len(s.get("rep") or []) for s in slots)
            eq_count.setText("%d 个号位%s" % (
                len(slots), ("· %d 件备选可勾" % reps) if reps else ""))

            lines = member_flash_lines(mem, with_count=False)
            flash.setPlainText("\n".join(lines))
            flash_count.setText("%d 条词条" % len(lines))

            # 出牌顺序：缩略图 + 张数，提示里带效果与闪光词条。
            while deck_cards.count():
                deck_cards.takeItem(0)
            deck_cards.clear()
            dseen = set()
            for c in (mem.get("cards") or []):
                if not isinstance(c, dict):
                    continue
                nm = str(c.get("name") or "").strip()
                if not nm:
                    continue
                gid = str(c.get("gid") or "")
                cnt = max(1, int(c.get("count") or 1))
                item = QListWidgetItem()
                item.setIcon(_card_icon(c))
                item.setText(("×%d " % cnt) + (nm if len(nm) <= 5 else nm[:5] + "…"))
                item.setTextAlignment(Qt.AlignmentFlag.AlignHCenter
                                      | Qt.AlignmentFlag.AlignBottom)
                tip = "%s · %d 张" % (nm, cnt)
                if c.get("desc"):
                    tip += "\n效果：" + str(c["desc"])[:120]
                if c.get("flash"):
                    tip += "\n闪光：" + "、".join(str(x) for x in c["flash"])
                item.setToolTip(tip)
                item.setData(Qt.ItemDataRole.UserRole + 3, "card:" + gid)
                deck_cards.addItem(item)
                url = str(c.get("image") or "")
                key = "card:" + gid
                if url and gid and key not in dseen:
                    dseen.add(key)
                    if key not in pixmaps:
                        loader.fetch("gkcard", url, key)
            dtotal = sum(max(1, int(c.get("count") or 1))
                         for c in (mem.get("cards") or [])
                         if isinstance(c, dict))
            deck_count.setText("%d 种 / %d 张" % (deck_cards.count(), dtotal))

            # 基础牌库：起始/闪光分两列，绿色=这套构筑保留，红色=局内要移除。
            while base_grid.count():
                item = base_grid.takeAt(0)
                wdg = item.widget() if item is not None else None
                if wdg is not None:
                    wdg.setParent(None)
                    wdg.deleteLater()
            base_labels.clear()
            base_lines = member_base_lines(mem)
            removed_names = []
            for row, (grp, nm, kept) in enumerate(base_lines):
                lab = QLabel(("✓ " if kept else "✗ ") + nm)
                lab.setObjectName("keep" if kept else "remove")
                lab.setToolTip(
                    "%s · %s（%s）" % (grp, nm, "这套构筑保留" if kept else "这套构筑不用，局内要移除"))
                base_grid.addWidget(lab, row // 2, row % 2)
                base_labels.append(lab)
                if not kept:
                    removed_names.append(nm)
            for col in range(2):
                base_grid.setColumnStretch(col, 1)
            if base_lines:
                base_count.setText("移除 %d 张" % len(removed_names))
                base_box.setToolTip(
                    "基础牌库 8 张 = 起始4 + 闪光4；\n"
                    "✓ 保留：这套构筑要用\n"
                    "✗ 移除：局内「移除卡牌」时优先删这些\n\n"
                    "要移除：" + ("、".join(removed_names) or "无"))
            else:
                base_count.setText("无数据")
                base_box.setToolTip("这套阵容没有抓到该角色的基础牌库")

            code.setText(mem.get("deck_code") or "")
            code.setPlaceholderText(
                "没有卡组码也没关系：上面的卡组会直接写进配置"
                if not mem.get("deck_code")
                else "这个角色的卡组码（改坏了可以点「打开原网页」对照）")

        def load_current():
            pre = state["current"]
            if not pre:
                return
            state["members"] = [make_member_state(m)
                                for m in (pre.get("members") or [])
                                if isinstance(m, dict)]
            state["idx"] = 0
            name_edit.setText(pre.get("name") or "")
            world.setCurrentText(pre.get("world") or "")
            note.setPlainText(pre.get("note") or pre.get("desc") or "")
            v = int(pre.get("views") or 0)
            lk = int(pre.get("likes") or 0)
            meta.setText("%s · 更新 %s · 浏览 %d · 点赞 %d · %s"
                         % (pre.get("tier") or "-", _fmt_date(pre.get("updated")),
                            v, lk, pre.get("author") or "匿名"))
            render_members()
            render_spin()
            state["dirty"] = False
            save_btn.setText("保存修改")

        def on_select():
            item = cards.currentItem()
            if not item:
                return
            state["current"] = item.data(Qt.ItemDataRole.UserRole)
            load_current()

        def pull_member():
            """把界面上的勾选/文本写回当前角色的工作副本。"""
            mems = state["members"]
            if not mems or not (0 <= int(state["idx"]) < len(mems)):
                return
            mem = mems[int(state["idx"])]
            for sidx, kind, ridx, cb in eq_widgets:
                if sidx >= len(mem["equipment"]):
                    continue
                s = mem["equipment"][sidx]
                if kind == "main":
                    s["on"] = cb.isChecked()
                elif ridx < len(s["rep_on"]):
                    s["rep_on"][ridx] = cb.isChecked()
            mem["flash"] = [ln.strip() for ln in flash.toPlainText().splitlines()
                            if ln.strip()]
            mem["deck_code"] = code.text().strip()

        def pick_member(k):
            if k == state["idx"]:
                return
            pull_member()
            state["idx"] = k
            render_spin()

        def collect():
            pull_member()
            pre = dict(state["current"] or {})
            pre["name"] = name_edit.text().strip() or pre.get("title") or "未命名阵容"
            pre["world"] = world.currentText().strip()
            pre["note"] = note.toPlainText().strip()
            pre["members"] = [_member_override(m) for m in state["members"]]
            eq_all, fl_all = [], []
            for m in pre["members"]:
                eq_all.extend(member_equipment_names(m))
                fl_all.extend(m["flash"])
            pre["equipment"] = eq_all
            pre["flash"] = fl_all
            return pre

        def on_save():
            if not state["current"]:
                return
            pre = collect()
            try:
                save_user_preset(pre)
            except Exception as exc:
                QMessageBox.warning(dlg, "保存失败", str(exc))
                return
            # 同步回内存与卡片
            for i in range(cards.count()):
                item = cards.item(i)
                p = item.data(Qt.ItemDataRole.UserRole)
                if str(p.get("id")) == str(pre.get("id")):
                    item.setData(Qt.ItemDataRole.UserRole, pre)
                    break
            for i, r in enumerate(rows):
                if str(r.get("id")) == str(pre.get("id")):
                    rows[i] = pre
                    break
            state["current"] = pre
            save_btn.setText("已保存 ✓")
            cards.viewport().update()
            task.log_info("阵容预设：保存 %s" % pre.get("name"))

        def on_apply():
            if not state["current"]:
                return
            pre = collect()
            mems = state["members"]
            if not mems:
                return
            idx = max(0, min(int(state["idx"]), len(mems) - 1))
            mem = mems[idx]
            try:
                import config_io
            except Exception as exc:
                QMessageBox.warning(dlg, "配置不可用", str(exc))
                return
            try:
                base = config_io._current_config_snapshot(task)
            except Exception as exc:
                QMessageBox.warning(dlg, "读取当前配置失败", str(exc))
                return
            profile = json.loads(json.dumps(base, ensure_ascii=False))
            applied = []

            main_name = mem.get("name") or ""
            if main_name and "刷存档主战员" in profile:
                profile["刷存档主战员"] = main_name
                applied.append("刷存档主战员 → %s" % main_name)

            slot_note = []
            for s in mem.get("equipment") or []:
                slot = int(s.get("slot") or 0)
                if slot <= 0:
                    continue
                names = []
                if s.get("on", True) and s.get("name"):
                    names.append(s["name"])
                rep_on = list(s.get("rep_on") or [])
                for i, r in enumerate(s.get("rep") or []):
                    if r and i < len(rep_on) and rep_on[i]:
                        names.append(r)
                key = "装备%d号位优先级" % slot
                if not names:
                    continue
                if key in profile:
                    profile[key] = names
                    slot_note.append("%d号位 %s" % (slot, " / ".join(names)))
                else:
                    applied.append("（当前配置没有「%s」，已跳过）" % key)
            if slot_note:
                applied.append("装备 → " + "；".join(slot_note))

            # 出牌顺序（gamekee 卡组）优先，卡组码存在时再用它覆盖，
            # 这样截图里看到的卡组一定会写进配置字段。
            deck_patch = member_deck_patch(mem)
            deck_note = []
            for key in ("闪光优先级", "闪光卡牌列表", "复制卡牌列表",
                        "需要冥想的卡牌", "移除卡牌列表",
                        # 补丁59：这张卡组里能拿到的奖励牌 + 记忆卡名也写进配置
                        "卡牌奖励优先级", "指定记忆卡牌", "指定记忆效果"):
                value = deck_patch.get(key)
                if not value or key not in profile:
                    continue
                if isinstance(value, list):
                    profile[key] = list(value)
                    deck_note.append("%s %d 条" % (key.replace("列表", ""), len(value)))
                else:
                    profile[key] = str(value)
                    deck_note.append("%s → %s" % (key, value))
            if deck_note:
                applied.append("出牌顺序 → " + "、".join(deck_note))
            if deck_patch.get("指定记忆卡牌"):
                applied.append("记忆卡只自动填卡名；同名多个效果变体请按需从库选「指定记忆效果」")

            code_text = (mem.get("deck_code") or "").strip()
            if code_text:
                try:
                    from deck_code_import import decode_code, build_config_patch
                    decoded = decode_code(code_text)
                    patch = build_config_patch(decoded)
                    if patch:
                        profile.update(patch)
                        applied.append("卡组码 → %d 张卡名（覆盖出牌顺序的卡牌字段）"
                                       % len(patch))
                except Exception as exc:
                    task.log_info("阵容预设：卡组码解析失败 %s" % exc)
                    applied.append("卡组码解析失败，保留出牌顺序写入的卡牌字段")
            elif not deck_note:
                applied.append("这个角色没有抓到卡组，卡牌配置字段保持原样")

            base_name = pre.get("name") or "阵容"
            name = ("%s · %s" % (base_name, main_name)) if main_name else base_name
            try:
                all_profiles = config_io._read_local_profiles(task) or {}
                mode_profiles = all_profiles.get(mode)
                if not isinstance(mode_profiles, dict):
                    mode_profiles = {}
                unique, suffix = name, 2
                while unique in mode_profiles:
                    unique = "%s#%d" % (name, suffix)
                    suffix += 1
                mode_profiles[unique] = profile
                all_profiles[mode] = mode_profiles
                ok = config_io._write_local_profiles(task, all_profiles)
            except Exception as exc:
                QMessageBox.warning(dlg, "写入失败", str(exc))
                return
            if not ok:
                QMessageBox.warning(dlg, "写入失败", "本地配置文件写入失败。")
                return
            # 立刻写进「当前配置」并刷新界面：不用再跑去「切换配置」加载一遍。
            refresh_note = ""
            try:
                if config_io._apply_local_profile(task, profile):
                    applied.append("已写入「当前配置」（立即生效）")
                    try:
                        n = config_io.refresh_task_config_widgets(task)
                    except Exception:
                        n = 0
                    if not n:
                        refresh_note = ("\n\n（没找到任务卡片自动刷新，数值已写进配置文件；"
                                        "切一下页面或重开就会显示）")
                else:
                    applied.append("写入当前配置失败，可再去「切换配置」手动加载")
            except Exception as exc:
                task.log_info("阵容预设：立即应用失败 %s" % exc)
                applied.append("写入当前配置失败，可再去「切换配置」手动加载")
            save_user_preset(pre)
            task.log_info("阵容预设：应用 %s（角色 %s）-> %s" % (name, main_name, applied))
            QMessageBox.information(
                dlg, "已应用",
                "已应用到当前配置，并保存为方案「%s」\n角色：%s\n\n%s%s"
                % (unique, main_name or "（未识别）",
                   "\n".join(applied) or "（无自动字段，仅保存备注）",
                   refresh_note))

        def on_web():
            pre = state["current"]
            if not pre or not pre.get("url"):
                return
            try:
                from PySide6.QtGui import QDesktopServices
                from PySide6.QtCore import QUrl
                QDesktopServices.openUrl(QUrl(pre["url"]))
            except Exception:
                pass

        def on_batch():
            try:
                from deck_code_import import make_batch_deck_import_callback
                make_batch_deck_import_callback(task, mode)()
            except Exception as exc:
                task.log_info("阵容预设：批量导入不可用 %s" % exc)

        def on_reset():
            if QMessageBox.question(
                    dlg, "恢复默认",
                    "将清除你改过的阵容名字/世界/各角色装备/闪光/卡组码，恢复内置数据。继续？"
            ) != QMessageBox.StandardButton.Yes:
                return
            reset_user_presets()
            rows[:] = load_presets()
            refresh_cards()

        def on_crawl_message(msg):
            kind = msg[0]
            if kind == "progress":
                crawl_status.setText(str(msg[1])[:90])
                return
            crawl_btn.setEnabled(True)
            crawl_status.setText("")
            if kind == "error":
                QMessageBox.warning(dlg, "爬取失败", str(msg[1]))
                task.log_info("阵容预设：爬取失败 %s" % msg[1])
                return
            if kind != "done":
                return
            result = msg[1] or {}
            # 重建后重新读盘：保留 assets/party_presets_user.json 里的本地覆盖。
            rows[:] = load_presets()
            refresh_cards()
            task.log_info("阵容预设：在线爬取 %s" % result.get("message"))
            QMessageBox.information(
                dlg, "爬取完成",
                "%s\n\n内置预设已更新，本地保存的修改（名字/装备/闪光/卡组码）仍会保留。"
                % result.get("message"))

        crawl_job = CrawlJob(dlg, on_crawl_message)

        def on_crawl():
            if crawl_job.running:
                return
            crawl_btn.setEnabled(False)
            crawl_status.setText("正在连接 gamekee…")
            crawl_job.start(force=False)

        cards.currentItemChanged.connect(lambda *_: on_select())
        search.textChanged.connect(lambda _: refresh_cards())
        name_edit.textEdited.connect(lambda _: save_btn.setText("保存修改"))
        save_btn.clicked.connect(on_save)
        apply_btn.clicked.connect(on_apply)
        web_btn.clicked.connect(on_web)
        batch_btn.clicked.connect(on_batch)
        reset_btn.clicked.connect(on_reset)
        crawl_btn.clicked.connect(on_crawl)
        close_btn.clicked.connect(dlg.reject)

        refresh_cards()
        try:
            dlg.exec()
        finally:
            loader.close()
            crawl_job.close()

    return _run
