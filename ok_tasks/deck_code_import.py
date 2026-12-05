"""游戏内 CZN 卡组码（BP4）离线导入 -> 自动生成本模式的卡组配置。

数据来源（全部为随脚本附带的新增文件，不修改任何原有逻辑）：

* ``czn_deckcode/``            BP4 解码器，纯标准库、完全离线
* ``deck_code_catalog.json``   卡牌目录：槽位/变体 ID -> 简体卡名、效果、神闪词条
                               （2026-11-16 起由 BWIKI 卡组模拟器数据源重建，
                                卡名与游戏卡面一致；见 dev 工作区 wiki_card_db.py）
* ``deck_code_names.json``     目录未收录角色的截图补名表
* ``deck_code_legacy_aliases.json`` 旧目录卡名 -> 新卡名（兼容老配置）

只有用户在配置页点击「导入游戏卡组码」时才会调用本模块；任何异常都只影响
这一次导入，不会让主任务加载失败或中断挂机。
"""
from __future__ import annotations

import json
import os
import re
import shutil
import sys
import time
from pathlib import Path

_FOLDER = Path(__file__).resolve().parent
if str(_FOLDER) not in sys.path:
    sys.path.insert(0, str(_FOLDER))

_CATALOG = None
_OVERRIDES = None

# 允许写入的配置字段（必须存在于 ChaosMode.default_config，且是列表类型）
_ALLOWED_KEYS = (
    "闪光优先级",
    "闪光卡牌列表",
    "复制卡牌列表",
    "需要冥想的卡牌",
    "卡牌奖励优先级",
)


