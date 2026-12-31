"""
自动录制时间段测试
==================
不依赖真实麦克风 / Qt：时间窗计算是纯函数，ScheduleRunner 的开始/停止
由假实现注入，直接走真实 tick 逻辑。
运行：runtime\\python\\python.exe tests\\test_schedule.py
"""
from __future__ import annotations

import sys
from datetime import datetime
from pathlib import Path

APP = Path(__file__).resolve().parent.parent / "app"
sys.path.insert(0, str(APP))

import config as appconfig
import schedule as sc

PASS, FAIL = [], []


def check(name, cond, detail=""):
    if cond:
        PASS.append(name)
        print(f"  PASS  {name} {detail}")
    else:
        FAIL.append(name)
        print(f"  FAIL  {name} {detail}")


MON = datetime(2026, 12, 28)        # 周一
TUE = datetime(2026, 12, 29)
FRI = datetime(2027, 1, 1)
SAT = datetime(2026, 12, 26)
SUN = datetime(2026, 12, 27)


def at(base, h, m=0, s=0):
    return base.replace(hour=h, minute=m, second=s, microsecond=0)


def test_defaults():
    n = sc.normalize({})
    check("默认未启用", n["enabled"] is False)
    check("默认勾选周一至周五", n["days"] == [True, True, True, True, True, False, False],
          str(n["days"]))
    check("默认 09:00-18:00", n["start"] == "09:00" and n["end"] == "18:00")
    check("config.DEFAULTS 带 schedule", "schedule" in appconfig.DEFAULTS)
    check("config 默认值与 schedule 一致",
          appconfig.DEFAULTS["schedule"] == sc.DEFAULTS)


def test_normalize_robust():
    n = sc.normalize(None)
    check("normalize(None) 不抛", n["days"] == sc.DEFAULTS["days"])
    n = sc.normalize({"days": [1, 0, 1], "start": "8:5", "end": "25:00"})
    check("days 长度不对回退默认", n["days"] == sc.DEFAULTS["days"])
    check("start '8:5' 规整为 08:05", n["start"] == "08:05")
    check("end '25:00' 非法回退 18:00", n["end"] == "18:00")
    n = sc.normalize({"days": [1, 0, 1, 0, 1, 0, 0], "start": "7:30", "end": "9:05"})
    check("days 转 bool", n["days"] == [True, False, True, False, True, False, False])
    check("时间规整", n["start"] == "07:30" and n["end"] == "09:05")
    n = sc.normalize({"enabled": "yes", "start": "abc", "end": None})
    check("非法时间回退默认", n["start"] == "09:00" and n["end"] == "18:00")
    check("enabled 转 bool", n["enabled"] is True)


def test_day_window():
    s = sc.normalize({"enabled": True})
    check("08:59:59 未到点", sc.current_window(s, at(MON, 8, 59, 59)) is None)
    w = sc.current_window(s, at(MON, 9, 0, 0))
    check("09:00:00 进入时间窗（左闭）", w is not None and w == (at(MON, 9), at(MON, 18)),
          str(w))
    w = sc.current_window(s, at(MON, 17, 59, 59))
    check("17:59:59 仍在时间窗", w is not None)
    check("18:00:00 已结束（右开）", sc.current_window(s, at(MON, 18, 0, 0)) is None)
    check("周六默认不录", sc.current_window(s, at(SAT, 10)) is None)
    check("周日默认不录", sc.current_window(s, at(SUN, 10)) is None)
    check("周五仍在默认范围内", sc.current_window(s, at(FRI, 10)) is not None)


def test_all_days():
    s = sc.normalize({"enabled": True, "days": [True] * 7})
    check("勾选每天后周末也录",
          sc.current_window(s, at(SAT, 10)) is not None
          and sc.current_window(s, at(SUN, 10)) is not None)


