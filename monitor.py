#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""慢直播流监控：断流 / 黑屏检测与告警

只依赖 ffmpeg 和 Python 标准库，不需要安装任何 pip 包。

    python monitor.py -c config.json
    python monitor.py --url http://example.com/live.m3u8 --name 主路
"""

from __future__ import annotations

import argparse
import http.server
import json
import math
import os
import re
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request
from datetime import datetime, timedelta

IS_WIN = os.name == "nt"
NO_WINDOW = 0x08000000 if IS_WIN else 0
FFMPEG = os.environ.get("FFMPEG_BIN", "ffmpeg")
# React 构建产物目录（frontend/ 下 npm run build 输出到这里）
WEB_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "web", "dist")

# 供看板读取的进程内状态
WORKERS: list = []
EVENTS: list = []
MAX_STREAMS = 12

# 页面层探针（需要 playwright，缺失时页面监控不可用，不影响流监控）
PAGES: list = []
try:
    import pageprobe
except ImportError:  # pragma: no cover
    pageprobe = None

# 运行时上下文，供配置接口动态增删 worker
STATE = {
    "path": None,      # config.json 路径
    "raw": None,       # 原始配置（写回时保留其它字段）
    "defaults": {},
    "stop": None,
    "notifier": None,
    "log_file": "",
    "lock": threading.RLock(),
}

# 本次进程的启动时刻（字符串，与事件日志里的 ts 同格式）。
# 早于它的未闭合告警属于上一进程遗留，新进程补不了恢复事件，只能标「已中断」
SESSION_START = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

# 告警闸门，main() 里按配置初始化；None 表示不过滤
ALERT_GATE: "AlertGate | None" = None

# 事件日志滚动阈值，main() 里按配置覆盖；0 表示不滚动
LOG_MAX_BYTES = 20 * 1024 * 1024

DEFAULTS = {
    # 黑屏：连续黑场达到该秒数才告警
    "black_min_duration": 15.0,
    # blackdetect 的像素阈值，0.10 表示亮度低于 25/255 的像素算黑
    "black_pixel_threshold": 0.10,
    # 断流：ffmpeg 超过该秒数没有输出新画面
    "stall_timeout": 30.0,
    # 断流：条件持续该秒数后才告警（避免网络抖动误报）
    "down_confirm": 20.0,
    # 恢复正常多久才算真的恢复（防止闪断把计时反复清零）
    "down_recover_confirm": 20.0,
    "black_recover_confirm": 8.0,
    # HLS：额外轮询 m3u8，切片不推进超过该秒数视为断流
    "hls_probe": True,
    "hls_stall_timeout": 45.0,
    # 切片时间戳落后多少秒算源端停更（0 关闭）。慢直播正常会有几分钟延迟，别设太小
    "pdt_max_lag": 900.0,
    # 音频电平：高于该 dBFS 视为有声音（-45 约等于很轻的背景音）
    "audio_probe": True,
    "audio_min_db": -45.0,
    # 有声状态下画面没新帧不再判为断流：音乐还在播就认为播出正常
    "audio_keeps_alive": True,
    # 码率/下载速度探测：每次切片更新时按 Range 拉一小段，量出实际码率与下载速度
    "net_probe": True,
    "net_probe_bytes": 2048,
    "probe_interval": 5.0,
    # ffmpeg 退出/卡死后重启的等待时间
    "restart_backoff": 8.0,
    # 定期打印一行运行状态，0 表示不打印
    "status_interval": 300.0,
    # 告警聚合：短于该秒数的故障只记事件不推送（0 = 关闭）；同一路同类故障按窗口合并
    "alert_min_duration": 60.0,
    "alert_merge_window": 600.0,
    # 自监控：超过该秒数没有任何采样就推送「监控可能已卡死」（0 = 关闭）
    "watchdog_timeout": 300.0,
    # 断流重连的退避上限（指数增长：8 → 16 → 32 … 封顶）
    "restart_backoff_max": 120.0,
    # 事件日志超过该字节数就滚动成 .1（0 = 不滚动）
    "log_max_bytes": 20 * 1024 * 1024,
    # 快照保留天数，超期清理（0 = 不清理）
    "snapshot_keep_days": 30,
    # 定期清理截图的间隔秒数（默认 6 小时，0 = 只在启动时清一次）
    "snapshot_cleanup_interval": 6 * 3600,
    # 每秒抽几帧做检测
    "sample_fps": 1,
    # 本地文件测试时按实时速度播放
    "realtime": False,
}


def tail_lines(path: str, max_bytes: int = 512_000) -> list[str]:
    """只读文件尾部，避免历史日志变大后拖慢看板"""
    try:
        with open(path, "rb") as fh:
            fh.seek(0, os.SEEK_END)
            size = fh.tell()
            fh.seek(max(0, size - max_bytes))
            data = fh.read().decode("utf-8", "replace")
        lines = data.splitlines()
        return lines[1:] if size > max_bytes else lines
    except OSError:
        return []


def now_str() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _sanitize_json(obj):
    """把 NaN / Infinity 换成 null。

    JSON 规范里没有 Infinity，浏览器 JSON.parse 遇到它会直接抛错，
    整个接口的响应就废了（表现为页面一直「连接中断」）。这里统一兜底。
    """
    if isinstance(obj, float):
        return obj if math.isfinite(obj) else None
    if isinstance(obj, dict):
        return {k: _sanitize_json(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_sanitize_json(v) for v in obj]
    return obj


def log(msg: str, level: str = "INFO") -> None:
    print(f"{now_str()} [{level}] {msg}", flush=True)


# --------------------------------------------------------------------------- 告警


class Alarm:
    """一个故障类型的状态机：持续到确认时长才升级为告警，恢复时只报一次。"""

    def __init__(self, label: str, confirm: float, recover_confirm: float = 0.0):
        self.label = label
        self.confirm = confirm
        self.recover_confirm = max(0.0, recover_confirm)
        self.active = False
        self.since = 0.0
        self.alerted = False
        self.recover_since = None

    def update(self, active: bool, now: float):
        """返回 ("start"|"end", 持续秒数) 或 None"""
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

        # 恢复确认：只有连续正常够久才结束故障，避免闪断把计时清零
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


class AlertGate:
    """告警闸门：短故障只记录不推送，窗口内的重复故障合并成一条。

    慢直播源经常几十秒抖一下，每次都推 webhook 会让值班麻木；
    但完全不报又会漏掉真故障，所以按「时长 + 频次」两级过滤。
    """

    def __init__(self, min_duration: float = 60.0, window: float = 600.0):
        self.min_duration = max(0.0, float(min_duration or 0))
        self.window = max(60.0, float(window or 600))
        self.hits: dict[tuple[str, str], list[float]] = {}
        self.pushed: dict[tuple[str, str], bool] = {}

    def start(self, key: tuple[str, str], duration: float, now: float) -> tuple[bool, str]:
        """故障开始：返回 (是否推送, 附加说明)"""
        # 短故障直接放过，且不占用合并窗口 —— 否则连抖几次会把后面第一次真故障也吞掉
        if self.min_duration and duration < self.min_duration:
            self.pushed[key] = False
            return False, ""

        bucket = [t for t in self.hits.get(key, []) if now - t < self.window]
        bucket.append(now)
        self.hits[key] = bucket
        count = len(bucket)

        if count == 1:
            self.pushed[key] = True
            return True, ""
        # 第 3 次、以及之后每 5 次，各推一条汇总，既不刷屏也让人知道在反复
        if count == 3 or count % 5 == 0:
            self.pushed[key] = True
            return True, f"（{self.window / 60:.0f} 分钟内第 {count} 次）"
        self.pushed[key] = False
        return False, ""

    def end(self, key: tuple[str, str]) -> bool:
        """故障恢复：只有当初推过告警才推恢复，避免「没报过却报恢复」"""
        return self.pushed.pop(key, True)


class Watchdog(threading.Thread):
    """监控自己：进程假死、所有 worker 都停止采样时推一条。

    这套系统最大的盲区是「监控挂了没人知道」——它自己不报警，就永远静默。
    """

    def __init__(self, notifier: "Notifier", stop: threading.Event,
                 timeout: float = 300.0, interval: float = 30.0):
        super().__init__(daemon=True, name="watchdog")
        self.notifier = notifier
        self.stop = stop
        self.timeout = max(60.0, float(timeout))
        self.interval = max(10.0, min(float(interval), self.timeout / 3))
        self.alerted_at = 0.0

    def run(self) -> None:
        started = time.monotonic()
        if self.stop.wait(self.interval):
            return
        while not self.stop.is_set():
            now = time.monotonic()
            with STATE["lock"]:
                workers = list(WORKERS)
            ticks = [w.last_tick for w in workers if w.last_tick]
            latest = max(ticks) if ticks else started
            silent = now - latest

            if silent > self.timeout:
                if not self.alerted_at or now - self.alerted_at > 1800:
                    self.alerted_at = now
                    text = (
                        f"【监控告警】监控进程可能已卡死\n"
                        f"已 {silent / 60:.1f} 分钟没有采样（{len(workers)} 路）\n"
                        f"时间: {now_str()}"
                    )
                    log(text, "ALERT")
                    self.notifier.send(text)
            elif self.alerted_at:
                text = f"【监控恢复】采样已恢复，此前中断约 {(now - self.alerted_at) / 60:.0f} 分钟"
                log(text, "INFO")
                self.notifier.send(text)
                self.alerted_at = 0.0

            if self.stop.wait(self.interval):
                return


class Notifier:
    """企业微信 / 钉钉 / 飞书 / 通用 webhook"""

    # 重试 2 次（共 3 次尝试）：企业微信偶发 502、DNS 抖动时，告警不能就这么丢了
    RETRIES = 2
    TIMEOUT = 5

    def __init__(self, webhook: str = "", enabled: bool = True,
                 retries: int = RETRIES, timeout: float = TIMEOUT):
        self.webhook = webhook.strip()
        self.enabled = enabled and bool(self.webhook)
        self.retries = max(0, int(retries))
        self.timeout = max(1.0, float(timeout))
        self.last_error = ""

    def _build_payload(self, text: str) -> dict:
        url = self.webhook
        if "qyapi.weixin.qq.com" in url:
            return {"msgtype": "text", "text": {"content": text}}
        if "oapi.dingtalk.com" in url:
            return {"msgtype": "text", "text": {"content": text}}
        if "feishu" in url or "larksuite" in url:
            return {"msg_type": "text", "content": {"text": text}}
        return {"text": text}

    @staticmethod
    def _check_body(raw: bytes) -> tuple[bool, str]:
        """机器人哪怕 HTTP 200，也可能返回 errcode != 0（关键词、白名单不匹配）"""
        try:
            data = json.loads((raw or b"").decode("utf-8", "replace") or "{}")
        except ValueError:
            return True, ""
        if not isinstance(data, dict):
            return True, ""
        for key in ("errcode", "code"):
            if key in data:
                code = str(data.get(key))
                if code in ("0", "200"):
                    return True, ""
                msg = data.get("errmsg") or data.get("msg") or data.get("message") or ""
                return False, f"{key}={code} {msg}".strip()
        return True, ""

    def send(self, text: str) -> None:
        if not self.enabled:
            return
        body = json.dumps(self._build_payload(text), ensure_ascii=False).encode("utf-8")
        error = ""
        for attempt in range(self.retries + 1):
            req = urllib.request.Request(
                self.webhook, data=body,
                headers={"Content-Type": "application/json; charset=utf-8"},
            )
            try:
                with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                    raw = resp.read()
            except Exception as exc:
                error = f"{type(exc).__name__}: {exc}"
            else:
                ok, why = self._check_body(raw)
                if ok:
                    self.last_error = ""
                    return
                # 业务侧拒收（关键词/白名单/机器人被移除），重试没有意义
                self.last_error = why
                log(f"webhook 被拒收: {why}", "WARN")
                return
            if attempt < self.retries:
                time.sleep(1.0 * (attempt + 1))
        self.last_error = error
        log(f"webhook 推送失败（已尝试 {self.retries + 1} 次）: {error}", "WARN")


def rotate_log(path: str, max_bytes: int | None = None) -> bool:
    """事件日志超过阈值就滚动成 .1（只保留上一份，够排障用）"""
    limit = LOG_MAX_BYTES if max_bytes is None else max_bytes
    if not path or limit <= 0:
        return False
    try:
        size = os.path.getsize(path)
    except FileNotFoundError:
        return False        # 还没写过任何事件，无需滚动
    except OSError:
        return False
    if size <= limit:
        return False
    try:
        os.replace(path, path + ".1")
        human = f"{limit / 1024 / 1024:.0f}MB" if limit >= 1024 * 1024 else f"{limit / 1024:.0f}KB"
        log(f"事件日志超过 {human}，已滚动为 {path}.1", "INFO")
        return True
    except OSError as exc:
        log(f"事件日志滚动失败: {exc}", "WARN")
        return False


def cleanup_snapshots(folder: str, keep_days: int) -> int:
    """删除超过保留期的截图，避免 snapshots/ 无限增长"""
    if not folder or keep_days <= 0 or not os.path.isdir(folder):
        return 0
    cutoff = time.time() - keep_days * 86400
    removed = 0
    for entry in os.scandir(folder):
        try:
            if entry.is_file() and entry.stat().st_mtime < cutoff:
                os.remove(entry.path)
                removed += 1
        except OSError:
            continue
    if removed:
        log(f"已清理 {removed} 张超过 {keep_days} 天的截图")
    return removed


def snapshot_janitor(folder: str, keep_days: int, interval: float, stop: threading.Event) -> None:
    """定期清理过期截图。

    常驻的监控进程可能几个月不重启，只在启动时清一次等于不清。
    """
    if interval <= 0:
        return
    while not stop.wait(interval):
        cleanup_snapshots(folder, keep_days)


def event_log(path: str, record: dict) -> None:
    record = {"ts": now_str(), **record}
    EVENTS.append(record)
    del EVENTS[:-200]
    if not path:
        return
    rotate_log(path)
    try:
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(record, ensure_ascii=False) + "\n")
    except OSError as exc:
        log(f"写事件日志失败: {exc}", "WARN")


def build_history(records: list[dict], limit: int, active=None) -> list[dict]:
    """把开始/恢复事件配对成一条报警记录

    事件名约定：
        断流            故障开始
        断流恢复        故障恢复（配成一条「已恢复」）
        断流中断        进程重启/退出时补记，配成一条「已中断」
    """
    items: list[dict] = []
    # 同一路同一类型可能有多条未闭合记录（跨进程重启时旧记录没等到恢复），
    # 用栈保存：恢复事件配对最近的那条（LIFO），剩下没配上的才算「已中断」
    pending: dict[tuple[str, str], list[dict]] = {}
    for rec in records:
        stream = rec.get("stream", "")
        event = rec.get("event", "")
        if not event:
            continue
        if event.endswith("恢复") or event.endswith("中断"):
            kind = event[:-2]
            bucket = pending.get((stream, kind))
            item = bucket.pop() if bucket else None
            if item is None:
                # 只有恢复没有开始（例如此前清过历史），单独记一条
                items.append({
                    "ts": rec.get("ts", ""), "stream": stream, "type": kind,
                    "detail": "", "duration": rec.get("duration"),
                    "recovered": event.endswith("恢复"),
                    "interrupted": event.endswith("中断"),
                    "recover_ts": rec.get("ts", ""),
                })
            else:
                item["recovered"] = event.endswith("恢复")
                item["interrupted"] = event.endswith("中断")
                item["recover_ts"] = rec.get("ts", "")
                item["duration"] = rec.get("duration", item.get("duration"))
            continue
        detail = " ".join((rec.get("detail") or "").split())
        detail = detail.replace("原因:", "").strip().lstrip("- ").strip()
        item = {
            "ts": rec.get("ts", ""), "stream": stream, "type": event,
            "detail": detail, "duration": None, "recovered": False,
            "interrupted": False,
        }
        items.append(item)
        pending.setdefault((stream, event), []).append(item)

    # 同一路同一类型可能有多条未闭合记录（跨进程重启时旧记录没等到恢复）。
    # 「哪条才是当前故障」不能靠时间戳猜，要结合两件事：
    #   latest_start  该类型最后一次「开始」事件的序号 —— 不是它的，都是被顶替的旧记录
    #   active        告警状态机里现在还有没有这个类型 —— 没有就说明故障已过去，
    #                 只是没等到恢复事件，只能标「已中断」
    active = active or set()
    latest_start: dict[tuple[str, str], int] = {}
    for idx, item in enumerate(items):
        latest_start[(item["stream"], item["type"])] = idx
    for idx, item in enumerate(items):
        if item["recovered"]:
            item["superseded"] = False
            continue
        key = (item["stream"], item["type"])
        is_latest = latest_start.get(key) == idx
        item["interrupted"] = not (is_latest and key in active)
        item["superseded"] = item["interrupted"]

    # 未恢复且是当前这次故障的，持续时长按当前时间实时算，前端才会一直往上走
    now = datetime.now()
    active = active or set()
    for item in items:
        item.setdefault("recover_ts", "")
        item["live"] = False
        if (
            not item["recovered"]
            and not item["superseded"]
            and not item.get("interrupted")
            and (item["stream"], item["type"]) in active
        ):
            try:
                started = datetime.strptime(item["ts"], "%Y-%m-%d %H:%M:%S")
                item["duration"] = int((now - started).total_seconds())
                item["live"] = True
            except (ValueError, TypeError):
                pass
    return items[-limit:][::-1]


def clear_history(log_file: str) -> int:
    """清空报警历史。

    仍在故障中的流补一条"开始"记录写回去，否则清空后当前故障会从历史里消失，
    恢复时还会因为没有开始事件而配对失败。
    """
    now_wall = datetime.now()
    now_mono = time.monotonic()
    keep: list[dict] = []
    with STATE["lock"]:
        workers = list(WORKERS)
        pages = list(PAGES)
    for worker in workers:
        for alarm, label in ((worker.down_alarm, "断流"), (worker.black_alarm, "黑屏")):
            if not alarm.active:
                continue
            started = now_wall - timedelta(seconds=max(now_mono - alarm.since, 0))
            keep.append({
                "ts": started.strftime("%Y-%m-%d %H:%M:%S"),
                "stream": worker.cfg["name"],
                "event": label,
                "detail": "历史已清空，本次故障仍在持续",
            })
    for worker in pages:
        for alarm in (worker.error_alarm, worker.stall_alarm, worker.black_alarm, worker.load_alarm):
            if not alarm.active:
                continue
            started = now_wall - timedelta(seconds=max(now_mono - alarm.since, 0))
            keep.append({
                "ts": started.strftime("%Y-%m-%d %H:%M:%S"),
                "stream": worker.cfg["name"],
                "event": alarm.label,
                "detail": "历史已清空，本次故障仍在持续",
            })
    EVENTS.clear()
    EVENTS.extend(keep)
    if log_file:
        tmp = log_file + ".tmp"
        with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
            for rec in keep:
                fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
        os.replace(tmp, log_file)
    log(f"报警历史已清空（保留 {len(keep)} 条进行中的故障）")
    return len(keep)


def read_history(log_file: str, limit: int) -> list[dict]:
    records: list[dict] = []
    if log_file and os.path.isfile(log_file):
        for line in tail_lines(log_file, limit * 600):
            line = line.strip()
            if not line:
                continue
            try:
                records.append(json.loads(line))
            except ValueError:
                continue
    if not records:
        records = list(EVENTS)
    with STATE["lock"]:
        active = set()
        for worker in WORKERS:
            if worker.reasons:
                active.add((worker.cfg["name"], "断流"))
            if worker.in_black:
                active.add((worker.cfg["name"], "黑屏"))
        # 页面层探针的告警类型也要算进来，否则正在持续的页面告警
        # 不会显示「计时中」，持续时长也永远是空
        for worker in list(PAGES):
            for label in worker.active_alarms():
                active.add((worker.cfg["name"], label))
    return build_history(records, limit, active)


# ----------------------------------------------------------------------- HLS 探针


SEG_RE = re.compile(r"^(?!#)(\S+)")


def _human_lag(seconds: float) -> str:
    if seconds < 3600:
        return f"{seconds / 60:.0f} 分钟"
    if seconds < 86400:
        return f"{seconds / 3600:.1f} 小时"
    return f"{seconds / 86400:.1f} 天"


class HlsProbe(threading.Thread):
    """轮询 m3u8：切片序列号不推进 = 断流。比 ffmpeg 卡死更早发现。"""

    def __init__(self, worker: "StreamWorker", interval: float, stale_after: float):
        super().__init__(daemon=True, name=f"hls-{worker.cfg['name']}")
        self.worker = worker
        self.interval = interval
        self.stale_after = stale_after
        self.pdt_max_lag = worker.cfg.get("pdt_max_lag", 0) or 0
        self.net_probe = bool(worker.cfg.get("net_probe", True))
        self.net_bytes = int(worker.cfg.get("net_probe_bytes", 65536) or 65536)
        self._last_probed_seg = None
        self._key = None
        self._last_advance = time.monotonic()
        self._http_errors = 0
        self.media_url = None

    def _fetch(self, url: str) -> str:
        req = urllib.request.Request(
            url, headers={"User-Agent": "Mozilla/5.0 (slow-tv-monitor)"}
        )
        with urllib.request.urlopen(req, timeout=8) as resp:
            text = resp.read().decode("utf-8", "replace")
        if "#EXTM3U" not in text:
            raise ValueError("返回内容不是 m3u8")
        return text

    def _load_media_playlist(self) -> str:
        """master 列表（EXT-X-STREAM-INF）本身不刷新，必须跟到子列表"""
        url = self.media_url or self.worker.cfg["url"]
        text = self._fetch(url)
        for _ in range(3):
            if "#EXT-X-STREAM-INF" not in text:
                break
            variant = next(
                (ln.strip() for ln in text.splitlines() if SEG_RE.match(ln.strip())),
                None,
            )
            if not variant:
                break
            url = urllib.parse.urljoin(url, variant)
            text = self._fetch(url)
        self.media_url = url
        return text

    def _fetch_key(self):
        text = self._load_media_playlist()
        seq = None
        last_seg = None
        pdt = None
        extinf = None
        pending_extinf = None
        for line in text.splitlines():
            line = line.strip()
            if line.startswith("#EXT-X-MEDIA-SEQUENCE:"):
                seq = line.split(":", 1)[1].strip()
            elif line.startswith("#EXT-X-PROGRAM-DATE-TIME:"):
                pdt = line.split(":", 1)[1].strip()
            elif line.startswith("#EXTINF:"):
                try:
                    pending_extinf = float(line.split(":", 1)[1].split(",")[0])
                except ValueError:
                    pending_extinf = None
            elif SEG_RE.match(line):
                last_seg = line
                if pending_extinf:
                    extinf = pending_extinf
                pending_extinf = None

        lag = None
        if pdt:
            try:
                stamp = datetime.fromisoformat(pdt.replace("Z", "+00:00"))
                lag = time.time() - stamp.timestamp()
            except ValueError:
                lag = None
        return (seq, last_seg), lag, last_seg, extinf

    def _probe_net(self, seg: str, extinf: float) -> None:
        """量最新切片：总大小 / 时长 = 码率，读取耗时 = 下载速度"""
        if not self.net_probe or not seg or seg == self._last_probed_seg:
            return
        self._last_probed_seg = seg
        url = urllib.parse.urljoin(self.media_url or self.worker.cfg["url"], seg)
        headers = {
            "User-Agent": "Mozilla/5.0 (slow-tv-monitor)",
            "Range": "bytes=0-" + str(self.net_bytes - 1),
        }
        started = time.perf_counter()
        try:
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=6) as resp:
                resp.read(self.net_bytes)
                latency = (time.perf_counter() - started) * 1000  # 首包耗时 ms
                total = None
                content_range = resp.headers.get("Content-Range")
                if content_range and "/" in content_range:
                    try:
                        total = int(content_range.rsplit("/", 1)[1])
                    except ValueError:
                        total = None
                if total is None:
                    length = resp.headers.get("Content-Length")
                    if length:
                        try:
                            total = int(length)
                        except ValueError:
                            total = None
        except Exception:
            return
        bitrate = total * 8 / extinf / 1000 if (total and extinf) else None
        self.worker.record_net(bitrate, latency)

    def run(self) -> None:
        while self.worker.running():
            try:
                key, lag, seg, extinf = self._fetch_key()
                self._probe_net(seg, extinf)
                self._http_errors = 0
                if key != self._key:
                    self._key = key
                    self._last_advance = time.monotonic()
                stale = time.monotonic() - self._last_advance > self.stale_after
                self.worker.set_reason(
                    "hls", stale, f"m3u8 切片超过 {self.stale_after:.0f}s 未更新"
                )
                self.worker.set_reason(
                    "pdt",
                    bool(self.pdt_max_lag) and lag is not None and lag > self.pdt_max_lag,
                    "源端切片时间戳落后 "
                    + _human_lag(lag or 0)
                    + "，画面已经停止更新",
                )
            except Exception as exc:
                self.media_url = None  # 失效后重新解析 master 列表
                self._http_errors += 1
                self.worker.set_reason(
                    "hls",
                    self._http_errors >= 2,
                    f"m3u8 拉取失败 {self._http_errors} 次: {exc}",
                )
            self.worker.stop.wait(self.interval)


# -------------------------------------------------------------------------- 监控


FRAME_RE = re.compile(r"^frame=\s*(\d+)")
BLACK_START_RE = re.compile(r"black_start[:=]([\d.]+)")
BLACK_END_RE = re.compile(r"black_end[:=]([\d.]+)")
BLACK_DUR_RE = re.compile(r"black_duration[:=]([\d.]+)")
STATS_RE = re.compile(r"lavfi\.signalstats\.(YAVG|YMIN|YDIF)=([\d.]+)")
RMS_RE = re.compile(r"lavfi\.astats\.Overall\.RMS_level=(-?[\d.]+|inf|-inf)")

AUDIO_AF = (
    "asetnsamples=4410,"
    "astats=metadata=1:reset=1,"
    "ametadata=mode=print:key=lavfi.astats.Overall.RMS_level"
)


class StreamWorker(threading.Thread):
    def __init__(self, cfg: dict, notifier: Notifier, evlog: str, stop: threading.Event):
        super().__init__(daemon=True, name=f"mon-{cfg['name']}")
        self.cfg = cfg
        self.notifier = notifier
        self.evlog = evlog
        self.stop = stop

        self.proc: subprocess.Popen | None = None
        self._stopped = threading.Event()
        self.reasons: dict[str, tuple[float, str]] = {}
        self.last_frame_at = 0.0
        self.session_start = 0.0
        self.frames = -1
        self.yavg = None
        self.audio_db = None
        self.last_audio_at = 0.0
        self.audio_hist: list = []
        self.audio_only = False
        self.has_audio = True
        self._snap_busy = False
        self.yavg_hist: list = []
        self.bitrate = None
        self.latency = None
        self.bitrate_hist: list = []
        self.latency_hist: list = []
        self.fps = 0.0
        self._fps_at = 0.0
        self._fps_frames = 0
        self._hist_at = 0.0
        self._hist_frames = -1
        self.last_error = ""
        self.exit_info = ""
        self.restarts = 0
        self.in_black = False
        # 心跳：主循环每轮刷新，Watchdog 靠它判断进程是否还活着
        self.last_tick = 0.0
        # 重连退避：源站长时间宕机时逐步拉长间隔，避免每 8 秒猛连一次
        self.backoff_base = float(cfg["restart_backoff"])
        self.backoff_max = float(cfg.get("restart_backoff_max") or 120)
        self.backoff = self.backoff_base
        self._healthy_from = None
        self.black_alarm = Alarm(
            "黑屏", cfg["black_min_duration"], cfg.get("black_recover_confirm", 3.0)
        )
        self.down_alarm = Alarm(
            "断流", cfg["down_confirm"], cfg.get("down_recover_confirm", 10.0)
        )

    # ---------------------------------------------------------------- 状态收集

    def running(self) -> bool:
        return not (self.stop.is_set() or self._stopped.is_set())

    def stop_worker(self) -> None:
        """单独停掉这一路（配置里移除时用）"""
        self._stopped.set()

    def set_reason(self, key: str, active: bool, detail: str = "") -> None:
        if not active:
            self.reasons.pop(key, None)
        elif key not in self.reasons:  # 保留首次原因，便于定位
            self.reasons[key] = (time.monotonic(), detail or key)

    def record_net(self, bitrate, latency) -> None:
        """HLS 探针回填当前码率（kbps）与首包延迟（ms），曲线由 1 秒采样统一补齐"""
        if bitrate is not None:
            self.bitrate = round(bitrate, 1)
        if latency is not None:
            self.latency = round(latency, 1)

    def _read_stdout(self, proc: subprocess.Popen) -> None:
        for raw in proc.stdout:
            m = FRAME_RE.match(raw.strip())
            if not m:
                continue
            frame = int(m.group(1))
            if self.proc is not proc:
                return
            if frame != self.frames:
                self.frames = frame
                self.last_frame_at = time.monotonic()

    def _read_stderr(self, proc: subprocess.Popen) -> None:
        for raw in proc.stderr:
            if self.proc is not proc:
                return
            line = raw.strip()

            # 注意：黑场结束时 ffmpeg 会在一行里同时给出 black_start 和 black_end，
            # 必须先判断结束，否则状态会被错误地重置成"正在黑屏"
            m = BLACK_END_RE.search(line)
            if m:
                dur = BLACK_DUR_RE.search(line)
                if self.in_black:
                    log(
                        f"[{self.cfg['name']}] 黑场结束"
                        + (f"，持续 {dur.group(1)}s" if dur else "")
                    )
                self.in_black = False
                continue
            m = BLACK_START_RE.search(line)
            if m:
                if not self.in_black:
                    log(f"[{self.cfg['name']}] 检测到黑场，起点 {m.group(1)}s")
                self.in_black = True
                continue
            if "matches no streams" in line and "0:a:0" in line:
                if self.has_audio:
                    log(f"[{self.cfg['name']}] 该流没有音频轨，关闭音频电平采集", "WARN")
                self.has_audio = False
                continue

            m = RMS_RE.search(line)
            if m:
                raw = m.group(1)
                try:
                    db = float(raw)
                except ValueError:
                    db = None
                if db is not None and not math.isfinite(db):
                    # 静音时 astats 给 -inf，记成 -120 dB（等效于底噪）
                    db = -120.0 if db < 0 else None
                if db is not None:
                    self.audio_db = db
                    if db > self.cfg["audio_min_db"]:
                        self.last_audio_at = time.monotonic()
                continue

            m = STATS_RE.search(line)
            if m and m.group(1) == "YAVG":
                self.yavg = float(m.group(2))
                continue
            low = line.lower()
            if "error" in low or "failed" in low or "timed out" in low:
                self.last_error = line[:160]
                log(f"[{self.cfg['name']}] ffmpeg: {line}", "WARN")

    # ---------------------------------------------------------------- 进程管理

    def _start(self) -> bool:
        cfg = self.cfg
        url = cfg["url"]
        args = [FFMPEG, "-hide_banner", "-nostdin", "-loglevel", "info"]
        args += ["-progress", "pipe:1", "-stats_period", "1"]
        if cfg["realtime"]:
            args += ["-re"]
        if url.lower().startswith(("http://", "https://")):
            args += [
                "-reconnect", "1",
                "-reconnect_streamed", "1",
                "-reconnect_delay_max", "5",
            ]
        vf = (
            f"fps={cfg['sample_fps']},"
            f"blackdetect=d={cfg['black_min_duration']}:pix_th={cfg['black_pixel_threshold']},"
            "scale=160:-2,signalstats,metadata=mode=print"
        )
        # 视频和音频走同一个 filter_complex、同一路输出：
        # 多输出时 -progress 的 frame= 会串到音频轨上，导致「无新画面」判据失效
        chain = f"[0:v:0]{vf}[v]"
        maps = ["-map", "[v]"]
        if cfg["audio_probe"] and self.has_audio:
            chain += f";[0:a:0]{AUDIO_AF}[a]"
            maps += ["-map", "[a]"]
        args += ["-i", url, "-filter_complex", chain, *maps, "-f", "null", "-"]

        try:
            proc = subprocess.Popen(
                args,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                stdin=subprocess.DEVNULL,
                text=True,
                encoding="utf-8",
                errors="replace",
                bufsize=1,
                creationflags=NO_WINDOW,
            )
        except FileNotFoundError:
            log("找不到 ffmpeg，请确认已安装并在 PATH 中", "ERROR")
            self.stop.set()
            return False
        except Exception as exc:
            log(f"[{cfg['name']}] 启动 ffmpeg 失败: {exc}", "ERROR")
            return False

        self.proc = proc
        self.frames = -1
        self.last_error = ""
        self.exit_info = ""
        self.last_frame_at = time.monotonic()
        self.session_start = self.last_frame_at
        self.in_black = False
        log(f"[{cfg['name']}] 开始拉流 {url}")
        threading.Thread(
            target=self._read_stdout, args=(proc,), daemon=True
        ).start()
        threading.Thread(
            target=self._read_stderr, args=(proc,), daemon=True
        ).start()
        return True

    def _take_backoff(self) -> float:
        """取当前退避时长并把下一次翻倍，封顶 backoff_max"""
        delay = self.backoff
        self.backoff = min(self.backoff * 2, self.backoff_max)
        return delay

    def _stop_proc(self) -> None:
        proc, self.proc = self.proc, None
        if proc is None:
            return
        try:
            if proc.poll() is None:
                proc.terminate()
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
        except Exception:
            pass
        for stream in (proc.stdout, proc.stderr):
            try:
                stream.close()
            except Exception:
                pass

    # ---------------------------------------------------------------- 告警输出

    def _emit(self, kind: str, alarm: Alarm, duration: float) -> None:
        name = self.cfg["name"]
        key = (name, alarm.label)
        if kind == "start":
            detail = self._reason_text(alarm)
            title = f"【慢直播告警】{name} {alarm.label}"
            text = f"{title}\n持续: {duration:.0f}s\n{detail}\n地址: {self.cfg['url']}"
            log(text, "ALERT")
            event_log(self.evlog, {"stream": name, "event": alarm.label, "detail": detail})
            folder = self.cfg.get("snapshot_dir") or "."
            if alarm.label == "黑屏":
                threading.Thread(target=self._snapshot, args=(folder, name), daemon=True).start()
            elif alarm.label == "断流":
                # 断流抓图最容易砸锅（流已经死了），放后台线程且同一时刻只跑一个
                if not self._snap_busy:
                    self._snap_busy = True

                    def _grab():
                        try:
                            self._snapshot_down(folder, name)
                        finally:
                            self._snap_busy = False

                    threading.Thread(target=_grab, daemon=True).start()

            # 短故障只留痕，窗口内的重复故障合并推送，避免值班被刷屏
            if ALERT_GATE is None:
                self.notifier.send(text)
                return
            push, extra = ALERT_GATE.start(key, duration, time.monotonic())
            if push:
                self.notifier.send(text + (("\n" + extra) if extra else ""))
            else:
                reason = (
                    f"持续 {duration:.0f}s < {ALERT_GATE.min_duration:.0f}s"
                    if ALERT_GATE.min_duration and duration < ALERT_GATE.min_duration
                    else "同一窗口内重复故障已合并"
                )
                log(f"[{name}] {alarm.label}仅记录，未推送（{reason}）", "INFO")
        else:
            text = f"【慢直播恢复】{name} {alarm.label}已恢复，持续 {duration:.0f}s"
            log(text, "INFO")
            event_log(
                self.evlog,
                {"stream": name, "event": f"{alarm.label}恢复", "duration": round(duration)},
            )
            if ALERT_GATE is None or ALERT_GATE.end(key):
                self.notifier.send(text)

    def close_alarms(self) -> None:
        """进程退出时给还没恢复的告警补一条「中断」。

        不补的话，「开始」记录留在 events.jsonl 里，恢复事件却永远不会来，
        下次启动后那条记录会一直挂在「未恢复」。
        """
        now = time.monotonic()
        for alarm in (self.down_alarm, self.black_alarm):
            if not (alarm.active and alarm.alerted):
                continue
            duration = max(0.0, now - alarm.since)
            event_log(
                self.evlog,
                {
                    "stream": self.cfg["name"],
                    "event": f"{alarm.label}中断",
                    "duration": round(duration),
                },
            )
            log(f"[{self.cfg['name']}] 退出时补记 {alarm.label}中断，持续 {duration:.0f}s", "INFO")
            alarm.active = alarm.alerted = False
            alarm.since = 0.0

    def _reason_text(self, alarm: Alarm) -> str:
        if alarm is self.down_alarm and self.reasons:
            parts = [f"- {d}" for _, d in self.reasons.values()]
            return "原因:\n" + "\n".join(parts)
        if alarm is self.black_alarm:
            avg = f"{self.yavg:.1f}" if self.yavg is not None else "未知"
            return f"画面平均亮度 YAVG={avg}，低于黑场阈值"
        return ""

    def _save_frame(self, folder: str, name: str, tag: str, force: bool) -> str:
        """抓一帧存成 jpg，返回路径；force=True 走最新一帧，否则优先用缓存。

        断流时用缓存更合理：缓存里往往是「故障前最后一帧」，比拉一个已死的流更有诊断价值。
        """
        data = grab_snapshot(name, force=force)
        note = ""
        if not data:
            with SNAPSHOT_LOCK:
                cached = SNAPSHOT_CACHE.get(name)
            if cached:
                data = cached[1]
                note = "（实时取帧失败，使用最近一次缓存）"
        if not data:
            return ""
        try:
            os.makedirs(folder, exist_ok=True)
            path = os.path.join(folder, f"{name}_{datetime.now():%Y%m%d_%H%M%S}_{tag}.jpg")
            with open(path, "wb") as fh:
                fh.write(data)
            log(f"[{name}] 已保存{tag}截图 {path}{note}")
            return path
        except OSError as exc:
            log(f"[{name}] 截图保存失败: {exc}", "WARN")
            return ""

    def _snapshot(self, folder: str, name: str) -> None:
        path = self._save_frame(folder, name, "black", force=True)
        if not path:
            log(f"[{name}] 黑屏截图失败：取不到画面", "WARN")
            return
        self.notifier.send(f"黑屏截图: {path}")

    def _snapshot_down(self, folder: str, name: str) -> None:
        """断流时留一张图，用来区分「源端停更」还是「网络/编码挂了」"""
        self._save_frame(folder, name, "down", force=False)

    def audio_active(self, now: float) -> bool:
        """最近 3 秒内有超过阈值的音频电平，视为正在出声"""
        return bool(self.last_audio_at) and (now - self.last_audio_at) < 3.0

    def _check_down(self, now: float) -> tuple[str, str]:
        """返回状态 "ok" / "bad" / "starting" 及故障描述

        starting 表示刚启动还在等待首帧，此时不改变已有告警状态，
        这样重连过程不会把已经成立的断流告警"擦掉"。
        """
        if self.proc is None:
            tail = self.exit_info or self.last_error
            return "bad", "拉流进程未运行，正在重连" + (f"（{tail}）" if tail else "")
        if self.proc.poll() is not None:
            return "bad", f"ffmpeg 进程退出 (code={self.proc.returncode})"
        stall = self.cfg["stall_timeout"]
        if self.frames >= 0:
            silent = now - self.last_frame_at
            if silent > stall:
                return "bad", f"超过 {silent:.0f}s 没有新画面"
            return "ok", ""
        if now - self.session_start > stall:
            return "bad", f"{stall:.0f}s 内未收到任何画面"
        return "starting", ""

    def status(self) -> dict:
        """给看板用的快照"""
        now = time.monotonic()
        if self.down_alarm.active:
            state = "down"
        elif self.audio_only:
            state = "audio"
        elif self.proc is None or self.frames < 0:
            state = "starting"
        elif self.in_black or self.black_alarm.active:
            state = "black"
        else:
            state = "ok"
        return {
            "name": self.cfg["name"],
            "url": self.cfg["url"],
            "state": state,
            "frames": max(self.frames, 0),
            "fps": round(self.fps, 2),
            "yavg": round(self.yavg, 1) if self.yavg is not None else None,
            "yavg_history": self.yavg_hist[-60:],
            "bitrate": self.bitrate,
            "bitrate_history": self.bitrate_hist[-60:],
            "latency": self.latency,
            "latency_history": self.latency_hist[-60:],
            "silent_sec": (
                round(now - self.last_frame_at, 1) if self.frames >= 0 else None
            ),
            "audio_db": round(self.audio_db, 1) if self.audio_db is not None else None,
            "audio_history": self.audio_hist[-60:],
            "audio_alive": self.audio_active(now),
            "audio_only": self.audio_only,
            "restarts": self.restarts,
            "down_sec": round(now - self.down_alarm.since, 1) if self.down_alarm.active else 0,
            "black_sec": round(now - self.black_alarm.since, 1) if self.black_alarm.active else 0,
            "reasons": [d for _, d in self.reasons.values()],
        }

    # ------------------------------------------------------------------ 主循环

    def run(self) -> None:
        cfg = self.cfg
        next_start = 0.0
        interval = cfg.get("status_interval") or 0
        next_status = time.monotonic() + interval if interval else 0
        if cfg["hls_probe"] and ".m3u8" in cfg["url"].lower():
            HlsProbe(self, cfg["probe_interval"], cfg["hls_stall_timeout"]).start()

        while self.running():
            now = time.monotonic()
            self.last_tick = now

            if self.proc is None and now >= next_start:
                if not self._start():
                    next_start = time.monotonic() + self._take_backoff()

            if self.proc is not None and self.proc.poll() is not None:
                self.restarts += 1
                self.exit_info = (
                    f"ffmpeg 退出 code={self.proc.returncode}，已重启 {self.restarts} 次"
                )
                self._stop_proc()
                next_start = time.monotonic() + self._take_backoff()

            # 画面连续正常 30 秒才把退避重置回初始值，避免抖动源把退避一路打回 8 秒
            if self.frames > 0 and now - self.last_frame_at < 2.0:
                if self._healthy_from is None:
                    self._healthy_from = now
                elif now - self._healthy_from >= 30 and self.backoff != self.backoff_base:
                    self.backoff = self.backoff_base
                    log(f"[{cfg['name']}] 画面已稳定，重连退避重置为 {self.backoff_base:.0f}s")
            else:
                self._healthy_from = None

            state, why = self._check_down(now)
            audio_ok = cfg["audio_probe"] and self.audio_active(now)

            # 音乐还在播就不判断流：把状态降级为「仅音频」，不发告警
            if state == "bad" and audio_ok and cfg["audio_keeps_alive"]:
                if not self.audio_only:
                    log(f"[{cfg['name']}] 画面无新帧但音频仍在（{self.audio_db:.0f} dB），判定为仅音频播出")
                self.audio_only = True
                state, why = "ok", ""
            elif state != "bad":
                if self.audio_only:
                    log(f"[{cfg['name']}] 画面恢复推进，结束仅音频状态")
                self.audio_only = False

            if state == "bad":
                self.set_reason("down", True, why)
                if self.proc is not None:  # 进程还活着但没画面，主动重启
                    delay = self._take_backoff()
                    log(f"[{cfg['name']}] {why}，重启 ffmpeg（下次重连间隔 {delay:.0f}s）")
                    self._stop_proc()
                    next_start = time.monotonic() + delay

            # 除 "down" 之外的原因（HLS 探针）同样算故障
            probe_down = any(key != "down" for key in self.reasons)
            ev = self.down_alarm.update(state == "bad" or probe_down, now)
            if ev:
                self._emit(ev[0], self.down_alarm, ev[1])
            # 恢复确认通过后才清除原因，计时期间继续保持"断流"显示
            if not self.down_alarm.active:
                self.set_reason("down", False)

            ev = self.black_alarm.update(self.in_black, now)
            if ev:
                self._emit(ev[0], self.black_alarm, ev[1])

            # 看板采样：帧率每 5 秒算一次，亮度每秒记一点
            if now - self._fps_at >= 5:
                span = now - self._fps_at
                if self.frames >= 0 and self._fps_at:
                    self.fps = max(0.0, (self.frames - self._fps_frames) / span)
                else:
                    self.fps = 0.0
                self._fps_at, self._fps_frames = now, max(self.frames, 0)
            if now - self._hist_at >= 1 and self.frames != self._hist_frames and self.yavg is not None:
                # 三条曲线按同一时间轴采样，长度对齐，前端才能合成一张图
                self.yavg_hist.append(round(self.yavg, 1))
                self.bitrate_hist.append(self.bitrate)
                self.latency_hist.append(self.latency)
                self.audio_hist.append(self.audio_db)
                del self.yavg_hist[:-60]
                del self.bitrate_hist[:-60]
                del self.latency_hist[:-60]
                del self.audio_hist[:-60]
                self._hist_at, self._hist_frames = now, self.frames

            if next_status and now >= next_status:
                next_status = now + interval
                avg = f"{self.yavg:.0f}" if self.yavg is not None else "-"
                log(
                    f"[{cfg['name']}] 状态={'断流' if self.reasons else '正常'} "
                    f"累计帧数={max(self.frames, 0)} 当前亮度YAVG={avg}"
                )

            self.stop.wait(0.5)

        self._stop_proc()


# ------------------------------------------------------------------------ 看板


SNAPSHOT_CACHE: dict = {}
SNAPSHOT_TTL = 20.0
SNAPSHOT_LOCK = threading.Lock()


def _write_config() -> None:
    """把内存里的 stream 列表写回 config.json（调用方需持有 STATE 锁）"""
    path, raw = STATE["path"], STATE["raw"]
    if not path or raw is None:
        raise RuntimeError("监控进程不是用配置文件启动的，无法保存")
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(raw, fh, ensure_ascii=False, indent=2)
        fh.write("\n")
    os.replace(tmp, path)


def _probe_url(url: str):
    """加流前轻量探一下地址，失败不阻止添加，只回一条提醒"""
    if not url.lower().startswith(("http://", "https://")):
        return None
    try:
        req = urllib.request.Request(
            url, headers={"User-Agent": "Mozilla/5.0 (slow-tv-monitor)"}
        )
        with urllib.request.urlopen(req, timeout=5) as resp:
            head = resp.read(2048)
        return None if b"#EXTM3U" in head else "返回内容不是 m3u8，已按原样添加"
    except Exception as exc:
        return "地址暂时访问不通（" + str(exc) + "），已按原样添加，稍后看卡片状态"


def add_stream(name: str, url: str) -> None:
    with STATE["lock"]:
        if STATE["raw"] is None or not STATE["path"]:
            raise ValueError("监控进程不是用配置文件启动的，无法保存")
        if any(w.cfg["name"] == name for w in WORKERS):
            raise ValueError("已存在同名的流")
        if len(WORKERS) >= MAX_STREAMS:
            raise ValueError("最多只能配置 " + str(MAX_STREAMS) + " 路")
        cfg = {**STATE["defaults"], "name": name, "url": url}
        worker = StreamWorker(cfg, STATE["notifier"], STATE["log_file"], STATE["stop"])
        worker.start()
        WORKERS.append(worker)
        STATE["raw"].setdefault("streams", []).append({"name": name, "url": url})
        try:
            _write_config()
        except Exception:
            worker.stop_worker()
            WORKERS.remove(worker)
            STATE["raw"]["streams"].pop()
            raise
    log(f"已新增监控 {name} {url}")


def remove_stream(name: str) -> None:
    with STATE["lock"]:
        if STATE["raw"] is None or not STATE["path"]:
            raise ValueError("监控进程不是用配置文件启动的，无法保存")
        worker = next((w for w in WORKERS if w.cfg["name"] == name), None)
        if worker is None:
            raise ValueError("没有找到这一路")
        worker.stop_worker()
        WORKERS.remove(worker)
        streams = STATE["raw"].get("streams", []) if STATE["raw"] else []
        STATE["raw"]["streams"] = [s for s in streams if s.get("name") != name]
        _write_config()
    worker.join(timeout=8)
    log(f"已移除监控 {name}")


def _stream_by_name(name: str):
    for worker in WORKERS:
        if worker.cfg["name"] == name:
            return worker
    return None


def grab_snapshot(name: str, force: bool = False):
    """按需抓一帧画面，缓存 20 秒，避免看板反复点导致重复拉流

    force=True 时绕过缓存（黑屏要的是「当下这一帧」，缓存里可能是黑屏之前的正常画面）
    """
    worker = _stream_by_name(name)
    if worker is None:
        return None
    now = time.monotonic()
    if not force:
        with SNAPSHOT_LOCK:
            cached = SNAPSHOT_CACHE.get(name)
            if cached and now - cached[0] < SNAPSHOT_TTL:
                return cached[1]
    try:
        result = subprocess.run(
            [
                FFMPEG, "-hide_banner", "-loglevel", "error",
                "-i", worker.cfg["url"],
                "-frames:v", "1", "-vf", "scale=640:-2", "-q:v", "4",
                "-f", "mjpeg", "pipe:1",
            ],
            capture_output=True,
            timeout=20,
            creationflags=NO_WINDOW,
        )
        if result.returncode != 0 or not result.stdout:
            return None
        with SNAPSHOT_LOCK:
            SNAPSHOT_CACHE[name] = (now, result.stdout)
        return result.stdout
    except Exception as exc:
        log(f"截图失败: {exc}", "WARN")
        return None


def dashboard_payload(started_at: float, notifier_enabled: bool) -> dict:
    with STATE["lock"]:
        workers = list(WORKERS)
    streams = [worker.status() for worker in workers]
    pages = [worker.status() for worker in list(PAGES)]
    counts = {"ok": 0, "down": 0, "black": 0, "starting": 0}
    for item in streams:
        counts[item["state"]] = counts.get(item["state"], 0) + 1
    cfg = WORKERS[0].cfg if WORKERS else {}
    return {
        "now": now_str(),
        "uptime_sec": round(time.monotonic() - started_at),
        "webhook": notifier_enabled,
        "counts": counts,
        "streams": streams,
        "pages": pages,
        "page_probe": bool(pages),
        "config": {
            "sample_fps": cfg.get("sample_fps"),
            "stall_timeout": cfg.get("stall_timeout"),
            "black_min_duration": cfg.get("black_min_duration"),
            "hls_stall_timeout": cfg.get("hls_stall_timeout"),
        },
    }


class DashboardHandler(http.server.BaseHTTPRequestHandler):
    started_at = 0.0
    notifier_enabled = False
    log_file = ""

    def _send(self, code: int, body: bytes, ctype: str) -> None:
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def _file(self, rel: str) -> None:
        base = os.path.abspath(WEB_DIR)
        full = os.path.abspath(os.path.join(base, rel))
        if not full.startswith(base + os.sep) or not os.path.isfile(full):
            if rel in ("", "index.html"):
                self._json({"error": "前端未构建，请在 frontend/ 下执行 npm install && npm run build"}, 500)
            else:
                self._json({"error": "not found"}, 404)
            return
        mime = {
            ".html": "text/html; charset=utf-8",
            ".js": "text/javascript; charset=utf-8",
            ".css": "text/css; charset=utf-8",
            ".svg": "image/svg+xml",
            ".jpg": "image/jpeg",
            ".png": "image/png",
        }.get(os.path.splitext(full)[1].lower(), "application/octet-stream")
        with open(full, "rb") as fh:
            self._send(200, fh.read(), mime)

    def _json(self, obj, code: int = 200) -> None:
        self._send(
            code,
            json.dumps(_sanitize_json(obj), ensure_ascii=False, allow_nan=False).encode("utf-8"),
            "application/json; charset=utf-8",
        )

    def do_GET(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path

        if path == "/api/config":
            with STATE["lock"]:
                items = [{"name": w.cfg["name"], "url": w.cfg["url"]} for w in WORKERS]
            self._json({
                "path": STATE["path"] or "",
                "max": MAX_STREAMS,
                "saved": STATE["raw"] is not None,
                "streams": items,
            })
            return

        if path == "/api/status":
            self._json(dashboard_payload(self.started_at, self.notifier_enabled))
            return

        if path == "/api/history":
            query = urllib.parse.parse_qs(parsed.query)
            try:
                limit = int((query.get("limit") or ["100"])[0])
            except ValueError:
                limit = 100
            limit = max(1, min(limit, 500))
            self._json({"items": read_history(self.log_file, limit)})
            return

        if path == "/api/page_shot":
            name = (urllib.parse.parse_qs(parsed.query).get("name") or [""])[0]
            worker = next((w for w in list(PAGES) if w.cfg["name"] == name), None)
            if worker is None:
                self._json({"error": "没有这一路页面监控"}, 404)
                return
            # 截图有效期为两个采样周期，采样间隔调大后仍能取到图
            ttl = float(worker.cfg.get("check_interval", 5) or 5) * 2 + 10
            data = worker.snapshot(ttl)
            if not data:
                self._json({"error": "截图不可用，页面可能已崩溃"}, 503)
                return
            self._send(200, data, "image/png")
            return

        if path == "/api/snapshot":
            name = (urllib.parse.parse_qs(parsed.query).get("name") or [""])[0]
            data = grab_snapshot(name)
            if not data:
                self._json({"error": "取帧失败，流可能已断"}, 503)
                return
            self._send(200, data, "image/jpeg")
            return

        if path.startswith("/api/"):
            self._json({"error": "not found"}, 404)
            return

        self._file(path.lstrip("/") or "index.html")
        return

        self._json({"error": "not found"}, 404)

    def _body(self) -> dict:
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            return {}
        if length <= 0 or length > 8192:
            return {}
        try:
            return json.loads(self.rfile.read(length).decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            return {}

    def _same_origin(self) -> bool:
        """挡掉跨站提交；不带 Origin 的本地脚本/curl 仍然可用"""
        origin = self.headers.get("Origin")
        if not origin:
            return True
        try:
            return urllib.parse.urlparse(origin).netloc == self.headers.get("Host")
        except ValueError:
            return False

    def do_POST(self) -> None:
        if not self._same_origin():
            self._json({"error": "跨站请求被拒绝"}, 403)
            return
        if urllib.parse.urlparse(self.path).path != "/api/streams":
            self._json({"error": "not found"}, 404)
            return
        data = self._body()
        name = str(data.get("name") or "").strip()
        url = str(data.get("url") or "").strip()
        if not name or len(name) > 24:
            self._json({"error": "名称不能为空，且不超过 24 个字"}, 400)
            return
        if not url.lower().startswith(("http://", "https://", "rtmp://", "rtsp://")):
            self._json({"error": "地址需以 http:// 或 https:// 开头"}, 400)
            return
        warning = _probe_url(url)
        try:
            add_stream(name, url)
        except ValueError as exc:
            self._json({"error": str(exc)}, 409)
            return
        except Exception as exc:
            self._json({"error": "保存失败：" + str(exc)}, 500)
            return
        self._json({"ok": True, "warning": warning})

    def do_DELETE(self) -> None:
        if not self._same_origin():
            self._json({"error": "跨站请求被拒绝"}, 403)
            return
        parsed = urllib.parse.urlparse(self.path)
        if parsed.path == "/api/history":
            try:
                kept = clear_history(self.log_file)
            except OSError as exc:
                self._json({"error": "清除失败：" + str(exc)}, 500)
                return
            self._json({"ok": True, "kept": kept})
            return
        if parsed.path != "/api/streams":
            self._json({"error": "not found"}, 404)
            return
        name = (urllib.parse.parse_qs(parsed.query).get("name") or [""])[0]
        try:
            remove_stream(name)
        except ValueError as exc:
            self._json({"error": str(exc)}, 404)
            return
        except Exception as exc:
            self._json({"error": "保存失败：" + str(exc)}, 500)
            return
        self._json({"ok": True})

    def log_message(self, fmt, *args) -> None:  # 不污染监控日志
        pass


def start_dashboard(port: int, host: str, started_at: float, notifier_enabled: bool,
                    log_file: str = ""):
    DashboardHandler.started_at = started_at
    DashboardHandler.notifier_enabled = notifier_enabled
    DashboardHandler.log_file = log_file
    httpd = http.server.ThreadingHTTPServer((host, port), DashboardHandler)
    httpd.daemon_threads = True
    threading.Thread(target=httpd.serve_forever, daemon=True, name="dashboard").start()
    return httpd


# -------------------------------------------------------------------------- 入口


class ConfigError(Exception):
    """配置文件不合法：信息要能直接告诉用户哪一行/哪一路有问题"""


URL_SCHEMES = ("http://", "https://", "rtmp://", "rtsp://")


def _validate_streams(streams: list) -> None:
    """校验监控源：重名会让历史串台、删除接口误删，空地址会让进程空转"""
    if not isinstance(streams, list):
        raise ConfigError("streams 必须是数组")
    seen: dict[str, int] = {}
    for idx, item in enumerate(streams):
        where = f"第 {idx + 1} 路"
        if not isinstance(item, dict):
            raise ConfigError(f"{where} 必须是对象，且包含 name 与 url 两个字段")
        name = str(item.get("name") or "").strip()
        url = str(item.get("url") or "").strip()
        if not name:
            raise ConfigError(f"{where} 缺少 name")
        if not url:
            raise ConfigError(f"{where}（{name}）缺少 url")
        if not url.lower().startswith(URL_SCHEMES):
            raise ConfigError(
                f"{where}（{name}）的地址协议不支持：{url[:60]}（只支持 http/https/rtmp/rtsp）"
            )
        if name in seen:
            raise ConfigError(
                f"流名称重复：「{name}」出现在第 {seen[name] + 1} 路和第 {idx + 1} 路"
                "（同名会导致报警历史混在一起、删除时误删两路）"
            )
        seen[name] = idx


def load_config(path: str | None, args) -> dict:
    cfg = {"webhook": "", "log_file": "events.jsonl", "snapshot_dir": "snapshots",
           "web_port": 0, "defaults": {}, "streams": [], "pages": [],
           "page_probe": True}
    user = None
    if path:
        try:
            with open(path, "r", encoding="utf-8") as fh:
                user = json.load(fh)
        except FileNotFoundError:
            raise ConfigError(f"找不到配置文件：{path}")
        except json.JSONDecodeError as exc:
            raise ConfigError(
                f"{path} 不是合法 JSON：第 {exc.lineno} 行第 {exc.colno} 列 —— {exc.msg}"
                "（常见原因是少了逗号、多了尾逗号、引号没闭合）"
            )
        if not isinstance(user, dict):
            raise ConfigError(f"{path} 的最外层必须是对象 {{ ... }}")

        for key in ("webhook", "log_file", "snapshot_dir", "web_port", "page_probe"):
            if key in user:
                cfg[key] = user[key]
        cfg["defaults"] = user.get("defaults", {})
        cfg["streams"] = user.get("streams", [])
        cfg["pages"] = user.get("pages", [])

        if not isinstance(cfg["defaults"], dict):
            raise ConfigError("defaults 必须是对象")
        port = cfg["web_port"]
        if not isinstance(port, int) or not (0 <= port <= 65535):
            raise ConfigError(f"web_port 必须是 0~65535 的整数，当前是 {port!r}")
        _validate_streams(cfg["streams"])

    defaults = {**DEFAULTS, **cfg["defaults"]}
    overrides = {}
    for key in ("stall_timeout", "down_confirm", "black_min_duration",
                "hls_stall_timeout", "restart_backoff"):
        value = getattr(args, key, None)
        if value is not None:
            overrides[key] = value
    if getattr(args, "no_hls_probe", False):
        overrides["hls_probe"] = False
    if getattr(args, "no_page_probe", False):
        cfg["page_probe"] = False

    streams = []
    for item in cfg["streams"]:
        stream = {**defaults, **overrides, **item}
        stream.setdefault("snapshot_dir", cfg["snapshot_dir"])
        streams.append(stream)
    if args.url:
        streams.append({
            **defaults, **overrides,
            "name": args.name or "stream",
            "url": args.url,
            "snapshot_dir": cfg["snapshot_dir"],
            "realtime": bool(getattr(args, "realtime", False)),
        })
    if not streams:
        sys.exit("没有要监控的流，请用 -c config.json 或 --url 指定")

    # 配置接口要用的上下文
    STATE["path"] = path
    STATE["raw"] = user
    STATE["defaults"] = defaults
    return {**cfg, "streams": streams}


def main() -> None:
    ap = argparse.ArgumentParser(description="慢直播流监控：断流 / 黑屏")
    ap.add_argument("-c", "--config", help="配置文件路径")
    ap.add_argument("--url", help="直接指定流地址")
    ap.add_argument("--name", help="流名称")
    ap.add_argument("--webhook", default="", help="告警 webhook 地址")
    ap.add_argument("--web-port", type=int, help="看板端口，0 关闭")
    ap.add_argument("--web-host", default="127.0.0.1", help="看板监听地址，局域网访问用 0.0.0.0")
    ap.add_argument("--duration", type=float, help="运行指定秒数后退出（测试用）")
    ap.add_argument("--stall-timeout", type=float)
    ap.add_argument("--down-confirm", type=float)
    ap.add_argument("--black-min-duration", type=float)
    ap.add_argument("--hls-stall-timeout", type=float)
    ap.add_argument("--restart-backoff", type=float)
    ap.add_argument("--no-hls-probe", action="store_true")
    ap.add_argument("--no-page-probe", action="store_true", help="关闭页面层探针（不启动浏览器）")
    ap.add_argument("--realtime", action="store_true", help="按实时速度读取（本地文件测试用）")
    args = ap.parse_args()

    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    started_at = time.monotonic()
    try:
        cfg = load_config(args.config, args)
    except ConfigError as exc:
        sys.exit(f"配置错误：{exc}")
    webhook = args.webhook or cfg.get("webhook", "")
    notifier = Notifier(webhook)
    stop = threading.Event()
    STATE["stop"] = stop
    STATE["notifier"] = notifier
    STATE["log_file"] = cfg.get("log_file", "")

    workers = []
    for stream in cfg["streams"]:
        worker = StreamWorker(stream, notifier, cfg.get("log_file", ""), stop)
        workers.append(worker)
        WORKERS.append(worker)
        worker.start()

    log(f"已启动 {len(workers)} 路监控" + ("，webhook 已启用" if notifier.enabled else "，未配置 webhook"))

    _defaults = cfg.get("defaults") or {}

    # 日志滚动与截图清理：长期运行的机器没人会手工清，启动时先做一遍
    global LOG_MAX_BYTES
    LOG_MAX_BYTES = int(_defaults.get("log_max_bytes") or 0)
    rotate_log(cfg.get("log_file", ""), LOG_MAX_BYTES)

    snap_dir = cfg.get("snapshot_dir", "")
    snap_days = int(_defaults.get("snapshot_keep_days") or 0)
    cleanup_snapshots(snap_dir, snap_days)
    snap_interval = float(_defaults.get("snapshot_cleanup_interval") or 0)
    if snap_interval > 0:
        snap_interval = max(60.0, snap_interval)   # 防止配成 1 秒把磁盘扫出火星
    if snap_days > 0 and snap_interval > 0:
        threading.Thread(
            target=snapshot_janitor,
            args=(snap_dir, snap_days, snap_interval, stop),
            daemon=True,
            name="snapshot-janitor",
        ).start()
        log(f"截图定期清理已启用：每 {snap_interval / 3600:.1f} 小时清理超过 {snap_days} 天的文件")

    # 告警闸门：短故障只记录、窗口内重复故障合并（阈值在 defaults 里）
    global ALERT_GATE
    gate_min = float(_defaults.get("alert_min_duration") or 0)
    gate_window = float(_defaults.get("alert_merge_window") or 600)
    ALERT_GATE = AlertGate(gate_min, gate_window)
    if gate_min > 0:
        log(f"告警聚合已启用：短于 {gate_min:.0f}s 的故障不推送，同一路故障 {gate_window / 60:.0f} 分钟内合并")
    else:
        log(f"告警聚合已启用：同一路故障 {gate_window / 60:.0f} 分钟内合并（短故障过滤关闭）")

    # 自监控：进程假死时没人知道，所以让它自己报
    wd_timeout = float(_defaults.get("watchdog_timeout") or 0)
    if wd_timeout > 0:
        Watchdog(notifier, stop, wd_timeout).start()
        log(f"心跳监控已启用：超过 {wd_timeout:.0f}s 没有采样会推送告警")

    page_cfg = [item for item in (cfg.get("pages") or []) if item.get("enabled", True)]
    if not cfg.get("page_probe", True):
        if cfg.get("pages"):
            log("页面监控已在配置中关闭（page_probe = false），跳过页面探针")
        page_cfg = []
    elif not page_cfg and cfg.get("pages"):
        log("页面监控配置里的条目都被 enabled=false 关闭了，跳过页面探针")
    if page_cfg:
        if pageprobe is None:
            log("配置了页面监控，但 pageprobe 模块不可用，已跳过", "ERROR")
        else:
            hooks = {
                "log": log,
                "notify": notifier.send,
                "event": lambda rec, lf=cfg.get("log_file", ""): event_log(lf, rec),
            }
            for item in page_cfg:
                worker = pageprobe.PageWorker(item, hooks)
                worker.start()
                PAGES.append(worker)
            log(f"已启动 {len(PAGES)} 个页面探针（需要本机 Chrome，首次打开约 10 秒）")
    if len(workers) > 12:
        log(
            f"配置了 {len(workers)} 路，超过看板上限 12 路；看板会显示配置错误提示（监控本身仍在运行）",
            "ERROR",
        )

    port = args.web_port if args.web_port is not None else cfg.get("web_port", 0)
    httpd = None
    if port:
        try:
            httpd = start_dashboard(
                int(port), args.web_host, started_at, notifier.enabled,
                cfg.get("log_file", ""),
            )
            log(f"看板已启动 http://{args.web_host}:{port}/")
        except OSError as exc:
            log(f"看板启动失败（端口被占用？）: {exc}", "ERROR")

    try:
        if args.duration:
            stop.wait(args.duration)
        else:
            while True:
                time.sleep(1)
    except KeyboardInterrupt:
        log("收到退出信号")
    finally:
        stop.set()
        # 退出前给还在进行的告警补一条「中断」，否则它们的「开始」记录
        # 会留在日志里等一个永远不会来的「恢复」
        for worker in list(PAGES):
            worker.close_alarms()
            worker.stop_worker()
        for worker in workers:
            worker.close_alarms()
        for worker in workers:
            worker.join(timeout=8)
        if httpd is not None:
            httpd.shutdown()
        log("已停止")


if __name__ == "__main__":
    main()
