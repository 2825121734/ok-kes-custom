# -*- coding: utf-8 -*-
"""剧情模式「连通卡厄思打法」专属处理器。

设计原则（很重要）：
* 本模块只被 StoryMode 显式调用，ChaosMode 一行都不引用它，
  因此新增的「对话推进 / 加速图标」等行为绝不会影响原本卡厄思模式。
* 战斗、选卡、事件、结算等关卡内页面优先复用 utils_chaos / utils 里
  已经过大量实测的处理器，不重复造轮子；只新增剧情场景独有的三种情况：
    1) 剧情对话气泡 / 认证面板交互提示 -> 点空白处推进下一句对话；
    2) 右上角 ▶ 圆圈播放 / ⏩ 双箭头加速图标 -> 点击推进剧情；
    3) 卡厄思观测节点 / 播放按钮 -> 点击进入混合关卡。
* 界面库缺失、模板损坏、状态缺字段时一律静默降级，绝不影响挂机主流程。

对外接口：
  STORY_CHAOS_HANDLERS   剧情模式里要注册的处理器列表（按优先级）
  init_story_state(task) 给剧情任务补齐卡厄思处理器所需的状态字段
  is_dialog_advance_page(texts, width, height)  纯函数：是否是对话推进页
  find_accel_icon(frame) 模板匹配右上角加速/播放图标，返回 (x, y, name)
"""
from __future__ import annotations

import os
import re
import time

from ok import TriggerTask

from utils import (
    _move_and_click, _get_region_text, find_box_at_point,
    handle_center_confirm, handle_confirm, handle_enter, handle_next_step,
    handle_close_page, handle_stuck_log, handle_battle_crash,
    handle_settlement, handle_event_task, handle_negotiation, handle_continue,
    handle_select, handle_equipment, handle_rest, handle_shop, handle_flash,
    handle_reflash, handle_grant_flash, handle_copy, handle_convert,
    handle_remove, handle_craft, handle_select_card, handle_card_reward,
    handle_copy_card_choice, handle_copy_member, handle_convert_card,
    handle_held_cards_page, handle_view_original, handle_obtain_reward,
    handle_main_member_flash, handle_destiny_choice, handle_minimizemap,
    handle_weakness_info, handle_escape, handle_expedition_result,
    handle_three_choice_card_remove, handle_close_button, handle_leave,
    handle_refine_equipment_credit, handle_card_assign,
)
from utils_chaos import (
    handle_battle_auto_check, handle_story_choice_right,
    handle_card_discard_select, handle_card_grant_select,
    handle_free_flash_icon, handle_memory_card_select, handle_memory_process,
    handle_precision_memory_process, handle_mental_breakdown,
    handle_data_collected, handle_chaos_mask_engraving, handle_equipment_recast,
    handle_discovery_select, handle_chaos_reward_settlement,
    handle_chaos_reward_claim, handle_go_to_memory_end,
    handle_stage_end_data_details, handle_treasure_room, handle_mask_card,
    handle_memory_elimination,
)

_IMG_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets", "images")
_PLAY_TPL = os.path.join(_IMG_DIR, "story_play_icon.png")
_FAST_TPL = os.path.join(_IMG_DIR, "story_fast_icon.png")

# 右上角图标搜索区（相对屏幕比例）：覆盖 ▶ / ⏩ 所在的一小条，避免误匹配。
_ACCEL_REGION = (0.805, 0.060, 0.930, 0.150)
_PLAY_THRESHOLD = 0.84   # 图6剧情场景实测 0.99；对话/战斗页是别的图标约 0.64
_FAST_THRESHOLD = 0.70   # 多张截图实测 0.79

# 剧情对话推进：点击画面中下方的「空白安全点」。
# 图5对话气泡在左上 (x≈0.03~0.42, y≈0.16~0.32)，认证面板提示在下方
# (x≈0.37~0.63, y≈0.72~0.94)；选画面中部偏右的空白处，既不压对话框，
# 也不碰右上角图标与底部按钮。
_DIALOG_CLICK = (0.700, 0.520)
_DIALOG_KEYWORDS = ("查看认证面板", "触发事件[", "确认认证面板")
_DIALOG_COOLDOWN = 0.6      # 两次推进之间的最短间隔（秒）
_DIALOG_STALL_LIMIT = 3     # 连续 N 次点击后画面文字不变 -> 判定推不动，停手


