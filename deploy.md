# 运维补充

部署步骤（Windows / Linux 双平台）已经写进 [README.md](README.md) 的「部署」一章，
这里只补充 Linux 侧的容量、日志与排障细节，避免两处文档各说一套。

## 1. 资源与容量

| 项 | 6 路 1080p25 | 说明 |
| --- | --- | --- |
| CPU | 约 1.1 核（单路 0.18） | 含视频解码、黑屏检测、音频电平 |
| 内存 | 约 1.5 GB（单路 ffmpeg 150 MB） | 波形缓存很小，可忽略 |
| 带宽 | 约 26 Mbps 入站 | 12 路约 54 Mbps |
| 磁盘 | 代码 < 5 MB；日志随事件量增长 | 需要 logrotate，见下 |

2 核 4 GB 的机器跑 6 路很轻松；12 路上限时建议 4 核 8 GB。

> 页面探针（默认关闭）单个再加 0.3~0.5 核、300~500 MB，并会拉起 Chrome 多进程。

## 2. 日志轮转

`events.jsonl` 只追加、不会自己变小。看板只读文件尾部 512 KB，所以文件再大也不拖慢页面，
但磁盘会被慢慢吃掉。建议：

`/etc/logrotate.d/slow-tv`

```
/opt/slow-tv/events.jsonl {
    weekly
    rotate 8
    compress
    missingok
    notifempty
    copytruncate
}
```

`copytruncate` 保证进程不需要重启（进程用追加写，截断后接着写）。

> 应用本身也会滚动：`events.jsonl` 超过 `log_max_bytes`（默认 20 MB）自动变成 `.1`。
> 配了 logrotate 就以 logrotate 为准，把 `log_max_bytes` 设为 0，避免两边同时动手。

**截图**：`snapshots/` 在启动时按 `snapshot_keep_days`（默认 30 天）自动清理，不需要额外 cron。
如果进程长期不重启，也可以再加一条 `find /opt/slow-tv/snapshots -mtime +30 -delete` 兜底。

## 3. 故障排查

| 现象 | 原因 | 处理 |
| --- | --- | --- |
| 启动即退出，提示没有流 | 配置路径不对 | `ExecStart` 用绝对路径 |
| 所有流都报 404 / 403 | 服务器访问不了源站，或被限流 | `curl -I` 源地址确认；并发拉流会被源站限流 |
| 页面探针一直「连接中」 | Chrome 起不来 / 缺系统库 | `journalctl` 看 ERROR；`google-chrome --version` |
| 页面截图中文变方块 | 缺中文字体 | `apt install fonts-noto-cjk` |
| 报警历史时间是 UTC | 系统时区没设 | `timedatectl set-timezone Asia/Shanghai` |
| webhook 返回成功但群里没消息 | 机器人开了关键词或 IP 白名单 | 企业微信后台检查；`curl` 看 `errcode` |
| 日志里 `webhook 推送失败` | 出网需代理 | Python 请求会读 `HTTPS_PROXY`，ffmpeg 不会 |
| 收到「监控进程可能已卡死」 | 5 分钟没有采样 | 看进程是否还在、ffmpeg 是否全都卡住 |

## 4. 与 Windows 的差异

代码只有一处平台分支：

```python
NO_WINDOW = 0x08000000 if IS_WIN else 0   # Linux 上是 0，Popen 直接忽略
```

其余全部跨平台。Windows 特有的 `tasklist` 只出现在临时测试脚本里，不在交付代码中。

| 场景 | Windows | Linux |
| --- | --- | --- |
| 守护进程 | NSSM / 任务计划 | systemd |
| 查看日志 | NSSM 的 AppStdout 文件 | `journalctl -u slow-tv-monitor -f` |
| 开机自启 | 服务自动启动 / `/sc onstart` | `systemctl enable` |
| 停止 | `nssm stop` / `schtasks /end` | `systemctl stop` |

## 5. 升级步骤

```bash
sudo systemctl stop slow-tv-monitor
sudo cp monitor.py pageprobe.py /opt/slow-tv/
sudo cp -r web/dist /opt/slow-tv/web/
sudo chown -R slowtv:slowtv /opt/slow-tv
sudo systemctl start slow-tv-monitor
journalctl -u slow-tv-monitor -n 20
```

`config.json`、`events.jsonl`、`snapshots/` 都不用动；配置新增字段会自动用内置默认值。

> 回滚就是换回旧文件重启，没有数据库迁移之类的问题。
