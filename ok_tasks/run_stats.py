# -*- coding: utf-8 -*-
"""运行状态统计：跑了多少局、成功几次、保留了几份存档。

补丁48（2026-11-21）改为「事件计数」，彻底不再扫描历史日志：
  · 点击「开始」时（StartController.do_start）调用 mark_session_start()：
    本次计数清零，历史累计保留；
  · 任务端每次记录「当前胜率」时（utils.log_node_status）调用
    record_progress(total, success)：total_rounds 增加 = 跑完新局，
    直接把增量累加进统计文件（事件发生在哪里，就在哪里 +1）；
  · 统计落盘在 <配置目录>/run_stats_history.json（不到 1 KB，原子写入），
    读写毫秒级，与几百 MB 的日志文件彻底无关；
  · 任务重开（total_rounds 归零重跑）只重锚基线，不会把历史误加进去。

补丁55（2026-11-22）：「存档配置（份）」这个卡片语义搞错了——它原来读的是
local_config_profiles.json（本地方案份数，跟刷出来的存档毫无关系）。真正该计
的是「对局结束后被保留下来的存档份数」：
  · 「存储数据收集完成」页面里目标主战员存档高于「保留大于多少TB的存档」→
    保留 → record_archive_kept() +1；不达标被删掉 → 不计；
  · 保留阈值设为 0（保留全部）也算保留一份，调用方同样 +1；
  · 同一张存档页反复进入判定时由调用方去重，一局最多 +1。

本地配置方案份数仍由 count_profiles() 提供（只读，一次 json 解析），
现在只在统计页的说明文字里显示，不再冒充「存档份数」。
"""
from __future__ import annotations

import datetime
import json
import os
import threading

_LOCK = threading.Lock()
_HISTORY_NAME = "run_stats_history.json"

# 字段白名单：历史文件里出现旧字段/脏数据时自动剔除
_FIELDS = ("total_runs", "total_wins", "session_runs", "session_wins",
           "total_kept", "session_kept",
           "session_started", "last_total", "last_win", "last", "updated")


def _history_path():
    try:
        from ok.util.config import Config
        from ok.util.file import get_relative_path

        return get_relative_path(Config.config_folder, _HISTORY_NAME)
    except Exception:
        return os.path.join(os.getcwd(), "configs", _HISTORY_NAME)


def _empty():
    return {
        "total_runs": 0, "total_wins": 0,
        "session_runs": 0, "session_wins": 0,
        "total_kept": 0, "session_kept": 0,
        "session_started": "", "last_total": None, "last_win": None,
        "last": "", "updated": "",
    }


def _load():
    try:
        with open(_history_path(), encoding="utf-8") as handle:
            data = json.load(handle)
        if isinstance(data, dict):
            out = _empty()
            for key in _FIELDS:
                if key in data:
                    out[key] = data[key]
            return out
    except Exception:
        pass
    return _empty()


def _save(data):
    path = _history_path()
    try:
        folder = os.path.dirname(path)
        if folder:
            os.makedirs(folder, exist_ok=True)
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as handle:
            json.dump(data, handle, ensure_ascii=False)
        os.replace(tmp, path)
    except Exception:
        pass


def _now():
    return datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def mark_session_start():
    """点击「开始」时调用：本次计数清零，历史累计保留。

    基线置 None：任务重启后第一次上报只锚定基线、不计增量，
    避免把上一次会话遗留的 total_rounds 当成新完成的局。
    """
    with _LOCK:
        data = _load()
        data["session_runs"] = 0
        data["session_wins"] = 0
        data["session_kept"] = 0
        data["session_started"] = _now()
        data["last_total"] = None
        data["last_win"] = None
        data["updated"] = data["session_started"]
        _save(data)
        return dict(data)


def record_progress(total_rounds, success_rounds):
    """任务端记录「当前胜率」时调用：total 增加 = 跑完新局。

    返回本次实际计入的 (runs, wins)。
    total 变小（任务/会话重开）时只重锚基线，绝不计负数。
    """
    try:
        total_rounds = int(total_rounds)
    except (TypeError, ValueError):
        total_rounds = 0
    try:
        success_rounds = int(success_rounds)
    except (TypeError, ValueError):
        success_rounds = 0
    with _LOCK:
        data = _load()
        prev_total = data.get("last_total")
        prev_win = data.get("last_win")
        add_runs = add_wins = 0
        if prev_total is None or total_rounds < prev_total:
            # 重开 / 首次上报：只锚定基线
            pass
        elif total_rounds > prev_total:
            add_runs = total_rounds - prev_total
            add_wins = max(0, success_rounds - (prev_win or 0))
        data["last_total"] = total_rounds
        data["last_win"] = success_rounds
        if add_runs:
            data["total_runs"] = data.get("total_runs", 0) + add_runs
            data["total_wins"] = data.get("total_wins", 0) + add_wins
            data["session_runs"] = data.get("session_runs", 0) + add_runs
            data["session_wins"] = data.get("session_wins", 0) + add_wins
            data["last"] = _now()
            data["updated"] = data["last"]
        _save(data)
        return add_runs, add_wins