def test_overnight():
    s = sc.normalize({"enabled": True, "days": [True, False, False, False, False, False, False],
                      "start": "22:00", "end": "06:00"})
    check("跨夜：周一 21:59 未开始", sc.current_window(s, at(MON, 21, 59)) is None)
    w = sc.current_window(s, at(MON, 22, 0))
    check("跨夜：周一 22:00 开始，到周二 06:00",
          w is not None and w == (at(MON, 22), at(TUE, 6)), str(w))
    check("跨夜：周二 05:59 仍在窗内", sc.current_window(s, at(TUE, 5, 59)) is not None)
    check("跨夜：周二 06:00 结束", sc.current_window(s, at(TUE, 6)) is None)
    check("跨夜：周二 23:00 不录（周二未勾选）", sc.current_window(s, at(TUE, 23)) is None)


def test_equal_start_end_is_24h():
    s = sc.normalize({"enabled": True, "days": [True, False, False, False, False, False, False],
                      "start": "09:00", "end": "09:00"})
    w = sc.current_window(s, at(MON, 9))
    check("起止相同=24小时（周一九点到周二九点）",
          w is not None and w == (at(MON, 9), at(TUE, 9)), str(w))
    check("24小时窗：周一 23:00 在内", sc.current_window(s, at(MON, 23)) is not None)
    check("24小时窗：周二 08:59 在内", sc.current_window(s, at(TUE, 8, 59)) is not None)
    check("24小时窗：周二 09:00 结束", sc.current_window(s, at(TUE, 9)) is None)


def test_next_window_and_describe():
    s = sc.normalize({"enabled": True})
    nxt = sc.next_window(s, at(MON, 8))
    check("next_window 周一 08:00 → 当天 09:00", nxt == (at(MON, 9), at(MON, 18)), str(nxt))
    nxt = sc.next_window(s, at(MON, 10))
    check("next_window 周一 10:00 → 周二 09:00", nxt == (at(TUE, 9), at(TUE, 18)), str(nxt))
    nxt = sc.next_window(s, at(FRI, 19))
    check("next_window 周五 19:00 → 下周一 09:00",
          nxt is not None and nxt[0] == at(datetime(2027, 1, 4), 9), str(nxt))
    check("describe 未启用", "未启用" in sc.describe_next(sc.normalize({}), at(MON, 10)))
    check("describe 进行中", "进行中" in sc.describe_next(s, at(MON, 10)))
    txt = sc.describe_next(s, at(MON, 19))
    check("describe 下次", "下次" in txt and "明天 09:00" in txt, txt)
    txt_same = sc.describe_next(s, at(MON, 7))
    check("describe 当天", "今天 09:00" in txt_same, txt_same)
    s_no = sc.normalize({"enabled": True, "days": [False] * 7})
    check("describe 未勾星期", "没有勾选" in sc.describe_next(s_no, at(MON, 10)))


class Harness:
    def __init__(self, sched, now):
        self.sched = sched
        self.now = now
        self.recording = False
        self.fail = False
        self.starts = []
        self.stops = 0
        self.events = []
        self.runner = sc.ScheduleRunner(
            start=self._start,
            stop=self._stop,
            is_recording=lambda: self.recording,
            now=lambda: self.now,
            event=self.events.append,
        )

    def _start(self):
        self.starts.append(self.now)
        if self.fail:
            return {"ok": False, "msg": "麦克风被占用"}
        self.recording = True
        return {"ok": True}

    def _stop(self):
        self.stops += 1
        self.recording = False

    def at(self, dt):
        self.now = dt
        return self.runner.tick(self.sched)


def test_runner_basic():
    s = sc.normalize({"enabled": True})
    h = Harness(s, at(MON, 8, 59))
    check("到点前不动", h.at(at(MON, 8, 59, 59)) is None and not h.starts)
    check("09:00 自动开始", h.at(at(MON, 9)) == "start" and h.recording and len(h.starts) == 1)
    check("同一窗口不重复开始", h.at(at(MON, 9, 0, 2)) is None and len(h.starts) == 1)
    check("中途不重复开始", h.at(at(MON, 12)) is None and len(h.starts) == 1)
    check("18:00 自动停止", h.at(at(MON, 18)) == "stop" and h.stops == 1 and not h.recording)
    check("停止后不重复停止", h.at(at(MON, 18, 0, 2)) is None and h.stops == 1)
    check("开始/停止都有事件", any("开始" in e for e in h.events) and any("结束" in e for e in h.events))


