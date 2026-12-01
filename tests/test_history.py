"""验证报警历史配对的三个修复"""
from pathlib import Path
import sys, time
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import monitor

# 场景 1：跨进程重启遗留的孤儿开始事件 → 应标为已中断，不算未恢复
monitor.SESSION_START = "2026-11-30 12:00:00"
recs = [
    {"ts": "2026-11-30 11:00:00", "stream": "A", "event": "断流", "detail": "断了"},
]
items = monitor.build_history(recs, 50)
print("场景1 跨重启孤儿:", items[0]["recovered"], items[0]["interrupted"], items[0]["superseded"])
assert items[0]["interrupted"] and items[0]["superseded"], "孤儿应标为已中断"
assert not items[0]["recovered"]

# 场景 2：正常恢复 → 已恢复
monitor.SESSION_START = "2026-11-30 12:00:00"
recs = [
    {"ts": "2026-11-30 13:00:00", "stream": "A", "event": "断流", "detail": "断了"},
    {"ts": "2026-11-30 13:01:00", "stream": "A", "event": "断流恢复", "duration": 60},
]
items = monitor.build_history(recs, 50)
print("场景2 正常恢复:", items[0]["recovered"], items[0]["duration"], items[0]["recover_ts"])
assert items[0]["recovered"] and items[0]["duration"] == 60

# 场景 3：同一路同类连续两次故障，第一次应标已中断
recs = [
    {"ts": "2026-11-30 13:00:00", "stream": "A", "event": "断流", "detail": "第一次"},
    {"ts": "2026-11-30 13:10:00", "stream": "A", "event": "断流", "detail": "第二次"},
    {"ts": "2026-11-30 13:11:00", "stream": "A", "event": "断流恢复", "duration": 60},
]
items = monitor.build_history(recs, 50)
print("场景3 连续两次: 第一条 superseded =", items[1]["superseded"], "| 第二条 recovered =", items[0]["recovered"])
assert items[1]["superseded"], "旧记录应标已中断"
assert items[0]["recovered"]

# 场景 4：中断事件配对
recs = [
    {"ts": "2026-11-30 13:00:00", "stream": "A", "event": "断流", "detail": "断了"},
    {"ts": "2026-11-30 13:05:00", "stream": "A", "event": "断流中断", "duration": 300},
]
items = monitor.build_history(recs, 50)
print("场景4 中断事件: recovered =", items[0]["recovered"], "interrupted =", items[0]["interrupted"], "dur =", items[0]["duration"])
assert items[0]["interrupted"] and not items[0]["recovered"]

# 场景 5：正在持续且在 active 集合里 → live + 计时中
recs = [{"ts": time.strftime("%Y-%m-%d %H:%M:%S"), "stream": "A", "event": "断流", "detail": "正在断"}]
items = monitor.build_history(recs, 50, {("A", "断流")})
print("场景5 持续中: live =", items[0]["live"], "duration =", items[0]["duration"])
assert items[0]["live"] and items[0]["duration"] >= 0

# 场景 6：页面层类型也能进 active
recs = [{"ts": time.strftime("%Y-%m-%d %H:%M:%S"), "stream": "P", "event": "页面卡顿", "detail": "卡住了"}]
items = monitor.build_history(recs, 50, {("P", "页面卡顿")})
print("场景6 页面告警持续中: live =", items[0]["live"], "duration =", items[0]["duration"])
assert items[0]["live"], "页面层告警应能标记为持续中"

print("\n全部通过")
