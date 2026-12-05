import os
import time

from ok import TriggerTask, og

import utils_chaos
from config_io import (
    make_export_callback,
    make_import_callback,
    make_save_local_config_callback,
    make_switch_local_config_callback,
    migrate_flash_priority_config_file,
    migrate_game_language_config_file,
)
from config_sync import check_upload_if_needed, show_hot_configs_dialog
from utils import (
    reset_all_status,
    _migrate_route_boss_to_elite,
    _simplify_texts,
    _install_click_guard,
)

# 以下为从 ok-kes2 移植的图鉴/卡组码/预设/统计模块；
# 模块缺失或加载失败时只让对应按钮失效，不影响任务加载与挂机主流程。
try:
    from deck_code_import import make_deck_code_import_callback
except Exception:  # pragma: no cover
    def make_deck_code_import_callback(task):
        def _unavailable():
            task.log_info("导入游戏卡组码：模块未安装或加载失败")
        return _unavailable

try:
    from deck_code_import import make_batch_deck_import_callback
except Exception:  # pragma: no cover
    def make_batch_deck_import_callback(task, mode="chaos"):
        def _unavailable():
            task.log_info("存档配置：模块未安装或加载失败")
        return _unavailable

try:
    from party_presets_ui import make_party_presets_callback
except Exception:  # pragma: no cover
    make_party_presets_callback = None

try:
    from card_browser import make_card_browser_callback
except Exception:  # pragma: no cover
    def make_card_browser_callback(task):
        def _unavailable():
            task.log_info("卡牌图鉴：模块未安装或加载失败")
        return _unavailable

try:
    from run_stats_ui import make_stats_callback
except Exception:  # pragma: no cover
    def make_stats_callback(task):
        def _unavailable():
            task.log_info("运行统计：模块未安装或加载失败")
        return _unavailable

try:
    from codex_settings_ui import make_codex_settings_callback
except Exception:  # pragma: no cover
    def make_codex_settings_callback(task):
        def _unavailable():
            task.log_info("法典设置：模块未安装或加载失败")
        return _unavailable

