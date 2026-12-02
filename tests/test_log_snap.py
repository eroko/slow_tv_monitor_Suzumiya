"""日志滚动 / 断流抓图 / 截图清理 的测试"""
from pathlib import Path
import os, sys, tempfile, time
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import monitor

tmp = tempfile.mkdtemp(prefix="logtest-")
log_path = os.path.join(tmp, "events.jsonl")

print("=== 1. 事件日志滚动 ===")
monitor.LOG_MAX_BYTES = 400          # 故意设小，几条就满
for i in range(6):
    monitor.event_log(log_path, {"stream": "A", "event": "断流", "detail": "x" * 40})
rotated = os.path.exists(log_path + ".1")
size = os.path.getsize(log_path)
print(f"  6 条后：当前 {size}B，存在 .1 = {rotated}")
assert rotated, "超过阈值没有滚动"
assert size < 400, "滚动后当前文件应该很小"

# 滚动后还能继续写
monitor.event_log(log_path, {"stream": "B", "event": "断流", "detail": "after"})
print("  滚动后继续写：", os.path.getsize(log_path), "B")
assert os.path.getsize(log_path) > size

# 关闭滚动
monitor.LOG_MAX_BYTES = 0
big = os.path.join(tmp, "big.jsonl")
with open(big, "w", encoding="utf-8") as fh:
    fh.write("x" * 1000)
assert monitor.rotate_log(big, 0) is False
print("  LOG_MAX_BYTES=0 时不滚动: ok")

print()
print("=== 2. 断流抓图（用缓存兜底） ===")
monitor.LOG_MAX_BYTES = 20 * 1024 * 1024
import monitor as m
fake = b"\xff\xd8\xff\xe0fakejpeg"
m.grab_snapshot = lambda name, force=False: None      # 模拟「流已死，实时取帧失败」
with m.SNAPSHOT_LOCK:
    m.SNAPSHOT_CACHE["会断的流"] = (time.monotonic(), fake)

class Dummy:
    pass
path = m.StreamWorker._save_frame(Dummy(), tmp, "会断的流", "down", False)
print("  返回路径:", os.path.basename(path))
assert path.endswith("_down.jpg"), "文件名应带 down 标记"
assert open(path, "rb").read() == fake
print("  落盘内容一致:", os.path.getsize(path), "B")

# 实时能取到帧时优先进程缓存
m.grab_snapshot = lambda name, force=False: b"fresh"
with m.SNAPSHOT_LOCK:
    m.SNAPSHOT_CACHE["会断的流"] = (time.monotonic(), b"stale")
path2 = m.StreamWorker._save_frame(Dummy(), tmp, "会断的流", "down", False)
print("  优先实时帧:", open(path2, "rb").read())
assert open(path2, "rb").read() == b"fresh"

# 两者都拿不到
m.grab_snapshot = lambda name, force=False: None
with m.SNAPSHOT_LOCK:
    m.SNAPSHOT_CACHE.pop("会断的流", None)
path3 = m.StreamWorker._save_frame(Dummy(), tmp, "会断的流", "down", False)
print("  无画面时:", repr(path3), "(应返回空串)")
assert path3 == ""

print()
print("=== 3. 截图过期清理 ===")
old = os.path.join(tmp, "old.jpg")
new = os.path.join(tmp, "new.jpg")
open(old, "wb").write(b"x")
open(new, "wb").write(b"x")
past = time.time() - 40 * 86400
os.utime(old, (past, past))
removed = monitor.cleanup_snapshots(tmp, 30)
print(f"  删除 {removed} 张，old 存在={os.path.exists(old)}，new 存在={os.path.exists(new)}")
assert removed == 1 and not os.path.exists(old) and os.path.exists(new)

print()
print("=== 4. 定期清理线程 ===")
import threading

janitor_old = os.path.join(tmp, "janitor_old.jpg")
open(janitor_old, "wb").write(b"x")
os.utime(janitor_old, (past, past))

stop = threading.Event()
thread = threading.Thread(
    target=monitor.snapshot_janitor,
    args=(tmp, 30, 0.2, stop),
    daemon=True,
)
thread.start()

deadline = time.time() + 5
while time.time() < deadline and os.path.exists(janitor_old):
    time.sleep(0.05)
removed_by_thread = not os.path.exists(janitor_old)
stop.set()
thread.join(timeout=2)
print(f"  过期文件被周期清理={removed_by_thread}，线程已退出={not thread.is_alive()}")
assert removed_by_thread, "定期清理线程没有删掉过期文件"
assert not thread.is_alive(), "stop 后线程没有退出"

# interval <= 0 直接返回，不起循环
monitor.snapshot_janitor(tmp, 30, 0, stop)   # 不应阻塞
print("  interval=0 时直接返回: ok")

print()
print("全部通过")