def record_archive_kept(count=1):
    """保留下一份存档时调用：本次 / 累计的「保留存档」各 +1。

    只统计真正留下来的存档（目标主战员存档高于保留阈值）；
    存档被删掉、或这一局没刷出达标存档，调用方就不要调本函数。

    同一张「存储数据收集完成」页会反复进判定逻辑，去重由调用方负责
    （见 utils_chaos._note_archive_kept），这里只做累加。
    """
    try:
        count = int(count)
    except (TypeError, ValueError):
        count = 1
    if count <= 0:
        return 0
    with _LOCK:
        data = _load()
        data["total_kept"] = int(data.get("total_kept") or 0) + count
        data["session_kept"] = int(data.get("session_kept") or 0) + count
        data["last"] = _now()
        data["updated"] = data["last"]
        _save(data)
        return data["session_kept"]


def count_profiles(config_folder=None):
    """本地「存档配置」方案份数（本地方案数，不是刷出来的存档数）。"""
    try:
        from ok.util.config import Config
        from ok.util.file import get_relative_path

        path = config_folder or get_relative_path(
            Config.config_folder, "local_config_profiles.json")
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict):
            return sum(len(v) for v in data.values() if isinstance(v, dict))
    except Exception:
        pass
    return 0


def _rate(wins, runs):
    return ("%d/%d" % (wins, runs)) if runs else "-"


def _compute():
    with _LOCK:
        data = _load()
    s_runs = data.get("session_runs", 0) or 0
    s_wins = data.get("session_wins", 0) or 0
    t_runs = data.get("total_runs", 0) or 0
    t_wins = data.get("total_wins", 0) or 0
    s_kept = data.get("session_kept", 0) or 0
    t_kept = data.get("total_kept", 0) or 0
    return {
        # 「本次」= 自最近一次点击开始
        "runs": s_runs,
        "wins": s_wins,
        "rate": _rate(s_wins, s_runs),
        # 本次保留下来的存档份数（点「开始」后归零）
        "kept": s_kept,
        # 「累计」= 历史全部
        "total_runs": t_runs,
        "total_wins": t_wins,
        "total_rate": _rate(t_wins, t_runs),
        "total_kept": t_kept,
        # 本地方案份数（只作说明用，不再冒充存档份数）
        "profiles": count_profiles(),
        "session_started": data.get("session_started", ""),
        "last": data.get("last", ""),
        "updated": datetime.datetime.now().strftime("%H:%M:%S"),
    }


# ---- 异步刷新：UI 线程只读最近结果（计算本身毫秒级，仅保持接口兼容） ----

_STATE = {"value": None, "started": 0.0, "busy": False}
_STATE_LOCK = threading.Lock()


def _refresh_worker():
    value = None
    try:
        value = _compute()
    except Exception:
        value = None
    with _STATE_LOCK:
        if value is not None:
            _STATE["value"] = dict(value)
        _STATE["busy"] = False


def latest():
    """最近一次统计结果；从未算过时返回 None。"""
    with _STATE_LOCK:
        return dict(_STATE["value"]) if _STATE["value"] else None


def request_refresh(max_age=1.5):
    """必要时在后台线程重算（同一时刻只跑一个）。

    返回是否真的启动了一次计算。
    """
    import time as _time

    now = _time.time()
    with _STATE_LOCK:
        if _STATE["busy"]:
            return False
        if _STATE["value"] is not None and now - _STATE["started"] < max_age:
            return False
        _STATE["busy"] = True
        _STATE["started"] = now
    threading.Thread(
        target=_refresh_worker, name="RunStatsRefresh", daemon=True).start()
    return True


def snapshot_async(max_age=1.5):
    """UI 用：立刻返回最近结果（可能为 None），并让后台补算。"""
    request_refresh(max_age)
    return latest()


def snapshot():
    """同步计算（仿真与兼容旧调用）；结果同时写入缓存。"""
    import time as _time

    stats = _compute()
    with _STATE_LOCK:
        _STATE["value"] = dict(stats)
        _STATE["started"] = _time.time()
    return stats
