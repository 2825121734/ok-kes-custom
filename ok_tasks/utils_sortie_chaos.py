# -*- coding: utf-8 -*-
"""出击模式复用卡厄思模式的定制逻辑。

设计原则：
* 只在 SortieMode 里显式调用，卡厄思模式不受影响；
* 出击模式本身已有自己的一套页面处理器，这里只补它缺少的：
  - 新场地图标（检索/记忆晶体/紫色记忆图标）
  - 加工记忆 / 精密加工记忆
  - 精神崩溃→创伤中心
  - 存储数据收集完成（按 TB 阈值删档）
  - 塞内图斯掉落不符时退出
  - 面具卡牌/面具刻印
* 同时把卡厄思模式里用户配置好的优先级/开关复制进出击模式（只补缺失键），
  这样图钉优先、闪光优先级、商店删卡阈值、刻印优先级等在出击模式同样生效。
"""

from ok import TriggerTask

# 需要从卡厄思配置同步过来的键（出击模式没有的才补）
SHARED_CONFIG_KEYS = (
    "刷存档主战员",
    "2号位主战员",
    "3号位主战员",
    "闪光优先级",
    "闪光卡牌列表",
    "复制卡牌列表",
    "移除卡牌列表",
    "需要冥想的卡牌",
    "卡牌奖励优先级",
    "图钉优先",
    "选卡只认图钉",
    "装备1号位优先级",
    "装备2号位优先级",
    "装备3号位优先级",
    "拉黑装备",
    "装备按推荐分配",
    "商店刷新信用点阈值",
    "多少信用点以上在商店删卡",
    "商店删卡价格",
    "优先移除基础牌",
    "塞内图斯刷装备",
    "塞内图斯目标装备",
    "刻印刷取",
    "首层未刷到刻印重开",
    "最终战前已命中词条至少为多少",
    "刻印优先级",
    "刻印1号位优先级",
    "刻印2号位优先级",
    "刻印3号位优先级",
    "不毕业不换图",
    "加工记忆",
    "加工记忆词条",
    "记忆页图像识别",
    "新场地图标处理",
    "多少信用点以上冥想",
    "关键词暂停",
)

# 卡厄思处理器需要、但出击模式默认没有的状态字段
_FALLBACK_NODE_STATUS = {
    "save_target_member": False,
    "target_mask_card_position": -1,
    "get_specific_flash": False,
    "removed_card_names": [],
    "skip_shop_remove": False,
    "senetus_seen": False,
    "memory_escape_pending": False,
    "memory_process_done": False,
    "precision_memory_visited": False,
    "expedition_succeeded": None,
    "force_delete_storage_data": False,
    "target_archive_deleted": False,
    "first_checkpoint_checked": False,
}


def read_chaos_config():
    """只读读取 ChaosMode 配置（不要用 Config 构造器，空默认值会覆盖原文件）。"""
    import json
    import os

    path = os.path.join(
        os.path.dirname(os.path.abspath(__file__)), "..", "configs", "ChaosMode.json"
    )
    try:
        with open(path, "r", encoding="utf-8") as handle:
            data = json.load(handle)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def init_sortie_state(task: TriggerTask):
    """补齐状态字段，并把卡厄思模式配置复制进出击模式（只补缺失键）。"""
    status = getattr(task, "node_status", None)
    if isinstance(status, dict):
        for key, value in _FALLBACK_NODE_STATUS.items():
            status.setdefault(key, value)

    defaults = getattr(task, "default_config", None)
    if not isinstance(defaults, dict):
        return
    chaos_cfg = read_chaos_config()
    # 这些选项直接采用卡厄斯模式的值（写入出击模式配置，界面也显示同一份）
    for key in SHARED_CONFIG_KEYS:
        if not (isinstance(chaos_cfg, dict) and key in chaos_cfg):
            continue
        value = chaos_cfg[key]
        defaults[key] = value
        try:
            if getattr(task, "config", None) is not None and task.config.get(key) != value:
                task.config[key] = value
        except Exception:
            continue


def build_extra_handlers():
    """返回出击模式需要追加的卡厄思处理器列表。"""
    handlers = []
    try:
        from utils_chaos import (
            handle_data_collected,
            handle_memory_process,
            handle_mental_breakdown,
            handle_new_site_icons,
            handle_precision_memory_process,
            handle_chaos_mask_engraving,
            handle_mask_card,
        )

        handlers.extend(
            [
                handle_new_site_icons,
                handle_memory_process,
                handle_precision_memory_process,
                handle_mental_breakdown,
                handle_data_collected,
                handle_chaos_mask_engraving,
                handle_mask_card,
            ]
        )
    except Exception:
        pass
    try:
        from utils import handle_senetus_exit

        handlers.append(handle_senetus_exit)
    except Exception:
        pass
    return handlers


EXTRA_HANDLERS = build_extra_handlers()
