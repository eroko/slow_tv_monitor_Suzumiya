"""告警聚合 / 退避 / 心跳 的单元测试"""
from pathlib import Path
import sys, time, threading
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import monitor

print("=== 1. AlertGate 告警聚合 ===")
g = monitor.AlertGate(min_duration=60, window=600)
t = 1000.0

# 短故障：不推送
ok, extra = g.start(("A", "断流"), 30, t)
print("  30s 故障 -> push =", ok, "|", extra)
assert not ok
end_ok = g.end(("A", "断流"))
print("  对应恢复是否推送:", end_ok)
assert end_ok is False

# 第一次长故障：推送
ok, extra = g.start(("A", "断流"), 90, t + 10)
print("  90s 故障（窗口内第 1 次）-> push =", ok)
assert ok
assert g.end(("A", "断流")) is True

# 第 2 次：静默
ok, _ = g.start(("A", "断流"), 90, t + 20)
print("  第 2 次 -> push =", ok)
assert not ok
assert g.end(("A", "断流")) is False

# 第 3 次：汇总推送
ok, extra = g.start(("A", "断流"), 90, t + 30)
print("  第 3 次 -> push =", ok, "|", extra)
assert ok and "第 3 次" in extra

# 不同流互不影响
ok, _ = g.start(("B", "断流"), 90, t + 40)
print("  另一路首次 -> push =", ok)
assert ok

# 窗口过期后重新计数
g2 = monitor.AlertGate(min_duration=60, window=600)
g2.start(("A", "断流"), 90, 0)
ok, extra = g2.start(("A", "断流"), 90, 700)
print("  跨窗口 -> push =", ok, "|", extra)
assert ok and not extra

print()
print("=== 2. 指数退避 ===")
class FakeWorker:
    def __init__(self):
        self.backoff_base = 8.0
        self.backoff_max = 120.0
        self.backoff = 8.0
        self._take_backoff = monitor.StreamWorker._take_backoff.__get__(self)
w = FakeWorker()
seq = [w._take_backoff() for _ in range(8)]
print("  退避序列:", [int(x) for x in seq])
assert seq == [8, 16, 32, 64, 120, 120, 120, 120]

print()
print("=== 3. Watchdog 心跳 ===")
sent = []
class FakeNotifier:
    enabled = True
    def send(self, text):
        sent.append(text.splitlines()[0])

stop = threading.Event()
monitor.WORKERS.clear()
class Dead:
    last_tick = time.monotonic() - 1000   # 很久没心跳
monitor.WORKERS.append(Dead())
wd = monitor.Watchdog(FakeNotifier(), stop, timeout=60, interval=10)
wd.start()
time.sleep(11)
stop.set()
print("  推送条数:", len(sent), "| 内容:", sent[:1])
assert sent and "监控进程" in sent[0]

print()
print("全部通过")