def test_runner_manual_stop_suppresses_window():
    s = sc.normalize({"enabled": True})
    h = Harness(s, at(MON, 9))
    h.at(at(MON, 9))
    check("先自动开始", h.recording and len(h.starts) == 1)
    # 模拟用户手动停止：录音变 False，但没走 runner 的 stop
    h.recording = False
    check("用户手动停止后本窗口不重启", h.at(at(MON, 10)) is None and len(h.starts) == 1)
    check("继续等也不重启", h.at(at(MON, 15)) is None and len(h.starts) == 1)
    check("有提示说明本时段不再开始", any("不再自动开始" in e for e in h.events))
    check("下一个时间窗（周二 09:00）恢复自动开始",
          h.at(at(TUE, 9)) == "start" and len(h.starts) == 2)


def test_runner_manual_recording_untouched():
    s = sc.normalize({"enabled": True})
    h = Harness(s, at(MON, 9))
    h.recording = True          # 用户手动开的录音
    h.at(at(MON, 9))
    check("手动录音中不抢占、不另起", h.recording and not h.starts)
    h.at(at(MON, 18))
    check("时段结束不停止手动录音", h.stops == 0 and h.recording)


def test_runner_disabled_and_disable_while_active():
    s = sc.normalize({"enabled": False})
    h = Harness(s, at(MON, 9))
    check("未启用不动作", h.at(at(MON, 9)) is None and not h.starts)
    s2 = sc.normalize({"enabled": True})
    h2 = Harness(s2, at(MON, 9))
    h2.at(at(MON, 9))
    h2.sched["enabled"] = False
    check("启用中被关闭：停掉自己启动的录音", h2.at(at(MON, 10)) == "stop" and h2.stops == 1)


def test_runner_retry_on_failure():
    s = sc.normalize({"enabled": True})
    h = Harness(s, at(MON, 8, 55))
    h.fail = True
    h.at(at(MON, 9))
    check("开始失败不置 active", not h.recording and len(h.starts) == 1)
    h.at(at(MON, 9, 5))
    check("失败后重试", len(h.starts) == 2)
    fails = [e for e in h.events if "未能开始" in e]
    check("失败提示不刷屏（同一窗口只报一次）", len(fails) == 1, str(fails))
    h.fail = False
    h.at(at(MON, 9, 10))
    check("失败后重试成功", h.recording and len(h.starts) == 3)
    h.at(at(MON, 18))
    check("成功开始的仍能到点停止", h.stops == 1)


def test_runner_overnight():
    s = sc.normalize({"enabled": True, "days": [True] + [False] * 6,
                      "start": "22:00", "end": "06:00"})
    h = Harness(s, at(MON, 21, 59))
    check("跨夜：21:59 未开始", h.at(at(MON, 21, 59)) is None)
    check("跨夜：22:00 开始", h.at(at(MON, 22)) == "start" and h.recording)
    check("跨夜：周二 05:59 仍在录", h.at(at(TUE, 5, 59)) is None and h.recording)
    check("跨夜：周二 06:00 停止", h.at(at(TUE, 6)) == "stop" and not h.recording)


def test_runner_24h_equal_start_end():
    s = sc.normalize({"enabled": True, "days": [True] + [False] * 6,
                      "start": "09:00", "end": "09:00"})
    h = Harness(s, at(MON, 9))
    check("起止相同：周一 09:00 开始", h.at(at(MON, 9)) == "start")
    check("起止相同：周二 08:59 仍在录", h.at(at(TUE, 8, 59)) is None and h.recording)
    check("起止相同：周二 09:00 停止", h.at(at(TUE, 9)) == "stop")


