from ok import TriggerTask, og

import utils_sortie
from config_io import (
    make_export_callback,
    make_import_callback,
    make_save_local_config_callback,
    make_switch_local_config_callback,
    migrate_game_language_config_file,
)
from config_sync import check_upload_if_needed, show_hot_configs_dialog
from utils import (
    reset_all_status,
    _migrate_route_boss_to_elite,
    _simplify_texts,
)


class SortieMode(TriggerTask):

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = "自动出击模式"
        self.description = "1. 自动战斗依赖按键识别，请在游戏设置中打开快捷键显示，提升出牌准确率。\n2. 国际服玩家请将本模式配置中的\"游戏语言\"设置为繁体中文。"
        self.instructions = """<a href="https://github.com/ok-oldking/ok-py">ok-py</a>"""
        self.trigger_interval = 1
        self.all_texts = []
        self.default_config["_enabled"] = False
        self.default_config["配置操作"] = ""
        self.default_config["游戏语言"] = "简体中文"
        self.default_config["出战主战员优先级"] = ["海德玛丽", "九", "力", "绯"]
        self.default_config["主战员优先级"] = ["米卡", "尼娅", "蒂菲拉", "麦格纳", "卡修斯"]
        self.default_config["领取奖励"] = False
        self.default_config["出牌优先级"] = ["剑雨", "水之源", "一缕光芒", "万众英雄","极光剑", "展开极光","解放极光"]
        self.default_config["获得卡牌优先级"] = ["展开极光", "剑雨", "一缕光芒","缕光芒","凝聚极光"]
        self.default_config["移除卡牌列表"] = ["剑幕"]
        self.default_config["复制卡牌列表"] = ["剑雨", "展开极光", "一缕光芒","缕光芒"]
        self.default_config["闪光卡牌列表"] = ["剑雨", "展开极光", "一缕光芒","缕光芒"]
        self.default_config["装备1号位优先级"] = ["蚀化臂铠"]
        self.default_config["装备2号位优先级"] = ["拷问工具箱"]
        self.default_config["装备3号位优先级"] = ["异象石碑"]
        self.default_config["只打第一层"] = True
        self.default_config["进入商店"] = False
        self.default_config["商店刷新信用点阈值"] = 300
        self.default_config["优先移除基础牌"] = True
        self.default_config["从右往左出牌"] = True
        self.default_config["出牌策略"] = "优先级模式"
        self.default_config["评分血量权重"] = 0.3
        self.default_config["出牌延迟"] = 0.5
        self.default_config["几轮后停止(0为不停止)"] = 0
        self.default_config["卡牌奖励优先级"] = ["梦之边境", "装备包"]
        self.default_config["丢弃卡牌优先级"] = ["展开极光", "极光剑", "凝聚极光"]
        self.default_config["任务优先级"] = ["选取随机3条命运","信用点增加", "移除"]
        self.default_config["拉黑任务"] = ["咒术卡牌", "压力"]
        self.default_config["拉黑主战员"] = ["黛安娜", "阿黛尔海特"]
        self.default_config["生命值大于多少优先闪光(百分比)"] = "60"
        self.default_config["路线优先级"] = ["休息", "事件", "小怪", "精英"]
        self.default_config["第几层boss前自动暂停"] = "不暂停"
        # self.default_config["从右往左出牌"] = True
        self.node_status = {"shop": False, "flash_or_rest": False, "reach_final_boss": False, "final_boss_battle": False, "pass_final_boss_count": 0, 
                            "total_rounds": 0, "success_rounds": 0, "node_count": 0, "enter_new_node": False, "node_type": "",
                            "is_escaped": False, "save_target_member": False,
                            "removed_card_count": 0, "neutral_card_count": 0}
        self.member_status = {
            "equipment": {
                "names": ["", "", ""],
                "descriptions": ["", "", ""],
                "qualities": ["", "", ""],
            },
            "deck": {},
        }

        self._last_upload_time = 0
        self.config_type = {
            '游戏语言': {'type': 'drop_down', 'options': ['简体中文', '繁体中文']},
            '配置操作': {
                'type': 'button',
                'buttons': [
                    {'text': '导入配置码', 'callback': make_import_callback(self)},
                    {'text': '导出配置码', 'callback': make_export_callback(self)},
                    {'text': '热门配置', 'callback': self._show_hot_configs},
                    {'text': '保存配置', 'callback': make_save_local_config_callback(self, 'sortie')},
                    {'text': '切换配置', 'callback': make_switch_local_config_callback(self, 'sortie')},
                ],
            },
            '第几层boss前自动暂停': {'type': 'drop_down', 'options': ['不暂停', '1', '2', '3']},
        }
        # 出击模式：卡牌/装备列表改用图标选择器（和卡厄斯模式一致）
        for card_key in (
            '出牌优先级',
            '获得卡牌优先级',
            '移除卡牌列表',
            '复制卡牌列表',
            '闪光卡牌列表',
            '丢弃卡牌优先级',
            '卡牌奖励优先级',
        ):
            self.config_type[card_key] = {'type': 'item_select', 'kind': 'card'}
        for equip_key in (
            '装备1号位优先级',
            '装备2号位优先级',
            '装备3号位优先级',
        ):
            self.config_type[equip_key] = {'type': 'item_select', 'kind': 'equip'}
        for member_key in (
            '出战主战员优先级',
            '主战员优先级',
            '拉黑主战员',
        ):
            self.config_type[member_key] = {'type': 'item_select', 'kind': 'member'}
        self.config_description['游戏语言'] = "国际服请设置为繁体中文"
        self.config_type['出牌策略'] = {
            'type': 'drop_down',
            'options': ['优先级模式', '评分模式(仿金平糖)'],
        }
        self.config_description['出牌策略'] = (
            "优先级模式：按「出牌优先级」列表出牌（原有逻辑）。"
            "评分模式：仿金平糖助手，按卡牌得分出牌——生成/召唤类优先，其次伤害，"
            "治疗/防御按血量加权，选 EP 够的最高分卡。"
        )
        self.config_description['出牌延迟'] = (
            "每次出牌时按键后/确认后的等待秒数，默认 0.5。网络或动画慢时可调大到 0.8~1.0。"
        )
        self.config_description['评分血量权重'] = (
            "评分模式下治疗/防御卡的加成系数：血量越低加成越高（0.3 表示满血时无加成、残血最多 +30%）。"
        )
        self.config_description['从右往左出牌'] = (
            "兜底出牌时的按键顺序：是=从右往左（手牌数→1），否=从左往右（1→手牌数）。"
            "出牌优先级命中的卡不受影响。"
        )
        self.config_description['商店刷新信用点阈值'] = (
            "德朗商店免费刷新次数用完后，仅当信用点大于该值且足够支付刷新价格时才付费刷新。"
        )

    def load_config(self):
        migrate_game_language_config_file(self)
        super().load_config()
        try:
            self._sanitize_card_lists()
        except Exception:
            pass

    _CARD_LIST_KEYS = (
        '出牌优先级',
        '获得卡牌优先级',
        '丢弃卡牌优先级',
        '移除卡牌列表',
        '复制卡牌列表',
        '闪光卡牌列表',
        '卡牌奖励优先级',
    )

    def _sanitize_card_lists(self):
        """清理列表里的脏值：纯数字（费用被误存）、数字前缀（如 0节奏）、重复项。"""
        import re

        changed = False
        for key in self._CARD_LIST_KEYS:
            value = self.config.get(key)
            if not isinstance(value, list):
                continue
            cleaned = []
            for item in value:
                name = str(item or '').strip()
                if not name:
                    continue
                if re.fullmatch(r'\d+', name):
                    continue
                prefix_match = re.match(r'^\d+([^\d].*)$', name)
                if prefix_match:
                    stripped = prefix_match.group(1).strip()
                    if stripped:
                        name = stripped
                if name not in cleaned:
                    cleaned.append(name)
            if cleaned != list(value):
                self.config[key] = cleaned
                changed = True
        if changed:
            self.log_info('已清理卡牌优先级列表里的无效项（纯数字/重复）')
        return changed

    def enable(self):
        """开启出击模式时自动禁用卡厄思模式，重置状态并迁移配置。"""
        from ChaosMode import ChaosMode
        chaos = og.executor.get_task_by_class(ChaosMode)
        if chaos and chaos.enabled:
            chaos.disable()
        reset_all_status(self)
        _migrate_route_boss_to_elite(self)
        super().enable()

    def _check_upload_if_needed(self):
        check_upload_if_needed(self, "sortie")

    def _show_hot_configs(self):
        show_hot_configs_dialog(self, "sortie")

    def run(self):
        self.all_texts = _simplify_texts(self.ocr())
        for handle_page in utils_sortie.PAGE_HANDLERS:
            if handle_page(self):
                return
        # 帧末尾检查是否需要上传配置
        self._check_upload_if_needed()
