#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""页面层探针：用真实 Chrome 打开直播页，判断播放器是否真的在出画面。

与流层探针（monitor.py 里的 ffmpeg 部分）互补：
    - 流层关心「源站还在不在推流」
    - 页面层关心「用户打开这个网页能不能看到画面」

依赖 playwright（pip install playwright），使用系统已安装的 Chrome，
不需要额外下载浏览器内核。
"""

from __future__ import annotations

import os
import shutil
import tempfile
import threading
import time
from datetime import datetime

# 探针注入页面的采集脚本：一次取回播放器状态 + 画面亮度
PROBE_JS = r"""
() => {
  const out = {
    title: document.title || "",
    videos: document.querySelectorAll("video").length,
    pageErrors: (window.__probeErrors || []).slice(-5),
  };
  const v = document.querySelector("video");
  if (!v) return out;

  const q = v.getVideoPlaybackQuality ? v.getVideoPlaybackQuality() : {};
  const b = v.buffered;
  out.found = true;
  out.width = v.videoWidth;
  out.height = v.videoHeight;
  out.currentTime = v.currentTime;
  out.readyState = v.readyState;
  out.networkState = v.networkState;
  out.paused = v.paused;
  out.muted = v.muted;
  out.bufferedEnd = b.length ? b.end(b.length - 1) : 0;
  out.dropped = q.droppedVideoFrames || 0;
  out.totalFrames = q.totalVideoFrames || 0;
  out.error = v.error ? v.error.code : 0;
  out.errorMessage = v.error && v.error.message ? String(v.error.message).slice(0, 160) : "";
  out.src = (v.currentSrc || "").slice(0, 120);

  // 抽一帧算亮度和方差：方差接近 0 才是真正的纯色黑屏
  try {
    const c = document.createElement("canvas");
    c.width = 64; c.height = 36;
    const ctx = c.getContext("2d", { willReadFrequently: true });
    ctx.drawImage(v, 0, 0, 64, 36);
    const d = ctx.getImageData(0, 0, 64, 36).data;
    let s = 0, s2 = 0, n = 0;
    for (let i = 0; i < d.length; i += 4) {
      const y = 0.299 * d[i] + 0.587 * d[i + 1] + 0.114 * d[i + 2];
      s += y; s2 += y * y; n++;
    }
    out.yavg = s / n;
    out.variance = s2 / n - out.yavg * out.yavg;
  } catch (e) {
    out.yavg = null;
    out.variance = null;
    out.pixelError = String(e && e.name || e);
  }
  return out;
}
"""

INIT_JS = """
window.__probeErrors = [];
window.addEventListener("error", (e) => {
  const t = e && e.target;
  if (t && (t.tagName === "VIDEO" || t.tagName === "SOURCE")) {
    window.__probeErrors.push("媒体加载失败: " + (t.currentSrc || t.src || "").slice(0, 80));
  } else {
    window.__probeErrors.push(String((e && e.message) || "unknown error").slice(0, 160));
  }
}, true);
window.addEventListener("unhandledrejection", (e) => {
  window.__probeErrors.push("Promise: " + String((e && e.reason) || "").slice(0, 120));
});
"""

IPHONE_UA = (
    "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) "
    "AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1"
)

ERROR_TEXT = {
    1: "加载被中止 (MEDIA_ERR_ABORTED)",
    2: "网络错误 (MEDIA_ERR_NETWORK)",
    3: "解码失败 (MEDIA_ERR_DECODE)",
    4: "浏览器不支持该格式 (MEDIA_ERR_SRC_NOT_SUPPORTED)",
}

DEFAULTS = {
    # 每隔多少秒采样一次
    "check_interval": 5.0,
    # 画面多久不推进算卡顿
    "stall_confirm": 20.0,
    # 画面全黑多久算黑屏
    "black_confirm": 20.0,
    # 页面多久打不开算故障
    "load_confirm": 30.0,
    # 亮度低于该值、且方差低于 black_variance 才算黑屏
    "black_yavg": 18.0,
    "black_variance": 30.0,
    # mobile = 用 iPhone UA + 移动视口打开（默认，和手机端用户看到的一致）
    # desktop = 桌面 Chrome 视口
    "device": "mobile",
    # 自定义 UA，留空则用内置的 iPhone Safari UA
    "user_agent": "",
    "viewport": [1366, 800],
    # 允许 https 页面加载 http 流（这个站就是这种混合内容）
    "allow_insecure": True,
    # 跨域视频会让 canvas 被污染、读不到像素，探针浏览器里关掉同源限制（独立临时配置，不影响日常浏览器）
    "read_pixels": True,
}


def _human(sec: float) -> str:
    if sec < 60:
        return f"{sec:.0f} 秒"
    if sec < 3600:
        return f"{sec / 60:.0f} 分钟"
    return f"{sec / 3600:.1f} 小时"


class _Alarm:
    """与流层一致的告警状态机：持续确认 + 恢复确认"""

    def __init__(self, label: str, confirm: float, recover_confirm: float = 0.0):
        self.label = label
        self.confirm = confirm
        self.recover_confirm = recover_confirm
        self.active = False
        self.since = 0.0
        self.alerted = False
        self.recover_since = None

    def update(self, active: bool, now: float):
        if active:
            self.recover_since = None
            if not self.active:
                self.active, self.since, self.alerted = True, now, False
            if not self.alerted and now - self.since >= self.confirm:
                self.alerted = True
                return "start", now - self.since
            return None
        if not self.active:
            return None
        if self.recover_confirm > 0:
            if self.recover_since is None:
                self.recover_since = now
            if now - self.recover_since < self.recover_confirm:
                return None
        duration = now - self.since
        fired = self.alerted
        self.active, self.alerted, self.since = False, False, 0.0
        self.recover_since = None
        return ("end", duration) if fired else None


class PageWorker(threading.Thread):
    """一个页面一个线程，独占一个浏览器上下文"""

    def __init__(self, cfg: dict, hooks: dict):
        super().__init__(daemon=True, name="page-" + cfg["name"])
        self.cfg = {**DEFAULTS, **cfg}
        self.hooks = hooks  # {"log": fn, "notify": fn, "event": fn}
        self._stopped = threading.Event()

        self.state = "starting"
        self.detail = ""
        self.metrics: dict = {}
        self.title = ""
        self.err_count = 0
        self.failed_hosts: list = []
        self._last_advance = 0.0
        self._last_ct = None
        self._shot = None
        self._shot_at = 0.0
        self._shot_lock = threading.Lock()
        self._profile = None
        self._persistent = False

        self.stall_alarm = _Alarm("页面卡顿", self.cfg["stall_confirm"], self.cfg["stall_confirm"])
        self.error_alarm = _Alarm("页面无法播放", self.cfg["stall_confirm"], self.cfg["stall_confirm"])
        self.black_alarm = _Alarm("页面黑屏", self.cfg["black_confirm"], self.cfg["black_confirm"])
        self.load_alarm = _Alarm("页面打不开", self.cfg["load_confirm"], 5.0)

    # ------------------------------------------------------------------ 工具

    def running(self) -> bool:
        return not (self.hooks and self._stopped.is_set())

    def stop_worker(self) -> None:
        self._stopped.set()

    def log(self, msg: str, level: str = "INFO") -> None:
        self.hooks["log"](msg, level)

    def _emit(self, event: str, detail: str, **extra) -> None:
        record = {"stream": self.cfg["name"], "event": event, "detail": detail}
        record.update(extra)
        self.hooks["event"](record)

    def _fire(self, kind: str, alarm: _Alarm, duration: float) -> None:
        name = self.cfg["name"]
        if kind == "start":
            text = f"【页面告警】{name} {alarm.label}\n持续: {duration:.0f}s\n{self.detail}\n地址: {self.cfg['url']}"
            self.log(text, "ALERT")
            self._emit(alarm.label, self.detail)
        else:
            text = f"【页面恢复】{name} {alarm.label}已恢复，持续 {duration:.0f}s"
            self.log(text, "INFO")
            # duration 要单独带上，否则看板上恢复行的「持续」永远是空
            self._emit(alarm.label + "恢复", f"持续 {duration:.0f}s", duration=duration)
        self.hooks["notify"](text)

    def active_alarms(self) -> list[str]:
        """当前正在告警中的类型名，供历史记录判断是否还在持续"""
        out = []
        for alarm in (self.error_alarm, self.stall_alarm, self.black_alarm, self.load_alarm):
            if alarm.active and alarm.alerted:
                out.append(alarm.label)
        return out

    def close_alarms(self) -> None:
        """退出时给还没恢复的告警补一条「中断」，理由同流层"""
        now = time.monotonic()
        for alarm in (self.error_alarm, self.stall_alarm, self.black_alarm, self.load_alarm):
            if not (alarm.active and alarm.alerted):
                continue
            duration = max(0.0, now - alarm.since)
            self._emit(alarm.label + "中断", f"监控进程退出，持续 {duration:.0f}s", duration=duration)
            log(f"[{self.cfg['name']}] 退出时补记 {alarm.label}中断，持续 {duration:.0f}s", "INFO")
            alarm.active = alarm.alerted = False
            alarm.since = 0.0

    # ------------------------------------------------------------ 浏览器生命周期

    def _context_options(self) -> dict:
        """移动端模拟：UA + 视口 + 触摸，尽量贴近手机浏览器"""
        if self.cfg["device"] != "mobile":
            w, h = self.cfg["viewport"]
            return {"viewport": {"width": int(w), "height": int(h)}}
        return {
            "viewport": {"width": 390, "height": 844},
            "user_agent": self.cfg["user_agent"] or IPHONE_UA,
            "is_mobile": True,
            "has_touch": True,
            "device_scale_factor": 3,
        }

    def _launch(self, pw):
        args = [
            "--autoplay-policy=no-user-gesture-required",
            "--mute-audio",
            "--disable-background-timer-throttling",
            "--disable-renderer-backgrounding",
        ]
        if self.cfg["allow_insecure"]:
            args.append("--allow-running-insecure-content")
        opts = self._context_options()
        if self.cfg["read_pixels"]:
            # canvas 读跨域视频像素会被同源策略污染，只能在探针浏览器里关掉；
            # 该开关必须配合独立 user-data-dir，所以这里用持久化上下文（临时目录，用完删除）
            self._profile = tempfile.mkdtemp(prefix="pageprobe-")
            self._persistent = True
            args.append("--disable-web-security")
            try:
                ctx = pw.chromium.launch_persistent_context(
                    self._profile, channel="chrome", headless=True, args=args, **opts
                )
            except Exception as exc:
                self.log(f"[{self.cfg['name']}] 启动系统 Chrome 失败（{exc}），改用 Playwright 内置内核", "WARN")
                ctx = pw.chromium.launch_persistent_context(
                    self._profile, headless=True, args=args, **opts
                )
            ctx.add_init_script(INIT_JS)
            return ctx

        self._persistent = False
        try:
            return pw.chromium.launch(channel="chrome", headless=True, args=args)
        except Exception as exc:
            self.log(f"[{self.cfg['name']}] 启动系统 Chrome 失败（{exc}），改用 Playwright 内置内核", "WARN")
            return pw.chromium.launch(headless=True, args=args)

    def _open(self, browser):
        if self._persistent:
            page = browser.pages[0] if browser.pages else browser.new_page()
            page.on("console", self._on_console)
            page.on("requestfailed", self._on_request_failed)
            page.goto(self.cfg["url"], wait_until="domcontentloaded", timeout=45000)
            return browser, page

        ctx = browser.new_context(**self._context_options())
        ctx.add_init_script(INIT_JS)
        page = ctx.new_page()
        page.on("console", self._on_console)
        page.on("requestfailed", self._on_request_failed)
        page.goto(self.cfg["url"], wait_until="domcontentloaded", timeout=45000)
        return ctx, page

    def _on_console(self, msg) -> None:
        if msg.type != "error":
            return
        text = (msg.text or "").strip()
        if not text:
            return
        self.err_count += 1
        self.log(f"[{self.cfg['name']}] 控制台错误: {text[:140]}", "WARN")

    def _on_request_failed(self, req) -> None:
        try:
            url = req.url
            host = url.split("/")[2] if "//" in url else url
            if host not in self.failed_hosts:
                self.failed_hosts.append(host)
            self.log(f"[{self.cfg['name']}] 请求失败 {req.failure}: {url[:120]}", "WARN")
        except Exception:
            pass

    # ------------------------------------------------------------------ 采样判定

    def _classify(self, m: dict, now: float) -> tuple[str, str, bool, bool]:
        """返回 (state, detail, stall_active, black_active)"""
        if not m.get("found"):
            return "error", "页面里没有 video 元素，播放器可能没渲染出来", True, False

        err = m.get("error") or 0
        if err:
            code = int(err)
            # 报错时只报「无法播放」，不要再叠加一条卡顿
            return "error", "播放器报错：" + ERROR_TEXT.get(code, f"错误码 {code}"), False, False

        ct = m.get("currentTime") or 0.0
        ready = m.get("readyState") or 0
        advancing = self._last_ct is None or ct > self._last_ct + 0.01
        if advancing:
            self._last_ct = ct
            self._last_advance = now
        silent = now - self._last_advance if self._last_advance else 0.0

        # 元数据都没解析出来，说明播放器根本没开始播（格式不支持、混合内容被拦、脚本没跑起来）
        if ready < 2:
            if silent > self.cfg["stall_confirm"]:
                return (
                    "stall",
                    f"播放器 {_human(silent)} 没有开始播放"
                    f"（readyState={ready}，networkState={m.get('networkState')}）",
                    True,
                    False,
                )
            return "starting", "", False, False

        if silent > self.cfg["stall_confirm"]:
            return "stall", f"画面 {_human(silent)} 没有推进（停在 {ct:.0f}s）", True, False

        # 只有真的解出画面（readyState>=2 且有帧）才做黑屏判定，否则未起播会被误判成全黑
        yavg = m.get("yavg")
        var = m.get("variance")
        frames = m.get("totalFrames") or 0
        black = (
            yavg is not None
            and var is not None
            and frames > 0
            and yavg < self.cfg["black_yavg"]
            and var < self.cfg["black_variance"]
        )
        if black:
            return "black", f"画面全黑：亮度 {yavg:.0f}，方差 {var:.0f}", False, True

        return "ok", "", False, False

    # ---------------------------------------------------------------- 截图/快照

    def snapshot(self, max_age: float = 5.0):
        with self._shot_lock:
            if self._shot and time.time() - self._shot_at < max_age:
                return self._shot
        return None

    def _grab(self, page) -> None:
        """截播放器区域而不是整个网页：整页截图里播放器只占一小块"""
        try:
            box = page.evaluate(
                """() => {
                    const v = document.querySelector("video");
                    if (!v) return null;
                    const r = v.getBoundingClientRect();
                    if (r.width < 80 || r.height < 60) return null;
                    return { x: r.x, y: r.y, width: r.width, height: r.height };
                }"""
            )
            if box:
                png = page.screenshot(type="png", timeout=8000, clip=box)
            else:
                png = page.screenshot(type="png", timeout=8000)
            with self._shot_lock:
                self._shot = png
                self._shot_at = time.time()
        except Exception:
            pass

    # ------------------------------------------------------------------ 主循环

    def run(self) -> None:
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            self.state = "disabled"
            self.detail = "未安装 playwright（pip install playwright）"
            self.log(self.detail, "ERROR")
            return

        while not self._stopped.is_set():
            try:
                with sync_playwright() as pw:
                    browser = self._launch(pw)
                    try:
                        self._loop(browser)
                    finally:
                        try:
                            browser.close()
                        except Exception:
                            pass
                        if self._profile:
                            shutil.rmtree(self._profile, ignore_errors=True)
                            self._profile = None
            except Exception as exc:
                self.state = "error"
                self.detail = f"浏览器启动失败：{exc}"
                self.log(f"[{self.cfg['name']}] {self.detail}", "ERROR")
                if self._stopped.wait(10):
                    break

    def _loop(self, browser) -> None:
        name = self.cfg["name"]
        interval = float(self.cfg["check_interval"])
        ctx = page = None
        down_since = 0.0

        while not self._stopped.is_set():
            now = time.monotonic()
            if page is None:
                try:
                    ctx, page = self._open(browser)
                    down_since = 0.0
                    self._last_ct = None
                    self._last_advance = now
                    self.log(f"[{name}] 已打开页面 {self.cfg['url']}")
                except Exception as exc:
                    if not down_since:
                        down_since = now
                    self.state = "error"
                    self.detail = f"页面打不开：{str(exc)[:120]}"
                    self._tick_alarms(now, False, False, False, False)
                    self._stopped.wait(interval)
                    continue

            try:
                m = page.evaluate(PROBE_JS)
            except Exception as exc:
                # 页面崩溃或被导航走了，重建上下文
                self.log(f"[{name}] 采集失败，重新打开页面：{str(exc)[:100]}", "WARN")
                try:
                    page.close()
                except Exception:
                    pass
                if not self._persistent:
                    try:
                        ctx.close()
                    except Exception:
                        pass
                ctx = page = None
                continue

            self.metrics = m
            self.title = m.get("title") or self.title
            state, detail, stall, black = self._classify(m, now)
            broken = state == "error"
            self.state = state
            self.detail = detail
            if state == "ok":
                self.err_count = 0

            self._tick_alarms(now, stall, black, broken, True)
            # 每次采样都截一张：看板的「页面监控」要能看到当前画面，
            # 只在故障时截图会导致正常状态下取不到图（503）
            self._grab(page)

            self._stopped.wait(interval)

        for obj in ([page] if self._persistent else [page, ctx]):
            try:
                if obj:
                    obj.close()
            except Exception:
                pass

    def _tick_alarms(self, now: float, stall: bool, black: bool, broken: bool, loaded: bool) -> None:
        ev = self.load_alarm.update(not loaded, now)
        if ev:
            self._fire(ev[0], self.load_alarm, ev[1])
        if not loaded:
            return

        # 三种故障互斥：打不开 > 播放器报错 > 卡顿 / 黑屏
        ev = self.error_alarm.update(broken, now)
        if ev:
            self._fire(ev[0], self.error_alarm, ev[1])
        ev = self.stall_alarm.update(stall, now)
        if ev:
            self._fire(ev[0], self.stall_alarm, ev[1])
        ev = self.black_alarm.update(black, now)
        if ev:
            self._fire(ev[0], self.black_alarm, ev[1])

    # ------------------------------------------------------------------- 状态

    def status(self) -> dict:
        m = self.metrics or {}
        now = time.monotonic()
        return {
            "name": self.cfg["name"],
            "url": self.cfg["url"],
            "state": self.state,
            "detail": self.detail,
            "title": self.title,
            "device": self.cfg["device"],
            "width": m.get("width"),
            "height": m.get("height"),
            "current_time": round(m.get("currentTime") or 0, 1),
            "buffered": round(m.get("bufferedEnd") or 0, 1),
            "ready_state": m.get("readyState"),
            "error": m.get("error") or 0,
            "dropped": m.get("dropped") or 0,
            "total_frames": m.get("totalFrames") or 0,
            "pixel_ok": m.get("yavg") is not None,
            "yavg": round(m["yavg"], 1) if m.get("yavg") is not None else None,
            "variance": round(m["variance"], 1) if m.get("variance") is not None else None,
            "console_errors": self.err_count,
            "silent_sec": round(now - self._last_advance, 1) if self._last_advance else None,
            "stall_sec": round(now - self.stall_alarm.since, 1) if self.stall_alarm.active else 0,
            "black_sec": round(now - self.black_alarm.since, 1) if self.black_alarm.active else 0,
            "check_interval": self.cfg["check_interval"],
            "stall_confirm": self.cfg["stall_confirm"],
            "black_confirm": self.cfg["black_confirm"],
            "updated": datetime.now().strftime("%H:%M:%S"),
        }
