"""融合增强包功能：单局状态快照、刻印毕业检查、创伤中心省券决策。

本模块不直接改大文件逻辑，只提供函数，由 utils/utils_chaos 在合适位置调用。
"""

import json
import os
import time

# 需要持久化的单局状态字段
RUN_STATE_NODE_KEYS = (
    "pass_final_boss_count",
    "total_rounds",
    "success_rounds",
    "node_count",
    "target_mask_card_position",
    "get_specific_flash",
    "removed_card_count",
    "neutral_card_count",
    "skip_shop_remove",
    "removed_card_names",
    "senetus_seen",
    "memory_escape_pending",
    "expedition_succeeded",
    "force_delete_storage_data",
    "target_archive_deleted",
    "first_checkpoint_checked",
)


def run_state_path():
    from ok.util.config import Config
    from ok.util.file import get_relative_path

    config_folder = get_relative_path(Config.config_folder)
    os.makedirs(config_folder, exist_ok=True)
    return os.path.join(config_folder, "chaos_run_state.json")


def save_run_state(task):
    """把当前单局关键状态写入快照文件。"""
    if "刷存档主战员" not in getattr(task, "default_config", {}):
        return
    ns = getattr(task, "node_status", None)
    if not isinstance(ns, dict):
        return
    try:
        from utils import _get_config_value, _member_deck_state

        payload = {
            "target_member_name": str(
                _get_config_value(task, "刷存档主战员", "") or ""
            ).strip(),
            "updated_at": time.time(),
            "node_status": {key: ns.get(key) for key in RUN_STATE_NODE_KEYS},
            "meditation_state": dict(_member_deck_state(task).get("冥想", {}) or {}),
        }
        path = run_state_path()
        tmp_path = path + ".tmp"
        with open(tmp_path, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, ensure_ascii=False, indent=2)
        os.replace(tmp_path, path)
    except Exception:
        pass


def clear_run_state(task=None):
    if task is not None:
        task._restored_from_run_state = False
    try:
        path = run_state_path()
        if os.path.exists(path):
            os.remove(path)
    except Exception:
        pass


def load_run_state(task, max_age_seconds=7200):
    """启动初始化时恢复有效快照（同一主战员且未过期）。"""
    if "刷存档主战员" not in getattr(task, "default_config", {}):
        return False
    task._restored_from_run_state = False
    try:
        from utils import _get_config_value, _member_deck_state

        path = run_state_path()
        if not os.path.exists(path):
            return False
        with open(path, "r", encoding="utf-8") as handle:
            payload = json.load(handle)
        if not isinstance(payload, dict):
            clear_run_state(task)
            return False
        saved_target = str(payload.get("target_member_name") or "").strip()
        current_target = str(
            _get_config_value(task, "刷存档主战员", "") or ""
        ).strip()
        updated_at = float(payload.get("updated_at") or 0)
        age = time.time() - updated_at
        if saved_target != current_target or age < 0 or age > max_age_seconds:
            task.log_info(
                f"旧局状态快照已失效（目标={saved_target}->{current_target}，"
                f"耗时={int(age)}秒），已清除"
            )
            clear_run_state(task)
            return False
        saved_ns = payload.get("node_status")
        if isinstance(saved_ns, dict) and isinstance(
            getattr(task, "node_status", None), dict
        ):
            for key in RUN_STATE_NODE_KEYS:
                if key in saved_ns and saved_ns[key] is not None:
                    task.node_status[key] = saved_ns[key]
        saved_meditation = payload.get("meditation_state")
        if isinstance(saved_meditation, dict):
            deck = _member_deck_state(task)
            deck["冥想"] = dict(saved_meditation)
        # 头像特征不跨进程保存，恢复快照时必须重新去信息统计页取一次
        if isinstance(getattr(task, "node_status", None), dict):
            task.node_status["save_target_member"] = False
        task._restored_from_run_state = True
        task.log_info(
            "已从本地快照恢复卡厄思单局状态（目标主战员=%s，通关层数=%s）"
            % (
                current_target,
                task.node_status.get("pass_final_boss_count", 0),
            )
        )
        return True
    except Exception:
        clear_run_state(task)
        return False


def check_graduation(task):
    """不毕业不换图：检查三个装备位是否都达到各自优先级第 1 位。"""
    from utils import (
        _equipment_priority,
        _equipment_state,
        _is_engraving_farm_enabled,
        _match_engraving_text,
        _match_equipment_name,
    )

    equipment = _equipment_state(task)
    names = equipment.get("names", ["", "", ""])
    for slot in range(3):
        priority = _equipment_priority(task, slot)
        top_equip = next(
            (str(item).strip() for item in priority if str(item).strip()), ""
        )
        if not top_equip:
            return False, "未填写装备%d号位优先级第1位" % (slot + 1)
        current_name = str(names[slot] or "").strip()
        if not current_name or _match_equipment_name(current_name, [top_equip])[0] is None:
            return False, "装备%d号位未毕业（当前=%s，要求=%s）" % (
                slot + 1,
                current_name or "空",
                top_equip,
            )
    if _is_engraving_farm_enabled(task):
        from utils import _engraving_priority

        engraving_priority = _engraving_priority(task)
        if engraving_priority:
            top_engraving = engraving_priority[0]
            engravings = equipment.get("engravings", [])
            for slot in range(3):
                eng = (
                    engravings[slot]
                    if slot < len(engravings) and isinstance(engravings[slot], dict)
                    else {}
                )
                rank = eng.get("rank")
                if rank is None and eng.get("text"):
                    _, rank = _match_engraving_text(eng.get("text", ""), engraving_priority)
                if rank != 0:
                    return False, "装备%d号位刻印未毕业（当前=%s，要求第1位=%s）" % (
                        slot + 1,
                        eng.get("text") or "无",
                        top_engraving,
                    )
    return True, ""


def trauma_action(task):
    """创伤中心决策：优质档+目标主战员用旅行券咨询，否则消除记忆省券。"""
    from utils import _get_config_value, _member_deck_state  # noqa: F401

    try:
        from utils_chaos import _get_region_text, _normalize_text

        member_name = _get_region_text(task, (0.27, 0.39, 0.56, 0.50)).strip()
    except Exception:
        member_name = ""
    target_name = str(_get_config_value(task, "刷存档主战员", "") or "").strip()
    import re

    norm_member = _normalize_text(member_name) if member_name else ""
    norm_target = _normalize_text(target_name) if target_name else ""
    name_recognized = bool(re.search(r"[\u4e00-\u9fffa-zA-Z]", norm_member or ""))
    is_target_member = bool(
        norm_target and norm_member and (
            norm_target in norm_member or norm_member in norm_target
        )
    )
    ns = getattr(task, "node_status", {}) or {}
    is_quality_run = (
        ns.get("expedition_succeeded") is True
        and not bool(ns.get("is_escaped", False))
        and not bool(ns.get("force_delete_storage_data", False))
        and not bool(ns.get("target_archive_deleted", False))
    )
    return {
        "member_name": member_name,
        "is_target_member": is_target_member,
        "name_recognized": name_recognized,
        "is_quality_run": is_quality_run,
    }