# ---------------------------------------------------------------- 状态初始化
def _initial_story_node_status():
    """剧情模式复用卡厄思处理器所需的最小状态子集。"""
    return {
        "story_choice_last": "", "story_choice_tries": 0,
        "story_choice_cooldown_until": 0, "story_choice_dead": {},
        "story_choice_stall_rounds": 0,
        "event_click_last": "", "event_click_tries": 0,
        "memory_process_card_selected": False, "memory_card_selected": False,
        "precision_memory_visited": False, "memory_reprocessed": False,
        "memory_search_miss": 0,
        "shop": False, "flash_or_rest": False, "reach_final_boss": False,
        "final_boss_battle": False, "pass_final_boss_count": 0,
        "total_rounds": 0, "success_rounds": 0, "node_count": 0,
        "enter_new_node": False, "node_type": "", "is_escaped": False,
        "target_member_index": -1,
        "removed_card_count": 0, "neutral_card_count": 0,
        "dialog_last_sig": "", "dialog_stall": 0, "dialog_cooldown_until": 0,
        "accel_cooldown_until": 0,
    }


def init_story_state(task: TriggerTask):
    """给剧情任务补齐 node_status / member_status；已有则不覆盖。"""
    if not isinstance(getattr(task, "node_status", None), dict):
        task.node_status = _initial_story_node_status()
    else:
        # 补齐后加的键，防止旧配置/热重载缺字段
        defaults = _initial_story_node_status()
        for key, value in defaults.items():
            task.node_status.setdefault(key, value)
    if not isinstance(getattr(task, "member_status", None), dict):
        task.member_status = {"target_member": "", "target_member_found": False}
    # 让剧情模式读到卡厄思配置：把 ChaosMode.json 里的键填充进本任务的
    # default_config（只填剧情模式没有的键，不覆盖 _enabled 等自有键）。
    # _get_config_value 会先查 task.config、再查 default_config，于是卡厄思
    # 的卡牌优先级/任务优先级等配置在剧情模式里自然生效。纯内存、不写盘。
    try:
        import json
        import os

        # 只读读取，避免 Config 构造器用空默认值把卡厄思配置覆盖成 {}
        path = os.path.join(
            os.path.dirname(os.path.abspath(__file__)), "..", "configs", "ChaosMode.json"
        )
        with open(path, "r", encoding="utf-8") as handle:
            chaos_cfg = json.load(handle)
        defaults = getattr(task, "default_config", None)
        if isinstance(defaults, dict) and isinstance(chaos_cfg, dict):
            for key, value in chaos_cfg.items():
                if key.startswith("_"):
                    continue
                defaults.setdefault(key, value)
    except Exception:
        pass


# ---------------------------------------------------------------- 纯函数判定
def is_dialog_advance_page(texts, width, height):
    """是否处于「点空白推进剧情对话」的场景（纯函数，便于离线仿真）。

    命中任一条件即认为是对话推进页：
      a) 出现认证面板交互提示关键词；
      b) 左上区域有带头像的剧情对话气泡（叙述文字块 + 对话人物名）。
    """
    if not texts or not width or not height:
        return False
    # 战斗页有手牌计数「N/10」，绝不在战斗里点空白推进对话
    for box in texts:
        name = str(getattr(box, "name", "") or "")
        cy = (box.y + box.height / 2) / height
        if re.search(r"\d+\s*/\s*10", name) and cy > 0.85:
            return False
    for box in texts:
        name = str(getattr(box, "name", "") or "")
        if not name:
            continue
        if any(keyword in name for keyword in _DIALOG_KEYWORDS):
            return True
    # 对话气泡：左上 (y<0.4) 的多行叙述文本，且屏幕下部无「确认/下一步」按钮
    has_dialog = False
    has_action_button = False
    for box in texts:
        name = str(getattr(box, "name", "") or "").strip()
        if not name:
            continue
        cx = (box.x + box.width / 2) / width
        cy = (box.y + box.height / 2) / height
        if 0.02 <= cx <= 0.60 and 0.12 <= cy <= 0.42 and len(name) >= 8:
            has_dialog = True
        if 0.25 <= cx <= 0.98 and 0.84 <= cy <= 0.99 and name in ("确认", "下一步", "进入", "入场"):
            has_action_button = True
    return has_dialog and not has_action_button


