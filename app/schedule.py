"""
自动录制时间段
==============
在指定的星期几、指定的时间窗内自动开始 / 停止录音。

配置（config.json）：
    "schedule": {
        "enabled": false,
        "days": [true, true, true, true, true, false, false],  # 周一..周日
        "start": "09:00",
        "end": "18:00"
    }

时间窗语义：
- days[i] 表示「时间窗从星期 i 开始」；周一=0 … 周日=6。
- start < end ：当天 start 到当天 end（左闭右开）。
- start > end ：跨夜，从当天 start 到次日 end（左闭右开）。
- start == end：视作 24 小时（当天 start 到次日 start）。
- 左边界包含、右边界不包含：09:00 整点会开始，18:00 整点已经算结束。

本模块不依赖 Qt / RecService，纯逻辑 + 一个可单测的 ScheduleRunner。
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta

WEEKDAY_CN = ("周一", "周二", "周三", "周四", "周五", "周六", "周日")

# 默认：周一到周五，朝九晚六（周末不录）。
DEFAULTS = {
    "enabled": False,
    "days": [True, True, True, True, True, False, False],
    "start": "09:00",
    "end": "18:00",
}


def _parse_hm(value, default):
    """把 'HH:MM' 解析成 (h, m)；任何不合法都退回 default，绝不抛。"""
    if isinstance(value, str):
        s = value.strip()
        parts = s.split(":")
        if len(parts) == 2:
            try:
                h, m = int(parts[0]), int(parts[1])
            except ValueError:
                return default
            if 0 <= h <= 23 and 0 <= m <= 59:
                return (h, m)
    return default


def normalize(raw) -> dict:
    """把任意来源（手改配置文件 / 旧版本）的排期归一成合法结构。"""
    raw = raw if isinstance(raw, dict) else {}
    days = raw.get("days")
    if isinstance(days, (list, tuple)) and len(days) == 7:
        norm_days = [bool(x) for x in days]
    else:
        norm_days = list(DEFAULTS["days"])
    sh, sm = _parse_hm(raw.get("start"), (9, 0))
    eh, em = _parse_hm(raw.get("end"), (18, 0))
    return {
        "enabled": bool(raw.get("enabled", DEFAULTS["enabled"])),
        "days": norm_days,
        "start": f"{sh:02d}:{sm:02d}",
        "end": f"{eh:02d}:{em:02d}",
    }


def _window_on_day(sched: dict, day: datetime):
    """day 只取日期。该日勾选了才返回 (start_dt, end_dt)，否则 None。"""
    if not sched["days"][day.weekday()]:
        return None
    sh, sm = _parse_hm(sched["start"], (9, 0))
    eh, em = _parse_hm(sched["end"], (18, 0))
    start = day.replace(hour=sh, minute=sm, second=0, microsecond=0)
    end = day.replace(hour=eh, minute=em, second=0, microsecond=0)
    if end <= start:            # 跨夜 / start == end（24 小时）
        end += timedelta(days=1)
    return start, end


def current_window(sched, now: datetime | None = None):
    """now 落在哪个时间窗里？返回 (start, end) 或 None。"""
    now = now or datetime.now()
    n = normalize(sched)
    # 最多回看 1 天：窗口最长 24 小时，昨天的窗口只可能延续到今天。
    for back in (1, 0):
        w = _window_on_day(n, now - timedelta(days=back))
        if w and w[0] <= now < w[1]:
            return w
    return None


def next_window(sched, now: datetime | None = None):
    """下一个尚未开始的时间窗（严格 start > now）；没有则 None。"""
    now = now or datetime.now()
    n = normalize(sched)
    for ahead in range(0, 8):
        w = _window_on_day(n, now + timedelta(days=ahead))
        if w and w[0] > now:
            return w
    return None


def _short_dt(dt: datetime, now: datetime) -> str:
    days = (dt.date() - now.date()).days
    hm = dt.strftime("%H:%M")
    if days == 0:
        return f"今天 {hm}"
    if days == 1:
        return f"明天 {hm}"
    return f"{dt.month}月{dt.day}日 {WEEKDAY_CN[dt.weekday()]} {hm}"


def describe_next(sched, now: datetime | None = None) -> str:
    """给界面用的一句话：进行中 / 下次什么时候开始 / 未启用。"""
    n = normalize(sched)
    if not n["enabled"]:
        return "自动录制未启用"
    if not any(n["days"]):
        return "已启用，但没有勾选任何星期"
    now = now or datetime.now()
    cur = current_window(n, now)
    if cur:
        return f"自动录制进行中，{_short_dt(cur[1], now)} 自动停止"
    nxt = next_window(n, now)
    if not nxt:
        return "没有可用的时间段"
    return f"下次：{_short_dt(nxt[0], now)} 自动开始"


class ScheduleRunner:
    """把时间窗翻译成「开始 / 停止」动作。

    不依赖 RecService：开始/停止/是否在录音都由调用方注入，方便单测。

    协作规则（避免和手动操作打架）：
    - 只在「窗口里且当前没在录音」时自动开始；
    - 只停「自己开始的那次录音」；
    - 用户（或超时保护）在窗口内提前停掉后，本窗口不再自动重启，
      避免「我明明按了停止，它又自己录上了」。
    """

    def __init__(self, start, stop, is_recording, now=datetime.now,
                 event=None, logger=None):
        self._start = start
        self._stop = stop
        self._is_recording = is_recording
        self._now = now
        self._event = event
        self._log = logger or logging.getLogger("schedule")
        self._active = False        # 当前录音是否由时间段启动
        self._window_key = None     # 当前所在窗口（开始时间的 iso 串）
        self._suppressed = False    # 本窗口内被提前停止过：不再自动开始
        self._failed_key = None     # 本窗口内已经报过开始失败，避免刷屏

    # ---- 给外部看的状态 ----
    @property
    def active(self) -> bool:
        return self._active

    def _say(self, msg: str):
        self._log.info(msg)
        if self._event:
            try:
                self._event(msg)
            except Exception:
                self._log.exception("排期事件回调失败")

    def tick(self, sched):
        """每秒/每几秒调用一次。返回本次动作：'start' | 'stop' | None。"""
        n = normalize(sched)
        now = self._now()

        if not n["enabled"]:
            self._window_key = None
            if self._active:
                self._active = False
                if self._is_recording():
                    self._say("自动录制已关闭，停止当前由时段启动的录音")
                    self._stop()
                    return "stop"
            return None

        win = current_window(n, now)
        if win is None:
            self._window_key = None
            self._suppressed = False
            self._failed_key = None
            if self._active:
                self._active = False
                if self._is_recording():
                    self._say("自动录制时段结束，自动停止并保存")
                    self._stop()
                    return "stop"
            return None

        key = win[0].isoformat()
        if key != self._window_key:
            # 进入新的时间段：重置「本时段手动停过」的抑制。
            self._window_key = key
            self._suppressed = False
            self._failed_key = None

        if self._active:
            if not self._is_recording():
                # 自己启动的录音已经被停掉（手动停止 / 超时保护）。
                self._active = False
                self._suppressed = True
                self._say("自动录制已提前停止，本时段内不再自动开始")
            return None

        if self._suppressed:
            return None
        if self._is_recording():
            return None             # 手动录音中，不接管、也不抢

        r = self._start()
        ok = bool(r.get("ok")) if isinstance(r, dict) else bool(r)
        if ok:
            self._active = True
            self._failed_key = None
            self._say("自动录制时段开始，已自动开始录音")
            return "start"

        msg = r.get("msg", "") if isinstance(r, dict) else ""
        if key != self._failed_key:
            self._failed_key = key
            text = f"自动录制未能开始：{msg}" if msg else "自动录制未能开始"
            self._log.warning(text)
            if self._event:
                try:
                    self._event(text)
                except Exception:
                    self._log.exception("排期事件回调失败")
        return None
