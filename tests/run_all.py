#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""跑全部回归测试。

    python tests/run_all.py            # 全部
    python tests/run_all.py test_alert # 只跑一个

每个测试都是独立子进程，互不影响（有的会改全局状态、起 HTTP 服务、开线程）。
退出码 0 表示全过，1 表示有失败。
"""

from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path

TESTS_DIR = Path(__file__).resolve().parent
ROOT = TESTS_DIR.parent

CASES = [
    "test_history",        # 报警历史配对（含跨重启遗留、连续两次故障）
    "test_alert",          # 告警聚合、指数退避、心跳
    "test_config_retry",   # 配置校验、删除保护、webhook 重试
    "test_log_snap",       # 日志滚动、断流抓图、截图清理
]

TIMEOUT = 300


def _child_env() -> dict:
    env = dict(os.environ)
    env["PYTHONPATH"] = str(ROOT) + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    env["PYTHONIOENCODING"] = "utf-8"
    return env


def run_one(name: str) -> tuple[bool, float, str]:
    path = TESTS_DIR / f"{name}.py"
    if not path.is_file():
        return False, 0.0, f"找不到 {path}"

    started = time.monotonic()
    try:
        proc = subprocess.run(
            [sys.executable, str(path)],
            cwd=str(ROOT),
            env=_child_env(),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=TIMEOUT,
        )
    except subprocess.TimeoutExpired:
        return False, time.monotonic() - started, f"超时（>{TIMEOUT}s）"

    elapsed = time.monotonic() - started
    output = (proc.stdout or "") + (proc.stderr or "")
    if proc.returncode != 0:
        tail = [ln for ln in output.splitlines() if ln.strip()][-12:]
        return False, elapsed, "退出码 {}\n{}".format(proc.returncode, "\n".join(tail))
    return True, elapsed, output


def main(argv: list[str]) -> int:
    names = [a[:-3] if a.endswith(".py") else a for a in argv] or CASES
    unknown = [n for n in names if n not in CASES]
    if unknown:
        print("未知测试：{}（可选：{}）".format(", ".join(unknown), ", ".join(CASES)))
        return 2

    print("仓库：{}".format(ROOT))
    print("Python：{}".format(sys.version.split()[0]))
    print()

    failed: list[str] = []
    for name in names:
        print("── {} ".format(name) + "─" * max(0, 46 - len(name)))
        ok, elapsed, detail = run_one(name)
        if ok:
            print("   PASS  {:.1f}s".format(elapsed))
        else:
            failed.append(name)
            print("   FAIL  {:.1f}s".format(elapsed))
            for line in detail.splitlines():
                print("   | " + line)
        print()

    total = len(names)
    print("=" * 52)
    if failed:
        print("失败 {}/{}：{}".format(len(failed), total, ", ".join(failed)))
        return 1
    print("全部通过（{} 个）".format(total))
    return 0


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(errors="replace")
    except Exception:
        pass
    sys.exit(main(sys.argv[1:]))