def find_accel_icon(frame):
    """在右上角找 ▶ 播放 / ⏩ 双箭头图标，返回 (x, y, name) 或 None。"""
    if frame is None:
        return None
    try:
        import cv2
        h, w = frame.shape[:2]
        x1, y1, x2, y2 = _ACCEL_REGION
        roi = frame[max(0, int(y1 * h)):min(h, int(y2 * h)),
                    max(0, int(x1 * w)):min(w, int(x2 * w))]
        if roi.size == 0:
            return None
        best = None
        for path, name, threshold in (
            (_PLAY_TPL, "播放", _PLAY_THRESHOLD),
            (_FAST_TPL, "双箭头", _FAST_THRESHOLD),
        ):
            tpl = cv2.imread(path)
            if tpl is None or tpl.shape[0] > roi.shape[0] or tpl.shape[1] > roi.shape[1]:
                continue
            result = cv2.matchTemplate(roi, tpl, cv2.TM_CCOEFF_NORMED)
            _, max_val, _, max_loc = cv2.minMaxLoc(result)
            if max_val >= threshold:
                # max_loc 是相对 ROI 左上角的像素坐标，需加上 ROI 的绝对偏移
                roi_x = int(x1 * w)
                roi_y = int(y1 * h)
                cx = (roi_x + max_loc[0] + tpl.shape[1] / 2) / w
                cy = (roi_y + max_loc[1] + tpl.shape[0] / 2) / h
                if best is None or max_val > best[3]:
                    best = (cx, cy, name, max_val)
        if best:
            return best[0], best[1], best[2]
    except Exception:
        pass
    return None


# ---------------------------------------------------------------- 页面处理器
def handle_story_observe_node(task: TriggerTask):
    """剧情地图里的卡厄思观测节点 / 播放按钮：点进去进入混合关卡。"""
    # 复用现有 handle_observe（OCR「观测」）
    try:
        from utils_story import handle_observe
        if handle_observe(task):
            return True
    except Exception:
        pass
    # 高亮的黄色播放按钮：右上角 ▶ 图标命中即点（地图页也可能出现）
    pos = find_accel_icon(getattr(task, "frame", None))
    if pos and pos[2] == "播放":
        task.log_info("检测到剧情地图播放按钮，点击进入卡厄思关卡")
        _move_and_click(task, pos[0], pos[1])
        task.sleep(2)
        return True
    return False


def handle_story_dialog_advance(task: TriggerTask):
    """剧情对话气泡 / 认证面板提示：点空白处推进下一句对话。

    用户明确：这类提示「点击才会触发下一句剧情对话」。为避免点不动时
    反复空点，加入冷却 + 连续 N 次无变化判定（比对对话文本签名）。
    """
    texts = getattr(task, "all_texts", None) or []
    if not is_dialog_advance_page(texts, task.width, task.height):
        return False
    status = getattr(task, "node_status", None)
    now = time.time()
    if isinstance(status, dict):
        until = float(status.get("dialog_cooldown_until", 0) or 0)
        if until and now < until:
            return False
    # 对话文本签名：所有可见文字拼起来（忽略空白），用于判断是否推进
    signature = "|".join(
        sorted(str(getattr(b, "name", "") or "").strip()
               for b in texts if str(getattr(b, "name", "") or "").strip())
    )
    if isinstance(status, dict):
        if signature == status.get("dialog_last_sig"):
            stall = int(status.get("dialog_stall", 0)) + 1
            status["dialog_stall"] = stall
            if stall > _DIALOG_STALL_LIMIT:
                # 连点多次没变化：停手 2 秒，把页面交还其它处理器
                task.log_info("剧情对话推进：连续多次点击无变化，暂停接管")
                status["dialog_cooldown_until"] = now + 2.0
                status["dialog_stall"] = 0
                return False
        else:
            status["dialog_last_sig"] = signature
            status["dialog_stall"] = 0

    task.log_info("剧情对话推进：点击画面空白处，触发下一句对话")
    _move_and_click(task, _DIALOG_CLICK[0], _DIALOG_CLICK[1])
    if isinstance(status, dict):
        status["dialog_cooldown_until"] = now + _DIALOG_COOLDOWN
    task.sleep(0.8)
    return True


