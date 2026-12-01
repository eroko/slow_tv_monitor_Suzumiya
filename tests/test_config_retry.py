"""配置校验 / 删除保护 / webhook 重试  的回归测试"""
from pathlib import Path
import json, os, sys, tempfile, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import monitor


def fake_args(**kw):
    base = dict(url=None, name=None, stall_timeout=None, down_confirm=None,
                black_min_duration=None, hls_stall_timeout=None, restart_backoff=None,
                no_hls_probe=False, no_page_probe=False, realtime=False)
    base.update(kw)
    return SimpleNamespace(**base)


def write_cfg(obj):
    fd, path = tempfile.mkstemp(suffix=".json", text=True)
    os.close(fd)
    with open(path, "w", encoding="utf-8") as fh:
        if isinstance(obj, str):
            fh.write(obj)
        else:
            json.dump(obj, fh, ensure_ascii=False)
    return path


print("=== 1. 配置校验 ===")
ok_cfg = {"streams": [
    {"name": "A", "url": "http://example.com/a.m3u8"},
    {"name": "B", "url": "https://example.com/b.m3u8"},
]}
path = write_cfg(ok_cfg)
cfg = monitor.load_config(path, fake_args())
print("  正常配置 -> 流数", len(cfg["streams"]))
assert len(cfg["streams"]) == 2
os.unlink(path)

cases = [
    ("重名", {"streams": [{"name": "A", "url": "http://x/a.m3u8"},
                          {"name": "A", "url": "http://x/b.m3u8"}]}, "重复"),
    ("缺 url", {"streams": [{"name": "A"}]}, "缺少 url"),
    ("空 name", {"streams": [{"name": " ", "url": "http://x/a.m3u8"}]}, "缺少 name"),
    ("协议不对", {"streams": [{"name": "A", "url": "ftp://x/a.m3u8"}]}, "协议"),
    ("端口越界", {"web_port": 99999, "streams": []}, "web_port"),
    ("defaults 不是对象", {"defaults": [], "streams": []}, "defaults"),
]
for label, obj, expect in cases:
    p = write_cfg(obj)
    try:
        monitor.load_config(p, fake_args())
    except monitor.ConfigError as exc:
        hit = expect in str(exc)
        print(f"  {label:<8} -> 拦截: {str(exc)[:52]}")
        assert hit, f"{label} 的报错里没有「{expect}」"
    else:
        raise AssertionError(f"{label} 没被拦截")
    finally:
        os.unlink(p)

p = write_cfg('{"streams": [ {"name": "A", "url": "http://x/a.m3u8"} ]  ')  # 少右括号
try:
    monitor.load_config(p, fake_args())
except monitor.ConfigError as exc:
    print("  JSON 语法 -> " + str(exc)[:70])
else:
    raise AssertionError("坏 JSON 没被拦截")
finally:
    os.unlink(p)

print()
print("=== 2. --url 模式下删除应被拒绝 ===")
monitor.STATE["raw"] = None
monitor.STATE["path"] = None
try:
    monitor.remove_stream("任意")
except ValueError as exc:
    print("  拦截:", exc)
else:
    raise AssertionError("没拦住")

print()
print("=== 3. webhook 重试 ===")


class Handler(BaseHTTPRequestHandler):
    plan = []          # 每次请求返回 (status, body)
    hits = 0

    def do_POST(self):
        cls = type(self)
        cls.hits += 1
        length = int(self.headers.get("Content-Length") or 0)
        self.rfile.read(length)
        idx = min(cls.hits - 1, len(cls.plan) - 1)
        status, body = cls.plan[idx]
        payload = body.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def log_message(self, *a):
        pass


srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
port = srv.server_address[1]
threading.Thread(target=srv.serve_forever, daemon=True).start()

# 前两次 500，第三次成功
Handler.plan = [(500, "{}"), (500, "{}"), (200, '{"errcode": 0}')]
Handler.hits = 0
n = monitor.Notifier(f"http://127.0.0.1:{port}/hook", retries=2, timeout=3)
start = time.time()
n.send("测试")
elapsed = time.time() - start
print(f"  两次 500 后成功: 请求 {Handler.hits} 次, 耗时 {elapsed:.1f}s, last_error={n.last_error!r}")
assert Handler.hits == 3 and n.last_error == ""

# 一直 500 -> 重试到底并记录错误
Handler.plan = [(500, "{}")]
Handler.hits = 0
n2 = monitor.Notifier(f"http://127.0.0.1:{port}/hook", retries=2, timeout=3)
n2.send("测试")
print(f"  一直 500: 请求 {Handler.hits} 次, last_error 非空: {bool(n2.last_error)}")
assert Handler.hits == 3 and n2.last_error

# errcode != 0 -> 不重试
Handler.plan = [(200, '{"errcode": 93000, "errmsg": "invalid webhook url"}')]
Handler.hits = 0
n3 = monitor.Notifier(f"http://127.0.0.1:{port}/hook", retries=2, timeout=3)
n3.send("测试")
print(f"  errcode 非 0: 请求 {Handler.hits} 次（应只 1 次）, last_error={n3.last_error!r}")
assert Handler.hits == 1 and "93000" in n3.last_error

srv.shutdown()
print()
print("全部通过")