class ChaosMode(TriggerTask):

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = "自动卡厄思模式"
        self.description = "1. 请主动打开游戏内自动战斗和自动剧情功能。\n2. 国际服玩家请将本模式配置中的\"游戏语言\"设置为繁体中文。"
        self.instructions = """<a href="https://github.com/ok-oldking/ok-py">ok-py</a>"""
        self.trigger_interval = 1
        self.all_texts = []
        # 默认关闭，由用户在界面中手动启停，保持 TriggerTask 自己作为主任务运行
        self.default_config['_enabled'] = False
        self.default_config['配置操作'] = ""
        self.default_config['卡厄斯梦境角色构筑库'] = ""
        self.default_config['游戏语言'] = "简体中文"
        self.default_config['关键词暂停'] = ""
        self.config_description['关键词暂停'] = "多个关键词可用中英文逗号或分号（,，;；）分隔；OCR结果包含任意一个关键词时暂停工具，等待手动接管；留空不启用。"
        self.default_config['刷存档主战员'] = "海德玛丽"
        self.default_config['队伍主战员'] = []
        self.default_config['2号位主战员'] = ""
        self.default_config['3号位主战员'] = ""
        self.default_config['存储数据保存上限大于多少'] = 120
        self.default_config['存储数据保存上限小于多少'] = 0
        self.default_config['拉黑法典'] = []
        self.default_config['法典合成难度'] = 0
        self.default_config['保留大于多少TB的存档'] = 62000
        self.default_config['领取奖励(只使用验证卡)'] = False
        # 事件任务优先级列表, 匹配到包含对应文字的选项时会优先选择
        self.default_config['任务优先级'] = ["复制","信用点增加", "移除"]
        self.default_config['拉黑任务'] = ["咒术卡牌", "压力"]
        self.default_config['命运优先级'] = []
        self.default_config['拉黑命运'] = []
        # 闪光卡牌优先级配置，按列表顺序匹配卡牌名称与描述的组合文本
        self.default_config['闪光优先级'] = [
            "剑雨感应：生成2张极光剑",
            "剑雨赋予其回收",
            "缕光芒80%",
            "缕光芒216%",
            "展开极光70%",
            "展开极光安息唯一",
            "展开极光200%",
        ]
        # 卡牌策略配置 (列表)
        self.default_config['移除卡牌列表'] = ["剑幕", "剑光", "水之伞", "海潮的庇护", "作战分析"]
        self.default_config['闪光卡牌列表'] = ["展开极光", "剑雨", "缕光芒", "一缕光芒", "万众英雄"]
        self.default_config['复制卡牌列表'] = ["展开极光", "剑雨", "缕光芒", "一缕光芒", "万众英雄"]
        self.default_config['需要冥想的卡牌'] = ["剑雨", "展开极光"]
        self.default_config['多少信用点以上冥想'] = 300
        self.default_config['冥想价格上限'] = 199
        self.default_config['休息回血血量阈值'] = 65
        self.default_config['局内是否训练'] = True
        self.default_config['多少信用点以上在商店删卡'] = 300
        self.default_config['商店删卡价格'] = 100
        self.default_config['商店刷新信用点阈值'] = 300
        self.default_config['装备1号位优先级'] = ["蚀化臂铠"]
        self.default_config['装备2号位优先级'] = ["拷问工具箱"]
        self.default_config['装备3号位优先级'] = ["异象石碑"]
        self.default_config['装备按推荐分配'] = True
        self.default_config['拉黑装备'] = []
        self.default_config['塞内图斯目标装备'] = ""
        self.default_config['塞内图斯刷装备'] = False
        self.default_config['不毕业不换图'] = False
        self.default_config['刻印刷取'] = False
        self.default_config['首层未刷到刻印重开'] = False
        self.default_config['最终战前已命中词条至少为多少'] = 0
        self.default_config['刻印优先级'] = []
        self.default_config['卡牌奖励优先级'] = ["梦之边境"]
        self.default_config['卡组构筑码已应用'] = {}
        self.default_config['卡组构筑码'] = ""
        self.default_config['指定记忆卡牌'] = ""
        self.default_config['加工记忆'] = False
        self.default_config['加工记忆词条'] = ""
        self.default_config['记忆页图像识别'] = True
        self.default_config['新场地图标处理'] = True
        self.default_config['图钉优先'] = True
        self.default_config['选卡只认图钉'] = False
        self.default_config['首层刷特定闪光'] = False
        self.default_config['刷空档'] = False
        self.default_config['优先使用金币治疗'] = True
        self.default_config['治疗崩溃'] = True
        self.default_config['优先移除基础牌'] = True
        self.default_config['进入商店'] = False
        self.default_config['指定面具卡牌'] = "丢弃最多2张卡牌"
        self.default_config['面具卡牌刻印'] = "自身攻击卡牌伤害总量提升30%"
        self.default_config['刷初始卡牌'] = ""
        self.default_config['只打第一层'] = False
        # 路线节点优先级 (列表), 越靠前优先级越高
        self.default_config['路线优先级'] = ["休息", "事件", "小怪", "精英"]
        self.default_config['几轮后停止(0为不停止)'] = 0
        self.default_config['第几层boss前自动暂停'] = "不暂停"
        self.node_status = {"shop": False, "flash_or_rest": False, "reach_final_boss": False, "final_boss_battle": False, "pass_final_boss_count": 0, 
                            "total_rounds": 0, "success_rounds": 0, "node_count": 0, "enter_new_node": False, "node_type": "",
                            "is_escaped": False, "save_target_member": False,
                            "target_mask_card_position": -1,
                            "get_specific_flash": False,
                            "precision_memory_visited": False,
                            "removed_card_count": 0,
                            "neutral_card_count": 0}
        self.member_status = {
            "equipment": {
                "names": ["", "", ""],
                "descriptions": ["", "", ""],
                "qualities": ["", "", ""],
                "engravings": [
                    {"type": "", "text": "", "rank": None},
                    {"type": "", "text": "", "rank": None},
                    {"type": "", "text": "", "rank": None},
                ],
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
                    {'text': '导入游戏卡组码', 'callback': make_deck_code_import_callback(self)},
                    {'text': '存档配置', 'callback': (
                        make_party_presets_callback(self, 'chaos')
                        if make_party_presets_callback is not None
                        else make_batch_deck_import_callback(self, 'chaos'))},
                    {'text': '卡牌图鉴', 'callback': make_card_browser_callback(self)},
                    {'text': '文本修正', 'callback': self._open_text_corrections},
                    {'text': '法典设置', 'callback': make_codex_settings_callback(self)},
                    {'text': '运行统计', 'callback': make_stats_callback(self)},
                    {'text': '导出配置码', 'callback': make_export_callback(self)},
                    {'text': '热门配置', 'callback': self._show_hot_configs},
                    {'text': '保存配置', 'callback': make_save_local_config_callback(self, 'chaos')},
                    {'text': '切换配置', 'callback': make_switch_local_config_callback(self, 'chaos')},
                ],
            },
            '第几层boss前自动暂停': {'type': 'drop_down', 'options': ['不暂停', '1', '2']},
            '存储数据保存上限大于多少': {'min': 0, 'max': 300, 'hidden': True},
            '存储数据保存上限小于多少': {'min': 0, 'max': 300, 'hidden': True},
            '拉黑法典': {'hidden': True},
            '队伍主战员': {'hidden': True},
            '卡组构筑码已应用': {'hidden': True},
            '法典合成难度': {'hidden': True},
            '最终战前已命中词条至少为多少': {'min': 0, 'max': 3},
        }
        # 补全配置说明（之前缺失的注释）
        self.config_description['任务优先级'] = (
            "事件选项里优先选择包含这些关键词的任务，按列表顺序匹配。"
        )
        self.config_description['拉黑任务'] = (
            "事件选项描述包含这些关键词时不选。"
        )
        self.config_description['命运优先级'] = (
            "命运/抉择页面优先选择包含这些关键词的选项。"
        )
        self.config_description['拉黑命运'] = (
            "命运/抉择页面描述包含这些关键词时不选。"
        )
        self.config_description['移除卡牌列表'] = (
            "删卡页面优先删除的卡牌；构筑码里标记移除的卡也会写到这里。"
        )
        self.config_description['闪光卡牌列表'] = (
            "闪光/灵光选卡时的候选卡牌。"
        )
        self.config_description['复制卡牌列表'] = (
            "复制卡牌页面优先复制的卡牌。"
        )
        self.config_description['需要冥想的卡牌'] = (
            "需要改效果/加工记忆的卡牌。"
        )
        self.config_description['冥想价格上限'] = (
            "冥想的费用超过该值就不冥想；填 0 表示不限制。"
        )
        self.config_description['局内是否训练'] = (
            "休息区出现免费「训练」时是否执行；训练会给三张中立卡牌并进行三选一。"
        )
        self.config_description['休息回血血量阈值'] = (
            "血量低于该百分比时才使用休息回血；高于该值优先冥想或继续前进。"
        )
        self.config_description['多少信用点以上冥想'] = (
            "信用点大于等于该值时才花钱加工/冥想。"
        )
        self.config_description['商店刷新信用点阈值'] = (
            "德朗商店免费刷新用完后，信用点大于该值才付费刷新。"
        )
        self.config_description['装备1号位优先级'] = (
            "1号位想优先安装的装备，按列表顺序匹配。"
        )
        self.config_description['装备2号位优先级'] = (
            "2号位想优先安装的装备，按列表顺序匹配。"
        )
        self.config_description['装备3号位优先级'] = (
            "3号位想优先安装的装备，按列表顺序匹配。"
        )
        self.config_description['装备按推荐分配'] = (
            "目标主战员不需要的装备，按游戏内「推荐」图标分配给对应战员。"
        )
        self.config_description['拉黑装备'] = (
            "不想给刷存档主战员安装的装备（仍可装给其他战员）。"
        )
        self.config_description['塞内图斯目标装备'] = (
            "塞内图斯掉落的目标装备名，命中才继续，否则退出本局。"
        )
        self.config_description['塞内图斯刷装备'] = (
            "识别到塞内图斯后，检查掉落装备是否为上面的目标装备，不是就退出本局重刷。"
        )
        self.config_description['不毕业不换图'] = (
            "最终Boss前检查三个装备位是否都是各自优先级第1位（开启刻印刷取时还要求刻印词条第1位），"
            "不满足就退出并强删档案重来。"
        )
        self.config_description['刻印刷取'] = (
            "开启后按刻印优先级刷取刻印。"
        )
        self.config_description['首层未刷到刻印重开'] = (
            "第一层没有刷到目标刻印就重开本局。"
        )
        self.config_description['最终战前已命中词条至少为多少'] = (
            "最终boss前至少要命中的刻印词条数量。"
        )
        self.config_description['刻印优先级'] = (
            "优先刷取的刻印词条。"
        )
        self.config_description['卡牌奖励优先级'] = (
            "卡牌奖励/商店单卡页面优先选择的卡牌。"
        )
        self.config_description['指定记忆卡牌'] = (
            "加工记忆页面要寻找并加工的卡牌。"
        )
        self.config_description['加工记忆'] = (
            "是否启用加工记忆功能。"
        )
        self.config_description['加工记忆词条'] = (
            "加工记忆时要刷的词条。"
        )
        self.config_description['记忆页图像识别'] = (
            "是否用图像识别判断精密加工记忆页面。"
        )
        self.config_description['新场地图标处理'] = (
            "进入新场地后自动点击检索/记忆晶体等图标。"
        )
        self.config_description['图钉优先'] = (
            "选卡时优先点击带图钉（构筑标记）的卡。"
        )
        self.config_description['选卡只认图钉'] = (
            "开启后没有图钉的选卡页不再按列表自动选（闪光页会选中间）；关闭时图钉优先、没图钉按列表作为次选。"
        )
        self.config_description['优先使用金币治疗'] = (
            "治疗时优先使用金币。"
        )
        self.config_description['治疗崩溃'] = (
            "角色崩溃/受伤时自动治疗。"
        )
        self.config_description['优先移除基础牌'] = (
            "删卡时优先删除基础牌。"
        )
        self.config_description['进入商店'] = (
            "路线中优先进入商店。"
        )
        self.config_description['指定面具卡牌'] = (
            "指定要获取的面具卡牌。"
        )
        self.config_description['面具卡牌刻印'] = (
            "面具卡牌要刷的刻印。"
        )
        self.config_description['只打第一层'] = (
            "只打第一层就重开本局。"
        )
        self.config_description['路线优先级'] = (
            "路线节点类型的优先顺序。"
        )
        self.config_description['几轮后停止(0为不停止)'] = (
            "运行多少轮后自动停止，0 为不停止。"
        )
        self.config_description['第几层boss前自动暂停'] = (
            "到达第几层的boss前自动暂停。"
        )
        self.config_description['领取奖励(只使用验证卡)'] = (
            "领取奖励时只使用验证卡。"
        )
        self.config_description['保留大于多少TB的存档'] = (
            "清理存档时，只保留大于该大小(TB)的存档。"
        )
        self.config_description['拉黑法典'] = (
            "法典合成时跳过的词条。"
        )
        self.config_description['法典合成难度'] = (
            "法典合成时允许的最高难度。"
        )

        self.config_type['刷存档主战员'] = {
            'type': 'member_row',
            'keys': ['刷存档主战员', '2号位主战员', '3号位主战员'],
            'folder': os.path.join(os.path.dirname(__file__), 'assets', 'portraits'),
        }
        self.config_type['2号位主战员'] = {'hidden': True}
        self.config_type['3号位主战员'] = {'hidden': True}
        # 卡牌/装备列表：和主战员立绘一样，用图标选择器（+ 弹出全部图标）
        for card_key in (
            '闪光优先级',
            '移除卡牌列表',
            '闪光卡牌列表',
            '复制卡牌列表',
            '需要冥想的卡牌',
            '卡牌奖励优先级',
        ):
            self.config_type[card_key] = {'type': 'item_select', 'kind': 'card'}
        for equip_key in (
            '装备1号位优先级',
            '装备2号位优先级',
            '装备3号位优先级',
            '拉黑装备',
        ):
            self.config_type[equip_key] = {'type': 'item_select', 'kind': 'equip'}
        self.config_type['卡厄斯梦境角色构筑库'] = {
            'type': 'button',
            'buttons': [
                {'text': '打开链接', 'callback': self._open_builds_link},
            ],
        }
        self.config_description['游戏语言'] = "国际服请设置为繁体中文"
        self.config_description['卡厄斯梦境角色构筑库'] = (
            "点击「打开链接」用默认浏览器访问 cznbuilds.com 的卡厄斯梦境角色构筑库。"
        )
        self.config_description['刷存档主战员'] = (
            "点击方框中间的「+」弹出全部立绘（按名字首字母 A-Z 排序），选择后名字会自动填到下方输入框；也可直接手动输入名字。"
            "立绘放在 ok_tasks/assets/portraits/，文件名就是主战员名字（如 罗丝薇瑟.png）；"
            "游戏内仍用该名字在信息统计页面做 OCR 匹配，所以名字需要和游戏内一致。"
        )
        self.config_description['存储数据保存上限大于多少'] = (
            "赛季卡厄思（再次观测）与零式系统（重新合成）的目标pt上限（如填150则刷到>=150pt才进入）；赛季货币不足时会自动停止刷新并直接进入。"
        )
        self.config_description['多少信用点以上在商店删卡'] = (
            "信用点大于等于该值时才在德朗商店购买「移除卡牌」删卡；低于该值不买删卡，继续看商品。"
        )
        self.config_description['商店删卡价格'] = (
            "商店删卡价格超过该值时不购买删卡；填 0 表示不限制。"
        )
        self.config_description['闪光优先级'] = (
            "卡牌名称和描述无需完整填写，输入几个关键字即可，但顺序须与游戏原文一致。"
        )
        self.config_description['卡组构筑码'] = (
            "粘贴游戏内导出的卡组构筑码。设置后会在任务启动/运行时按最高权重覆盖："
            "闪光优先级、闪光卡牌列表、复制卡牌列表、需要冥想的卡牌，以及把码里标记为移除的卡写入移除卡牌列表。"
            "留空不生效；修改后会重新覆盖。"
        )
        self.config_description['刷初始卡牌'] = (
            "填写目标卡牌名称后反复刷新初始卡牌；不能与“刷空档”同时使用。"
        )
        self.config_description['刷空档'] = (
            "初始任务必须包含“移除2张”，否则重新开始；不能与“刷初始卡牌”同时使用。"
        )
        self.config_description['首层刷特定闪光'] = (
            "默认刷闪光优先级第一张，可刷神闪，第一层没刷出自动逃脱"
        )
        self.config_description['2号位主战员'] = (
            '队伍从左往右第2位主战员，用于过滤2号位的卡牌列表。'
        )
        self.config_description['3号位主战员'] = (
            '队伍从左往右第3位主战员，用于过滤3号位的卡牌列表。'
        )

    def _config_order_fix(self):
        """显示顺序：把「卡牌奖励优先级」放到「需要冥想的卡牌」下面。"""
        order = list(self.default_config.keys())
        changed = False
        if "卡牌奖励优先级" in order and "需要冥想的卡牌" in order:
            order.remove("卡牌奖励优先级")
            target_index = order.index("需要冥想的卡牌") + 1
            order.insert(target_index, "卡牌奖励优先级")
            changed = True
        # 「局内是否训练」放到「拉黑命运」下面
        if "局内是否训练" in order and "拉黑命运" in order:
            order.remove("局内是否训练")
            order.insert(order.index("拉黑命运") + 1, "局内是否训练")
            changed = True
        if changed:
            self.default_config = {key: self.default_config[key] for key in order}

    def load_config(self):
        self._config_order_fix()
        migrate_flash_priority_config_file(self)
        migrate_game_language_config_file(self)
        super().load_config()

    def enable(self):
        """开启卡厄思模式时自动禁用出击模式，重置状态并迁移配置。"""
        from SortieMode import SortieMode
        sortie = og.executor.get_task_by_class(SortieMode)
        if sortie and sortie.enabled:
            sortie.disable()
        reset_all_status(self)
        _migrate_route_boss_to_elite(self)
        _install_click_guard(self)
        # 兼容旧配置：2/3 号位列表已并入 1 号位，这里一次性合并后清空
        for _base in ('闪光优先级', '移除卡牌列表', '闪光卡牌列表', '复制卡牌列表', '需要冥想的卡牌'):
            _merged = list(self.config.get(_base) or [])
            for _suffix in ('2', '3'):
                for _name in list(self.config.get(_base + _suffix) or []):
                    if _name and _name not in _merged:
                        _merged.append(_name)
                if self.config.get(_base + _suffix):
                    self.config[_base + _suffix] = []
            if _merged != list(self.config.get(_base) or []):
                self.config[_base] = _merged
                self.log_info(f"已把 2/3 号位列表合并到「{_base}」：{_merged}")
        self._apply_deck_code()
        super().enable()

    def _check_upload_if_needed(self):
        check_upload_if_needed(self, "chaos")

    def _show_hot_configs(self):
        show_hot_configs_dialog(self, "chaos")

    def _open_builds_link(self):
        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QDesktopServices

        QDesktopServices.openUrl(QUrl("https://www.cznbuilds.com/"))

    def _open_text_corrections(self):
        """用系统默认编辑器打开本地文本修正表（缺失时生成模板）。"""
        import os

        configs_dir = os.path.join(
            os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "configs"
        )
        path = os.path.join(configs_dir, "文本修正.txt")
        try:
            if not os.path.exists(path):
                os.makedirs(configs_dir, exist_ok=True)
                with open(path, "w", encoding="utf-8") as handle:
                    handle.write(
                        "# 本地文本修正表\n"
                        "# 格式：原文 => 修正后文本（每行一条，# 开头为注释）\n"
                        "# 同时作用于 OCR 匹配和「从库选」图鉴文本，约 2 秒热加载。\n"
                    )
            os.startfile(path)
        except Exception as exc:
            self.log_info(f"打开文本修正表失败：{exc}")

    def _apply_deck_code(self):
        """卡组构筑码：解析后与一号位列表合并——一号位手动选择排最前，构筑码内容补在后面。"""
        code = str(self.config.get('卡组构筑码') or '').strip()
        if not code:
            self._applied_deck_code = ''
            return
        if code == getattr(self, '_applied_deck_code', ''):
            filled = getattr(self, '_applied_deck_keys', None) or []
            if not filled or all(self.config.get(key) for key in filled):
                return
            self.log_info("卡牌列表被清空（如更换主战员），按构筑码顺序重新补全")
        self._applied_deck_code = code
        try:
            from deck_code_import import decode_code, build_config_patch

            decoded = decode_code(code)
            patch = build_config_patch(decoded)
        except Exception as exc:
            self.log_info(f"卡组构筑码解析失败：{exc}")
            return
        applied = []
        applied_before = self.config.get('卡组构筑码已应用') or {}
        if not isinstance(applied_before, dict):
            applied_before = {}
        for key in ('闪光优先级', '闪光卡牌列表', '复制卡牌列表', '需要冥想的卡牌'):
            values = patch.get(key)
            if not values:
                continue
            previous = list(applied_before.get(key) or [])
            current = list(self.config.get(key) or [])
            # 一号位里手动加/改的卡：排在构筑码前面，作为第一优先级
            manual = [name for name in current if name not in previous]
            merged = list(manual)
            for name in values:
                if name not in merged:
                    merged.append(name)
            self.config[key] = merged
            applied_before[key] = list(values)
            applied.append(key)
        removed = []
        for record in decoded.get('cards', []):
            name = str(record.get('name') or '').strip()
            if record.get('removed') and name and name not in removed:
                removed.append(name)
        if removed:
            key = '移除卡牌列表'
            previous = list(applied_before.get(key) or [])
            current = list(self.config.get(key) or [])
            manual = [name for name in current if name not in previous]
            merged = list(manual)
            for name in removed:
                if name not in merged:
                    merged.append(name)
            self.config[key] = merged
            applied_before[key] = list(removed)
            applied.append('移除卡牌列表')
        self.config['卡组构筑码已应用'] = applied_before
        if applied:
            self._applied_deck_keys = list(applied)
            self.log_info(
                f"卡组构筑码（{decoded.get('char_name') or '未知角色'}）已覆盖：{'、'.join(applied)}"
                "（一号位手动选择的卡为第一优先级，构筑码内容补在后面）"
            )
        else:
            self.log_info("卡组构筑码没有解析出可覆盖的卡牌列表")

    def _match_senetus_image(self):
        """用怪物图（assets/images/senetus.png）匹配塞内图斯是否出现在画面中。"""
        import cv2
        import numpy as np

        frame = getattr(self, 'frame', None)
        if frame is None:
            return False
        path = os.path.join(
            os.path.dirname(os.path.abspath(__file__)), 'assets', 'images', 'senetus.png'
        )
        if not os.path.isfile(path):
            return False
        stamp = os.path.getmtime(path)
        cache = getattr(self, '_senetus_template_cache', None)
        if cache is None or cache[0] != stamp:
            template = cv2.imdecode(np.fromfile(path, dtype=np.uint8), cv2.IMREAD_COLOR)
            cache = (stamp, template)
            self._senetus_template_cache = cache
        template = cache[1]
        if template is None:
            return False
        height, width = frame.shape[:2]
        # 半分辨率匹配：整只怪物的身体轮廓，远比其他页面稳定
        small = cv2.resize(
            frame, (width // 2, height // 2), interpolation=cv2.INTER_AREA
        )
        roi = small[
            int(small.shape[0] * 0.05):int(small.shape[0] * 0.90),
            int(small.shape[1] * 0.28):int(small.shape[1]),
        ]
        if roi.size == 0:
            return False
        best_score = 0.0
        best_scale = 1.0
        # 模板按 2560 宽截取；半分辨率匹配时按当前分辨率换算基础缩放，
        # 这样 1080p(0.75x)、1440p(1.0x)、4K(1.5x) 都能匹配
        base_scale = 0.5 * (width / 2560.0)
        for factor in (0.88, 0.94, 1.00, 1.06, 1.12):
            scale = base_scale * factor
            target_w = max(8, int(template.shape[1] * scale))
            target_h = max(8, int(template.shape[0] * scale))
            if target_w >= roi.shape[1] or target_h >= roi.shape[0]:
                continue
            scaled = cv2.resize(template, (target_w, target_h), interpolation=cv2.INTER_AREA)
            try:
                result = cv2.matchTemplate(roi, scaled, cv2.TM_CCOEFF_NORMED)
            except cv2.error:
                continue
            _, max_val, _, _ = cv2.minMaxLoc(result)
            if max_val > best_score:
                best_score = max_val
                best_scale = scale
            if max_val >= 0.82:
                self.log_info(
                    f"图片匹配到塞内图斯（相似度={max_val:.3f}，缩放={scale}）"
                )
                return True
        now = time.time()
        if now - getattr(self, "_senetus_score_log_time", 0.0) >= 10.0:
            self._senetus_score_log_time = now
            self.log_info(
                f"塞内图斯图片匹配未命中，最高相似度={best_score:.3f}（缩放={best_scale}）"
            )
        return False

    def _check_senetus(self):
        """监视「塞内图斯」出现：OCR 名字或怪物图匹配，二者任一命中即可。"""
        if not bool(self.config.get('塞内图斯刷装备', False)):
            return
        node_status = getattr(self, 'node_status', None)
        if isinstance(node_status, dict) and node_status.get('senetus_seen'):
            return
        found = any('塞内图斯' in (getattr(text, 'name', '') or '') for text in self.all_texts)
        source = '名字'
        if not found:
            now = time.time()
            if now - getattr(self, '_senetus_last_match', 0.0) < 2.0:
                return
            self._senetus_last_match = now
            found = self._match_senetus_image()
            source = '图片'
        if not found:
            return
        if isinstance(node_status, dict):
            node_status['senetus_seen'] = True
        self.log_info(
            "检测到「塞内图斯」出现（%s匹配），目标装备=「%s」"
            % (
                source,
                str(self.config.get('塞内图斯目标装备', '') or '').strip() or '未填写',
            )
        )

    def run(self):
        self._apply_deck_code()
        # 每帧执行一次 OCR 并转简体, 供各页面处理函数复用
        self.all_texts = _simplify_texts(self.ocr())
        self._check_senetus()
        # 依次尝试各页面处理函数, 命中(返回 True)即结束本次循环
        for handle_page in utils_chaos.PAGE_HANDLERS:
            if handle_page(self):
                return
        # 帧末尾检查是否需要上传配置
        self._check_upload_if_needed()