def handle_story_accelerate(task: TriggerTask):
    """剧情探索场景右上角 ▶ / ⏩ 图标：点击推进剧情。只在剧情模式调用。"""
    pos = find_accel_icon(getattr(task, "frame", None))
    if not pos:
        return False
    status = getattr(task, "node_status", None)
    now = time.time()
    if isinstance(status, dict):
        until = float(status.get("accel_cooldown_until", 0) or 0)
        if until and now < until:
            return False
    task.log_info("剧情加速：点击右上角%s图标 (%.3f, %.3f)" % (pos[2], pos[0], pos[1]))
    _move_and_click(task, pos[0], pos[1])
    if isinstance(status, dict):
        status["accel_cooldown_until"] = now + _DIALOG_COOLDOWN
    task.sleep(0.8)
    return True


# ---------------------------------------------------------------- 处理器列表
# 剧情模式里遇到卡厄思关卡后要跑的处理集合。
# 顺序：对话推进/加速/观测（剧情专属，最高）-> 对话选项 ->
#       各类关卡事件页 -> 战斗 -> 选卡/奖励 -> 结算/继续 -> 兜底。
# 刻意不纳入：handle_keyword_pause / handle_auto_stop / handle_route_selection /
#             handle_freeze_watchdog / handle_stuck_log（剧情模式不该暂停或选路线）。
STORY_CHAOS_HANDLERS = [
    handle_story_dialog_advance,      # 剧情对话推进（左上气泡/认证提示点空白）
    handle_story_accelerate,          # 右上角 ▶/⏩ 加速图标
    handle_story_observe_node,        # 观测节点 / 播放按钮
    handle_story_choice_right,        # 剧情左右并排选项：强制点右
    handle_card_grant_select,         # 赋予卡牌选择页
    handle_card_discard_select,       # 丢弃卡牌选择页
    handle_center_confirm,
    handle_chaos_mask_engraving,
    handle_equipment,
    handle_card_assign,
    handle_precision_memory_process,
    handle_memory_process,
    handle_memory_card_select,
    handle_confirm,
    handle_mask_card,                 # 面具卡牌获得页
    handle_free_flash_icon,           # 免费神闪光图标
    handle_convert,
    handle_shop,
    handle_rest,
    handle_close_button,
    handle_remove,
    handle_three_choice_card_remove,
    handle_flash,
    handle_reflash,
    handle_grant_flash,
    handle_copy,
    handle_leave,                     # 离开按钮
    handle_mental_breakdown,
    handle_data_collected,
    handle_expedition_result,
    handle_next_step,
    handle_craft,
    handle_select,
    handle_equipment_recast,
    handle_minimizemap,
    handle_weakness_info,
    handle_battle_crash,
    handle_battle_auto_check,          # 自动战斗
    handle_settlement,
    handle_destiny_choice,
    handle_main_member_flash,
    handle_card_reward,
    handle_select_card,
    handle_copy_card_choice,
    handle_copy_member,
    handle_convert_card,
    handle_discovery_select,
    handle_chaos_reward_settlement,
    handle_chaos_reward_claim,
    handle_go_to_memory_end,
    handle_continue,
    handle_enter,
    handle_obtain_reward,
    handle_view_original,
    handle_memory_elimination,        # 记忆消除
    handle_negotiation,
    handle_event_task,                 # 事件任务（倒数）
    handle_stage_end_data_details,
]