def _load_json(name):
    try:
        data = json.loads((_FOLDER / name).read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def catalog():
    global _CATALOG
    if _CATALOG is None:
        _CATALOG = _load_json("deck_code_catalog.json")
    return _CATALOG


def overrides():
    global _OVERRIDES
    if _OVERRIDES is None:
        _OVERRIDES = _load_json("deck_code_names.json")
    return _OVERRIDES


def _dedupe(items):
    seen = set()
    result = []
    for item in items:
        if item and item not in seen:
            seen.add(item)
            result.append(item)
    return result


def _keyword(text, limit=10):
    """取一段适合「闪光优先级」子序列匹配的效果关键字。

    只保留汉字：潜力/难度会整体抬高数值，目录里的数字占位又被清洗掉了，
    带数字或百分号的关键字在 OCR 文本上必然失配（脚本有二段卡名回退，
    但短而干净的关键字命中率更高）。
    """
    value = re.sub(r"[^一-鿿]", "", str(text or ""))
    return value[:limit] if len(value) >= 4 else ""


def decode_code(code):
    """离线解出一个游戏卡组码，返回角色、逐张卡、卡名集合与识别情况。"""
    from czn_deckcode import codec

    code = re.sub(r"\s+", "", str(code or ""))
    if not code:
        raise ValueError("卡组码为空")
    try:
        deck = codec.decode(code)
    except Exception:
        deck = codec.decode_best_effort(code).deck
    data = deck.to_dict()

    cat = catalog()
    cards = cat.get("cards", {})
    divine = cat.get("divine", {})
    gods = cat.get("gods", {})
    char_id = str(data.get("charId") or "")
    char_ov = (overrides().get("characters") or {}).get(char_id) or {}
    slot_hints = char_ov.get("slot_hints") or {}

    records = []
    missing = []
    names = []
    for row in data.get("cards", []) or []:
        slot = str(row.get("cardId") or "")
        variant = str(row.get("variantCardId") or "")
        key = variant or slot
        # 2026-11-16 用户实证：游戏卡面上显示的是基础卡名（如「锁定目标」），
        # 目录里灵光一闪变体另有名字（如「捕捉目标」）。配置一律写基础名、
        # 效果取变体的（页面匹配层由 card_name_db 做两种名字互配兜底）。
        slot_item = cards.get(slot) or {}
        variant_item = cards.get(variant) or {}
        name = slot_item.get("name") or variant_item.get("name") or ""
        effect = variant_item.get("effect") or slot_item.get("effect") or ""
        from_catalog = bool(name)
        if not name:
            # 目录未收录时，只用补名表里能确定的卡名，绝不猜效果文本。
            name = slot_hints.get(key) or slot_hints.get(slot) or ""
        if not name and not row.get("removed"):
            missing.append({"slot": slot, "variant": variant})
        d_text = (divine.get(row.get("divineId") or "") or {}).get("text") or ""
        rec = {
            "slot": slot,
            "variant": variant,
            "name": name,
            "effect": effect if from_catalog else "",
            "removed": bool(row.get("removed")),
            "duplicate": bool(row.get("duplicate")),
            "divine": d_text,
            "god": gods.get(row.get("god") or "") or str(row.get("god") or ""),
            "unique": "_uni" in slot,
        }
        records.append(rec)
        if name and not rec["removed"] and name not in names:
            names.append(name)

    # 目录未收录该角色：把截图中认出的卡名集合并进来（槽位无法逐一对应）。
    fallback = [str(n) for n in (char_ov.get("card_names") or []) if n]
    fallback_used = bool(fallback) and (bool(missing) or not names)
    if fallback_used:
        names = _dedupe(names + fallback)

    return {
        "code": code,
        "char_id": char_id,
        "char_name": cat.get("characters", {}).get(char_id)
        or char_ov.get("label")
        or f"角色{char_id}",
        "cards": records,
        "names": names,
        "missing": missing,
        "fallback_used": fallback_used,
        "unique_names": [str(n) for n in (char_ov.get("unique_names") or []) if n],
        "memory_cards": [str(n) for n in (char_ov.get("memory_cards") or []) if n],
    }


def build_config_patch(decoded):
    """把解码结果翻译成 ChaosMode 的卡组配置项。

    只生成能确定的字段；结果为空列表的字段不写入，避免误清空用户原配置。
    """
    records = [r for r in decoded["cards"] if not r["removed"]]
    names = decoded["names"]

    # 闪光优先级：完全按构筑码里的卡牌顺序排列（构筑码优先级最高）；
    # 带灵光变体/神闪的卡尽量附上效果关键字，其余卡用纯卡名。
    priority = []
    for rec in records:
        if not rec["name"]:
            continue
        kw = _keyword(rec["effect"]) if (rec["variant"] or rec["divine"]) else ""
        entry = f"{rec['name']}：{kw}" if kw else rec["name"]
        if entry not in priority:
            priority.append(entry)
    for name in names:
        if not any(item.split("：")[0] == name for item in priority):
            priority.append(name)

    duplicate_names = _dedupe(r["name"] for r in records if r["duplicate"])
    unique_names = _dedupe(
        [r["name"] for r in records if r["unique"]] + decoded.get("unique_names", [])
    )
    # 冥想只针对需要改效果/带神闪的卡与独特卡；纯起始基础卡不进冥想列表，
    # 否则脚本会在基础卡上白花信用点。
    meditate_names = _dedupe(
        [r["name"] for r in records if r["variant"] or r["divine"] or r["unique"]]
        + decoded.get("unique_names", [])
    ) or list(names)

    candidate = {
        "闪光优先级": priority,
        "闪光卡牌列表": list(names),
        "复制卡牌列表": duplicate_names,
        "需要冥想的卡牌": meditate_names,
        "卡牌奖励优先级": unique_names,
    }
    return {k: v for k, v in candidate.items() if k in _ALLOWED_KEYS and v}


def _apply_patch(task, patch):
    """备份原配置后合并写入，并刷新内存配置与界面控件。"""
    config_file = getattr(task.config, "config_file", None)
    if not config_file or not isinstance(patch, dict):
        raise ValueError("配置文件路径无效或没有可写入的配置")
    stamp = time.strftime("%Y%m%d-%H%M%S")
    backup = ""
    if os.path.exists(config_file):
        backup = f"{config_file}.deckcode-{stamp}.bak"
        shutil.copy2(config_file, backup)
    data = {}
    if os.path.exists(config_file):
        try:
            with open(config_file, "r", encoding="utf-8") as handle:
                data = json.load(handle)
        except Exception:
            data = {}
    if not isinstance(data, dict):
        data = {}
    # 只写 default_config 里确实存在的列表字段，防止写进已废弃/不存在的键。
    defaults = getattr(task, "default_config", {}) or {}
    clean = {
        key: value
        for key, value in patch.items()
        if key in _ALLOWED_KEYS and isinstance(defaults.get(key), list) and isinstance(value, list)
    }
    if not clean:
        raise ValueError("没有匹配到当前版本的卡组配置字段")
    data.update(clean)
    tmp = f"{config_file}.tmp"
    with open(tmp, "w", encoding="utf-8") as handle:
        json.dump(data, handle, ensure_ascii=False, indent=2)
    os.replace(tmp, config_file)
    try:
        task.config.update(clean)
    except Exception:
        pass
    try:
        from config_io import refresh_task_config_widgets

        refresh_task_config_widgets(task)
    except Exception as exc:
        task.log_info(f"卡组码导入：刷新配置界面失败（重启程序后生效）: {exc}")
    return backup or "(原配置文件不存在)", clean


def make_deck_code_import_callback(task):
    """「配置操作」里的「导入游戏卡组码」按钮回调。"""

    def _run():
        try:
            from PySide6.QtWidgets import QApplication, QInputDialog, QMessageBox
        except Exception as exc:
            task.log_info(f"卡组码导入：界面库不可用 {exc}")
            return
        try:
            clip = ""
            try:
                clip = (QApplication.clipboard().text() or "").strip()
            except Exception:
                pass
            # 只预填看起来像卡组码的内容，避免把「配置码」误粘进来。
            prefilled = clip if re.fullmatch(r"[A-Za-z0-9_-]{40,}", clip) else ""
            code, ok = QInputDialog.getMultiLineText(
                None,
                "导入游戏卡组码",
                "粘贴游戏内「存储数据」页分享/导出的卡组码（v6l8...）：",
                prefilled,
            )
            if not ok or not str(code or "").strip():
                return
            decoded = decode_code(code)
            patch = build_config_patch(decoded)
            if not patch:
                QMessageBox.warning(None, "导入失败", "没有解析出可用卡名，配置未改动。")
                return

            lines = [
                f"角色：{decoded['char_name']}（{decoded['char_id']}）",
                f"卡组：{len(decoded['cards'])} 条记录 / {len(decoded['names'])} 个卡名",
                "",
                "将覆盖以下配置（其余配置不变）：",
            ]
            for key, value in patch.items():
                preview = "、".join(str(v) for v in value[:8])
                lines.append(f"  {key}（{len(value)} 项）：{preview}{'…' if len(value) > 8 else ''}")
            if decoded["fallback_used"]:
                lines += [
                    "",
                    "注意：本地卡牌目录未收录该角色，卡名来自截图补名表；",
                    "槽位未逐一对应、效果关键字未生成，请按游戏原文核对「闪光优先级」。",
                ]
            if decoded["missing"]:
                lines.append(f"另有 {len(decoded['missing'])} 条槽位未能逐一对应（已按补名表合并）。")
            lines += [
                "",
                "注意：不会自动修改「刷存档主战员」，请确认它与该卡组角色一致。",
                "",
                "继续？原配置会先自动备份。",
            ]

            try:
                yes = QMessageBox.StandardButton.Yes
                no = QMessageBox.StandardButton.No
            except Exception:
                yes, no = QMessageBox.Yes, QMessageBox.No
            if QMessageBox.question(None, "确认导入", "\n".join(lines), yes | no, no) != yes:
                return

            backup, clean = _apply_patch(task, patch)
            summary = f"游戏卡组码导入成功：{len(clean)} 个配置项、{len(decoded['names'])} 个卡名，备份 {backup}"
            task.log_info(summary)
            QMessageBox.information(
                None,
                "导入成功",
                f"已更新 {len(clean)} 个配置项，界面已刷新。\n\n配置备份：\n{backup}",
            )
        except Exception as exc:
            task.log_info(f"游戏卡组码导入失败：{exc}")
            try:
                QMessageBox.warning(None, "导入失败", f"卡组码无法识别或写入失败：\n{exc}")
            except Exception:
                pass

    return _run


def _split_codes(text):
    """从大文本框里拆出多段卡组码：按行，也兼容空行分隔的多行码。"""
    chunks = []
    for line in str(text or "").splitlines():
        token = line.strip()
        if not token:
            continue
        # 只收集像卡组码的片段（忽略说明文字）
        if re.fullmatch(r"[A-Za-z0-9_-]{20,}", token):
            chunks.append(token)
    return chunks


def make_batch_deck_import_callback(task, mode="chaos"):
    """「存档配置」独立按钮：批量粘贴游戏卡组码，逐个存为本地命名配置。

    与单个「导入游戏卡组码」的区别：不立即覆盖当前配置，而是把每段卡组码
    解析成一份完整的本地方案存起来，之后用「切换配置」随时加载。
    """
    def _run():
        try:
            from PySide6.QtWidgets import (
                QApplication, QDialog, QVBoxLayout, QHBoxLayout, QLabel,
                QPlainTextEdit, QPushButton, QListWidget, QListWidgetItem,
                QMessageBox, QAbstractItemView,
            )
        except Exception as exc:
            task.log_info(f"存档配置：界面库不可用 {exc}")
            return

        try:
            import config_io
        except Exception as exc:
            task.log_info(f"存档配置：config_io 不可用 {exc}")
            return

        clip = ""
        try:
            clip = (QApplication.clipboard().text() or "").strip()
        except Exception:
            pass

        dlg = QDialog()
        dlg.setWindowTitle("存档配置 · 批量导入卡组码")
        dlg.resize(760, 640)
        lay = QVBoxLayout(dlg)
        lay.addWidget(QLabel(
            "每行粘贴一段游戏内「存储数据」复制的卡组码（v6l8...）。\n"
            "解析后勾选要保存的，点「保存为本地配置」，之后用「切换配置」加载即可写入脚本。"
        ))
        text = QPlainTextEdit()
        text.setPlaceholderText("粘贴卡组码，一行一段…")
        if re.fullmatch(r"[A-Za-z0-9_-]{20,}", clip):
            text.setPlainText(clip)
        lay.addWidget(text, 1)

        row = QHBoxLayout()
        parse_btn = QPushButton("解析卡组码")
        row.addWidget(parse_btn)
        lay.addLayout(row)

        result_list = QListWidget()
        result_list.setSelectionMode(QAbstractItemView.SelectionMode.MultiSelection)
        lay.addWidget(result_list, 2)

        hint = QLabel("")
        lay.addWidget(hint)

        btns = QHBoxLayout()
        save_btn = QPushButton("保存为本地配置")
        close_btn = QPushButton("关闭")
        btns.addStretch(1)
        btns.addWidget(save_btn)
        btns.addWidget(close_btn)
        lay.addLayout(btns)

        parsed = []  # [(code, decoded, patch)]

        def on_parse():
            nonlocal parsed
            codes = _split_codes(text.toPlainText())
            parsed = []
            result_list.clear()
            if not codes:
                hint.setText("没有识别到卡组码（每行应为一段 v6l8... 编码）")
                return
            ok_count = 0
            for idx, code in enumerate(codes, 1):
                try:
                    decoded = decode_code(code)
                    patch = build_config_patch(decoded)
                    if not patch:
                        result_list.addItem(QListWidgetItem(
                            f"#{idx}  解析失败：没有可用卡名"))
                        continue
                    parsed.append((code, decoded, patch))
                    preview = "、".join(decoded["names"][:5])
                    item = QListWidgetItem(
                        f"#{idx}  {decoded['char_name']}({decoded['char_id']})  "
                        f"{len(decoded['names'])}卡名  {preview}…"
                    )
                    item.setSelected(True)
                    result_list.addItem(item)
                    ok_count += 1
                except Exception as exc:
                    result_list.addItem(QListWidgetItem(f"#{idx}  解析失败：{exc}"))
            hint.setText(f"解析成功 {ok_count}/{len(codes)} 段；默认全选，可取消不想要的")

        def on_save():
            selected_rows = sorted({i.row() for i in result_list.selectedItems()})
            picked = [parsed[i] for i in selected_rows if i < len(parsed)]
            if not picked:
                QMessageBox.information(dlg, "未选择", "请先解析并勾选至少一段卡组码。")
                return
            # 以当前配置为基底，逐份合并卡组字段生成完整方案
            base = config_io._current_config_snapshot(task)
            all_profiles = config_io._read_local_profiles(task)
            mode_profiles = all_profiles.get(mode)
            if not isinstance(mode_profiles, dict):
                mode_profiles = {}
            saved = []
            for _code, decoded, patch in picked:
                profile = json.loads(json.dumps(base, ensure_ascii=False))
                profile.update(patch)
                member = str(decoded.get("char_name") or "存档").strip()
                name = f"{member}-{len(decoded['names'])}卡"
                suffix = 2
                unique = name
                while unique in mode_profiles:
                    unique = f"{name}#{suffix}"
                    suffix += 1
                mode_profiles[unique] = profile
                saved.append(unique)
            all_profiles[mode] = mode_profiles
            if config_io._write_local_profiles(task, all_profiles):
                QMessageBox.information(
                    dlg, "保存成功",
                    f"已保存 {len(saved)} 份本地配置：\n" + "\n".join(saved)
                    + "\n\n用「切换配置」按钮加载其中一份即可写入脚本。"
                )
                task.log_info(f"存档配置批量导入：保存 {len(saved)} 份 -> {saved}")
                dlg.accept()
            else:
                QMessageBox.warning(dlg, "保存失败", "本地配置文件写入失败。")

        parse_btn.clicked.connect(on_parse)
        save_btn.clicked.connect(on_save)
        close_btn.clicked.connect(dlg.reject)
        dlg.exec()
    return _run