def test_wiring():
    gui_src = (APP / "gui.py").read_text(encoding="utf-8")
    svc_src = (APP / "service.py").read_text(encoding="utf-8")
    check("界面有启用勾选", "启用自动录制时间段" in gui_src)
    check("界面有起止时间控件", "QTimeEdit" in gui_src and "setDisplayFormat(\"HH:mm\")" in gui_src)
    check("界面有星期复选", "chk_days" in gui_src and "WEEKDAY_CN" in gui_src)
    check("保存时写入 schedule", 'self.cfg["schedule"] = sched' in gui_src)
    check("服务 boot 启动排期线程", "target=self._schedule_loop" in svc_src)
    check("排期到点走 cmd_stop + finish_session",
          "def _schedule_stop" in svc_src and "self.cmd_stop()" in svc_src
          and "self.finish_session" in svc_src)
    check("排期事件回调接到界面日志", "self.svc.on_event = self._emit_log" in gui_src)
    # 保存设置会重启服务；飞书长连接必须能活下来，否则保存一次设置飞书就失联。
    feishu_src = (APP / "feishu.py").read_text(encoding="utf-8")
    check("飞书长连接每次启动用独立事件循环", "_lark_ws_client.loop = new_loop" in feishu_src)
    check("飞书长连接可停止、可探活", "def stop(self" in feishu_src and "def is_alive(self)" in feishu_src)
    check("服务重启时沿用凭据未变的长连接", "bot.svc = self.svc" in gui_src
          and "self._feishu_creds == creds" in gui_src)
    check("退出时停止飞书长连接", "self._feishu_bot.stop(timeout=1.0)" in gui_src)


def test_window_fits_schedule_controls():
    """回归：主窗口开窗时必须装得下排期控件。

    曾经的事故：Qt 把未指定尺寸的顶层窗口高度压到屏幕 2/3（640px），
    内容需要 ~758px，外层布局把排期那几行挤成 0 高——控件对象还在、UIA 也查得到，
    但像素里什么都看不到（用户看到的仍是「老界面」）。这里离屏起一个真实
    主窗口（跳过服务/托盘，只建界面），断言窗口高度、设置框和排期容器都达到 sizeHint。
    """
    # 自带的 PySide6 只带了 windows 平台插件，没有 offscreen；
    # WA_DontShowOnScreen 让窗口走真实的布局/绘制流程但不显示在屏幕上。
    import gui
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication, QFrame, QMainWindow
    qapp = QApplication.instance() or QApplication([])
    w = gui.RecWindow.__new__(gui.RecWindow)
    QMainWindow.__init__(w)
    w.setMinimumSize(660, 600)
    w.cfg = gui.deep_merge(gui.DEFAULTS, {})
    w._build_ui()
    w._fit_window_size()
    w.setAttribute(Qt.WA_DontShowOnScreen, True)
    w.show()
    for _ in range(10):
        qapp.processEvents()
    hint = w.sizeHint()
    sched = w.chk_schedule.parent()
    box = w.findChild(QFrame, "settingsBox")
    check("开窗高度不低于内容所需", w.height() >= hint.height(),
          f"win={w.height()} hint={hint.height()}")
    check("窗口最小高度钉在内容高度", w.minimumHeight() >= hint.height())
    check("设置框拿到完整高度", box.height() >= box.sizeHint().height(),
          f"box={box.height()} hint={box.sizeHint().height()}")
    check("排期容器没有被挤扁", sched.height() >= sched.sizeHint().height() >= 60,
          f"sched={sched.height()} hint={sched.sizeHint().height()}")
    check("排期控件有可见高度", w.chk_schedule.height() >= 12 and w.ed_sched_start.height() >= 24
          and all(d.height() >= 12 for d in w.chk_days),
          f"chk={w.chk_schedule.height()} start={w.ed_sched_start.height()}")
    check("排期控件落在窗口可见范围内", sched.mapTo(w, sched.rect().bottomLeft()).y() < w.height())
    w.hide()


def main():
    for fn in (test_defaults, test_normalize_robust, test_day_window, test_all_days,
               test_overnight, test_equal_start_end_is_24h, test_next_window_and_describe,
               test_runner_basic, test_runner_manual_stop_suppresses_window,
               test_runner_manual_recording_untouched,
               test_runner_disabled_and_disable_while_active,
               test_runner_retry_on_failure, test_runner_overnight,
               test_runner_24h_equal_start_end, test_wiring,
               test_window_fits_schedule_controls):
        print(f"\n[{fn.__name__}]")
        fn()
    print("\n" + "=" * 60)
    print(f"通过 {len(PASS)} / {len(PASS) + len(FAIL)}")
    if FAIL:
        print("失败用例：")
        for f in FAIL:
            print("  -", f)
    print("=" * 60)
    return 0 if not FAIL else 1


if __name__ == "__main__":
    sys.exit(main())
