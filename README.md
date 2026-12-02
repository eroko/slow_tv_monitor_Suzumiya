# 慢直播流监控

盯 HLS 流本身：**断流、黑屏、码率、延迟、音量**，带大屏看板与企业微信/钉钉/飞书告警。
只需 Python 与 ffmpeg，不装 pip 包、不装浏览器。

- 判定：无新帧 240s / 切片停更 450s / 黑屏 60s，另有确认期防抖
- 告警：同一路 10 分钟内合并推送，避免抖动刷屏
- 自监控：进程假死 5 分钟无采样会自己报警
- 看板：六路卡片、四条曲线、报警历史，支持深浅 16 套主题

---

## 部署速查

10 分钟能跑起来的路径，细节见下一章。

| 步骤 | Windows | Linux |
| --- | --- | --- |
| **1. 装依赖** | `winget install Python.Python.3.12`<br>`winget install Gyan.FFmpeg` | `sudo apt install -y python3 ffmpeg` |
| **2. 放代码** | 解压到 `D:\slow_tv_monitor` | 传到 `/opt/slow-tv` |
| **3. 改配置** | 编辑 `config.json`：填 `webhook`、改 `streams` | 同左 |
| **4. 试跑** | `python monitor.py -c config.json` | `python3 monitor.py -c config.json` |
| **5. 常驻** | NSSM 服务 / 任务计划 | systemd（见下） |
| **6. 看板** | `http://127.0.0.1:8080/` | 同左，或 SSH 隧道 |

**最小文件**：`monitor.py`、`config.json`、`web/dist/`（`pageprobe.py` 只有开页面探针才需要，建议一起带上）。

**跑通的样子**：日志出现「已启动 N 路监控」「看板已启动」，浏览器能看到对应数量的卡片与曲线。

### 日常运维命令

| 操作 | Windows（NSSM） | Linux（systemd） |
| --- | --- | --- |
| 启动 | `nssm start SlowTvMonitor` | `sudo systemctl start slow-tv-monitor` |
| 停止 | `nssm stop SlowTvMonitor` | `sudo systemctl stop slow-tv-monitor` |
| 状态 | `nssm status SlowTvMonitor` | `systemctl status slow-tv-monitor` |
| 实时日志 | `Get-Content monitor.log -Wait` | `journalctl -u slow-tv-monitor -f` |
| 开机自启 | `nssm set SlowTvMonitor Start SERVICE_AUTO_START` | `sudo systemctl enable slow-tv-monitor` |
| 改完配置重启 | `nssm restart SlowTvMonitor` | `sudo systemctl restart slow-tv-monitor` |

---

## 部署

### 环境要求

| 依赖 | 版本 | 说明 |
| --- | --- | --- |
| Python | 3.9+ | 只用标准库，**不需要 pip install** |
| ffmpeg | 4.2+ | 需在 PATH 中；也可用环境变量 `FFMPEG_BIN` 指定绝对路径 |
| Node.js | 18+ | **仅改前端时需要**。`web/dist/` 已构建好，跑监控不需要 |

可选：页面层探针需要 `pip install playwright` + 本机 Chrome；本系统默认关闭，见文末「页面监控」。

### Windows

**1. 装依赖**

```powershell
winget install Python.Python.3.12
winget install Gyan.FFmpeg
```

装完**新开一个终端**再验证（PATH 要重新加载）：

```powershell
python --version
ffmpeg -version
```

**2. 放代码**

解压到不含空格的目录，例如 `D:\slow_tv_monitor`。目录里至少有：

```
monitor.py          config.json        web\dist\        （看板）
pageprobe.py        config.example.json
```

**3. 改配置**

编辑 `config.json`：填 `webhook`、改 `streams`（名称 + 地址），其余用默认值即可。

**4. 先手动跑一次**

```powershell
cd D:\slow_tv_monitor
python monitor.py -c config.json
```

看到「已启动 6 路监控」「看板已启动 http://127.0.0.1:8080/」就正常，浏览器打开确认画面。

**5. 注册成服务（二选一）**

> 别用「仅当用户登录时运行」的计划任务——锁屏或注销后监控会停。

**方案 A：NSSM（推荐，能自动重启）**

先用 `where python` 查到 python.exe 的完整路径，再执行（管理员 PowerShell）：

```powershell
winget install NSSM.NSSM
nssm install SlowTvMonitor "C:\Python312\python.exe"
nssm set SlowTvMonitor AppParameters "monitor.py -c config.json"
nssm set SlowTvMonitor AppDirectory "D:\slow_tv_monitor"
nssm set SlowTvMonitor Start SERVICE_AUTO_START
nssm set SlowTvMonitor AppStdout "D:\slow_tv_monitor\monitor.log"
nssm set SlowTvMonitor AppStderr "D:\slow_tv_monitor\monitor.log"
nssm start SlowTvMonitor
```

> `AppParameters` 和 `AppDirectory` 要分开设：前者是命令行参数，后者是工作目录
> （`events.jsonl`、`snapshots/` 都按工作目录解析）。

**方案 B：任务计划程序**

先建一个 `start.bat`（避免引号转义问题）：

```bat
@echo off
cd /d D:\slow_tv_monitor
"C:\Python312\python.exe" monitor.py -c config.json
```

再在 **cmd** 里注册开机启动：

```bat
schtasks /create /tn "SlowTvMonitor" /tr "D:\slow_tv_monitor\start.bat" /sc onstart /ru SYSTEM /rl HIGHEST /f
```

> SYSTEM 账户起不了 Chrome，但页面探针默认关闭，不影响流监控。
> 改用普通账户时，记得勾选「不管用户是否登录都要运行」，否则锁屏会停。

**6. 局域网访问（可选）**

默认只监听 `127.0.0.1`。要让大屏机访问：

```powershell
python monitor.py -c config.json --web-host 0.0.0.0
# 并放行入站 8080：新建入站规则 → 端口 TCP 8080 → 允许
```

> 配置接口没有鉴权，只在内网开放；公网请走反向代理 + 认证。

### Linux

以 Debian 12 / Ubuntu 22.04 为例。

**1. 装依赖**

```bash
sudo apt update
sudo apt install -y python3 ffmpeg curl
# CentOS/RHEL：sudo dnf install -y python3 ffmpeg（ffmpeg 需 EPEL/RPM Fusion）
```

**2. 放代码并建专用用户**

把整个项目目录传上去（U 盘、scp、内网共享都行；只有 `monitor.py`、`pageprobe.py`、
`web/dist`、`config.json` 是运行必需的）：

```bash
sudo mkdir -p /opt/slow-tv && sudo chown $USER /opt/slow-tv
scp monitor.py pageprobe.py config.json user@host:/opt/slow-tv/
scp -r web user@host:/opt/slow-tv/

sudo useradd -r -s /usr/sbin/nologin -d /opt/slow-tv slowtv
sudo chown -R slowtv:slowtv /opt/slow-tv
```

**3. systemd**

`/etc/systemd/system/slow-tv-monitor.service`

```ini
[Unit]
Description=Slow TV stream monitor
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
User=slowtv
Group=slowtv
WorkingDirectory=/opt/slow-tv
ExecStart=/usr/bin/python3 /opt/slow-tv/monitor.py -c /opt/slow-tv/config.json
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
```

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now slow-tv-monitor
journalctl -u slow-tv-monitor -f
```

> `WorkingDirectory` 必须设：`events.jsonl`、`snapshots/` 都是相对路径，不设会写到 `/` 然后因权限静默失败。

**4. 看板访问（二选一）**

*SSH 隧道（最省事，不动防火墙）*

```bash
ssh -L 8080:127.0.0.1:8080 user@host
# 本地浏览器开 http://127.0.0.1:8080/
```

*nginx 反代 + 基础认证（给值班大屏用）*

```nginx
server {
    listen 80;
    server_name monitor.example.com;

    auth_basic "slow tv";
    auth_basic_user_file /etc/nginx/.htpasswd;

    location / {
        proxy_pass http://127.0.0.1:8080;
        proxy_set_header Host $host;
        proxy_read_timeout 60s;
    }
}
```

```bash
sudo apt install -y nginx apache2-utils
sudo htpasswd -c /etc/nginx/.htpasswd viewer
sudo systemctl reload nginx
```

**5. 时区**

```bash
sudo timedatectl set-timezone Asia/Shanghai
```

`events.jsonl` 和看板时间是本地时间；`pdt_max_lag` 判据用 epoch 比较，不受时区影响，但机器时钟必须准。

### 上线自检（两个平台通用）

```bash
# ① 能拉流（20 秒后自动退出，不写历史）
python monitor.py --url "http://源地址/index.m3u8" --name 自检 --duration 20

# ② 看板接口
curl -s http://127.0.0.1:8080/api/status | head -c 200

# ③ 告警通道（会真的发一条到群里）
#    临时用坏地址触发一次，确认收到后删掉
python monitor.py --url "http://127.0.0.1/none.m3u8" --name 通道测试 \
  --webhook "https://qyapi.weixin.qq.com/cgi-bin/webhook/send?key=xxx" --duration 40
```

看板上应能看到：六张卡片、四条曲线（亮度/码率/延迟/音量）、报警历史、页脚判据与「未恢复」计数。

### 平台差异对照

| 项 | Windows | Linux |
| --- | --- | --- |
| 进程守护 | NSSM 服务 / 任务计划 | systemd |
| 日志 | NSSM 重定向到文件 | journald |
| 运行用户 | SYSTEM 或管理员账户 | 专用 `slowtv` 用户 |
| 路径 | 建议不含空格的中文路径 | `/opt/slow-tv` |
| 看板默认监听 | 127.0.0.1 | 127.0.0.1 |

### 升级

停服务 → 覆盖 `monitor.py` / `pageprobe.py` / `web/` → 启动。`config.json`、`events.jsonl`、`snapshots/` 保留即可；
配置文件新增的键会用内置默认值补齐，不必手工迁移。

更细的 Linux 运维（容量估算、日志轮转、故障排查）见 [deploy.md](deploy.md)。

## 测试

纯标准库写的脚本式测试，不需要 pytest，也不需要装依赖；Windows / Linux 通用。

```bash
python tests/run_all.py              # 全部（约 20 秒）
python tests/run_all.py test_alert   # 只跑一个
```

| 测试 | 覆盖 |
| --- | --- |
| `test_history` | 报警历史配对：正常恢复、跨重启遗留的孤儿、同类连续两次、中断事件、持续中计时 |
| `test_alert` | 告警聚合（短故障不推送 / 窗口内合并）、指数退避、心跳检测 |
| `test_config_retry` | 配置校验（重名 / 缺字段 / 协议 / 端口 / JSON 语法）、`--url` 模式的删除保护、webhook 重试与拒收 |
| `test_log_snap` | 事件日志滚动、断流截图（实时帧失败时退回缓存）、截图过期清理 |

每个测试都在独立子进程里跑，改全局状态的用例互不影响；`run_all.py` 在任意目录下执行都可以，
退出码 0 表示全过，1 表示有失败。

## 判定逻辑

### 断流

以下任一成立即判定断流，三者互为补充：

| 判据 | 覆盖场景 | 默认阈值 |
| --- | --- | --- |
| ffmpeg 无新画面输出 | 源站卡死、网络中断、拉流挂起 | 30s |
| m3u8 切片不推进 | CDN 卡住、源端不再产切片（ffmpeg 可能还在读旧缓存） | 45s |

> 如果配置的是 master 播放列表（内容是 `#EXT-X-STREAM-INF` 加一个子列表名），探针会自动跟进到真正的媒体列表再比对切片，
> 否则 master 内容永远不变，会被误判成断流。
| 拉流进程退出 | 404、鉴权失败、地址写错 | 立即 |
| 切片时间戳落后 | 源端编码或上传停了，CDN 还在供旧切片 | 900s |

判为故障后：等待确认期（默认 20s）→ 告警一次 → 自动重启 ffmpeg 重连 → 画面恢复并连续正常 20s 后发一条恢复通知。
重连过程中告警状态不会被清掉，避免"断一下、重连一下"导致告警被吞。

### 黑屏

用 ffmpeg 的 `blackdetect` 逐帧判断（画面中所有像素亮度低于阈值视为黑场），
连续黑屏达到 `black_min_duration`（默认 15s）才告警，恢复并连续正常 8s 后自动通知，并在 `snapshots/` 存一张截图。
告警正文会带上当时的平均亮度 YAVG，方便判断是"真黑屏"还是"夜间暗场景"。

### 音频电平

每路流额外解码一条音频，用 `astats` 取 RMS 电平（dBFS），和视频共用同一次拉流（不额外消耗带宽）：

- 卡片底部统计里显示 **音量 dB**，低于 `audio_min_db`（默认 -45）视为无声，数字变灰
- **有声即视为播出正常**：只要电平超过阈值，即使画面暂时没有新帧（`audio_keeps_alive`，默认开），
  状态变成 **仅音频**，不触发断流告警——音乐还在播就说明播出链路没断
- 画面恢复推进后自动退出「仅音频」，日志里各记一条
- 流里没有音轨时自动关闭这一项（只打一条 WARN，不影响其他判据）

> 实测六路：看敦化 -20 dB、中成 -17、六鼎山 -22、渤海湖 -12、雁鸣湖 -15，
> 而**敖东大桥是 -71 dB（基本静音）**，所以那一路不会被「仅音频」豁免。

### 告警聚合与自监控

慢直播源经常几十秒抖一下，每次都推 webhook 会让值班麻木，所以有两级过滤：

| 机制 | 行为 | 参数 |
| --- | --- | --- |
| 短故障只留痕 | 持续时长小于阈值的故障只写 `events.jsonl` 和看板，**不推送** | `alert_min_duration`（默认 0，即关闭；见下方说明） |
| 窗口合并 | 同一路同类故障在窗口内重复发生，只推第 1、3 次，之后每 5 次推一条汇总（带「10 分钟内第 N 次」） | `alert_merge_window`（默认 600s） |

> 被抑制的短故障**不占用合并窗口**，否则连抖几次会把后面第一次真故障也吞掉。
> 恢复通知只在当初真的推过告警时才发，不会出现「没报警却报恢复」。
>
> `alert_min_duration` 要大于 `down_confirm` 才有实际意义：告警触发时的「持续」就等于确认期，
> 如果两者都是 60s，这条过滤永远不生效。默认配置里 `down_confirm=60` 已经把短抖动挡在门外，
> 所以这项默认关闭，真正抗噪的是下面的合并窗口。

**自监控**：进程如果假死（线程卡住、ffmpeg 全崩），靠流层告警是发现不了的——
所以内置了心跳线程，任何一路超过 `watchdog_timeout`（默认 300s）没有采样就推送
「监控进程可能已卡死」，恢复后补一条恢复通知，未恢复时每 30 分钟重复提醒一次。

**重连退避**：源站长时间宕机时，重连间隔按 `restart_backoff`（8s）→ 16 → 32 … 增长，
封顶 `restart_backoff_max`（默认 120s）；画面连续正常 30 秒后重置回初始值。

## 配置项

`config.json` 里 `defaults` 是全局默认值，`streams` 里每一项可以覆盖任意字段。

启动时会先校验配置，不合法直接报错退出（退出码 1），不会带着坏配置空转：

| 检查项 | 报错示例 |
| --- | --- |
| JSON 语法 | `config.json 不是合法 JSON：第 12 行第 5 列 —— Expecting ',' delimiter` |
| 流重名 | `流名称重复：「敖东大桥」出现在第 1 路和第 2 路` |
| 缺字段 | `第 3 路（渤海湖公园）缺少 url` |
| 协议不支持 | `第 2 路的地址协议不支持：ftp://...（只支持 http/https/rtmp/rtsp）` |
| 端口越界 | `web_port 必须是 0~65535 的整数` |

| 字段 | 默认 | 说明 |
| --- | --- | --- |
| `black_min_duration` | 15 | 黑屏持续多少秒告警 |
| `black_pixel_threshold` | 0.1 | 像素亮度阈值，0.1 表示亮度低于 25/255 的像素算黑 |
| `stall_timeout` | 30 | 多少秒没有新画面算断流 |
| `down_confirm` | 20 | 断流持续多少秒才真正告警 |
| `down_recover_confirm` | 20 | 恢复正常多少秒才算真正恢复，防止闪断把计时清零 |
| `black_recover_confirm` | 8 | 黑屏恢复正常多少秒才算解除 |
| `hls_probe` | true | 是否额外轮询 m3u8 判断切片是否刷新 |
| `hls_stall_timeout` | 45 | m3u8 多久不推进算断流 |
| `probe_interval` | 5 | 轮询 m3u8 的间隔 |
| `restart_backoff` | 8 | 断流后重启 ffmpeg 的等待时间（指数退避的起点） |
| `restart_backoff_max` | 120 | 重连退避的上限 |
| `alert_min_duration` | 0 | 短于该秒数的故障只记录不推送，0 关闭。要大于 `down_confirm` 才有效 |
| `alert_merge_window` | 600 | 同一路同类故障的合并窗口 |
| `watchdog_timeout` | 300 | 超过该秒数没有采样就推送「监控可能已卡死」，0 关闭 |
| `log_max_bytes` | 20971520 | `events.jsonl` 超过该大小就滚动成 `.1`，0 关闭 |
| `snapshot_keep_days` | 30 | 删除超过该天数的截图，0 关闭 |
| `snapshot_cleanup_interval` | 21600 | 定期清理截图的间隔（秒），默认 6 小时；0 = 只在启动时清一次 |
| `sample_fps` | 1 | 每秒抽几帧做检测 |
| `status_interval` | 300 | 每隔多少秒打印一行运行状态，0 表示关闭 |
| `pdt_max_lag` | 900 | 切片时间戳落后多少秒算源端停更，0 关闭。慢直播正常有几分钟延迟，别设太小 |
| `audio_probe` | true | 是否采集音频电平（关闭后不解码音频，省一点 CPU） |
| `audio_min_db` | -45 | 高于该 dBFS 视为有声，-45 约等于很轻的背景音 |
| `audio_keeps_alive` | true | 有声时画面没新帧不判断流，状态显示「仅音频」 |
| `net_probe` | true | 是否探测码率与切片延迟（每次新切片更新时发一个 Range 请求） |
| `net_probe_bytes` | 2048 | 探测请求读取的字节数，只用于拿到 Content-Range 总大小和首包耗时 |
| `realtime` | false | 按实时速度读取，仅本地文件测试用 |

命令行参数 `--stall-timeout`、`--down-confirm`、`--black-min-duration`、
`--hls-stall-timeout`、`--restart-backoff`、`--no-hls-probe` 会覆盖配置文件里的值，
`--duration N` 跑 N 秒后自动退出（联调用）。

## 调参建议

1. **静态机位不会误报**：黑屏判据只看亮度，不看画面是否变化，慢直播的固定机位不受影响。
2. **夜间本身就黑**：把 `black_pixel_threshold` 降到 0.05，或把 `black_min_duration` 加大到 30s。
3. **网络抖动多**：`down_confirm` 调到 30s，`stall_timeout` 不要低于 15s。
4. **点播/回放源**：关掉 `hls_probe`，否则播放列表不推进会被误判成断流。
5. **hls_stall_timeout 怎么定**：取切片时长的 5~8 倍。3s 切片的源设 20s 就够，10s 切片设 60s。
6. **多路并发**：每路 1080p 大约 0.5~1 个 CPU 核（需要解码抽帧），路数多时优先调大 `restart_backoff` 错开重连。

## 页面监控（可选）

流层探针判断的是「源站还在不在推流」，但用户实际会遇到另一类问题：源流正常，**网页里的播放器却不出画面**。
所以额外提供了一个页面层探针 `pageprobe.py`：用真实 Chrome 打开直播页，逐项检查播放器状态。

### 依赖

```bash
pip install playwright          # 只用系统已装的 Chrome，不需要 playwright install 下载内核
```

机器上必须装 Chrome（会自动用 `channel="chrome"` 启动）。没装也有兜底，会退回 Playwright 自带内核，
但自带的内核不含 H.264 解码器，直播流多半播不了，只适合排查页面脚本问题。

### 配置

```json
"pages": [
  {
    "name": "吉林直播页面",
    "url": "https://twlive.jlntv.cn/share/xxx.shtml?id=119074&key=5",
    "check_interval": 5,
    "stall_confirm": 30,
    "black_confirm": 20,
    "load_confirm": 40
  }
]
```

| 字段 | 默认 | 说明 |
| --- | --- | --- |
| `check_interval` | 5 | 每几秒采样一次播放器 |
| `stall_confirm` | 20 | 画面多久不推进算卡顿 |
| `black_confirm` | 20 | 全黑多久算黑屏 |
| `load_confirm` | 30 | 页面打不开多久算故障 |
| `black_yavg` | 18 | 亮度低于该值、同时方差也低才判黑屏 |
| `black_variance` | 30 | 方差阈值，用来区分「纯黑」和「暗但有色块」 |
| `device` | mobile | `mobile` = iPhone UA + 微信/手机常见视口（默认）；`desktop` = 桌面视口。用户主要在手机上看，就用 mobile |
| `user_agent` | 空 | 自定义 UA，空则用内置 iPhone Safari UA |
| `viewport` | [1366, 800] | 仅 `device=desktop` 时生效的视口尺寸 |
| `allow_insecure` | true | 允许 https 页面加载 http 流（这个站就是混合内容） |

### 判定

每次采样读取：`currentTime`（是否推进）、`readyState` / `networkState`、`video.error`、
缓冲水位、丢帧数，以及把当前帧画到 canvas 上算亮度与方差。据此给出四种状态：

| 状态 | 触发条件 |
| --- | --- |
| 正常 | 画面在推进、解出帧、亮度方差正常 |
| 卡顿 | `currentTime` 超过 `stall_confirm` 不推进，或播放器根本没起播 |
| 黑屏 | 亮度 < 18 且方差 < 30，持续 `black_confirm` |
| 无法播放 | `video.error` 非 0（解码失败 / 格式不支持） |

告警与流监控共用同一套：确认期去抖 → 写 `events.jsonl` → webhook → 报警历史；
看板「页面监控」视图每 5 秒刷新一次播放器截图（`GET /api/page_shot?name=...`）。

> 默认按**移动端**打开：iPhone UA、390×844 视口、触屏、DPR 3。因为这个站的大部分观众在手机/微信里看，
> 桌面视口的渲染结果和他们看到的不一样。要按桌面检查就设 `"device": "desktop"`。
>
> 实测这个站（2026-11）在桌面 Chrome 里曾报 `MEDIA_ERR_DECODE`：页面的 `videojs-contrib-hls`
> 没在现代 Chrome 上接管，直接把 m3u8 塞进 `<video>`，而桌面 Chrome 不支持原生 HLS。
> 页面探针会如实报「卡顿 / 播放器没有开始播放」，这是页面本身的问题，不是探针误报。

## 看板

`--web-port 8080` 启动后打开 <http://127.0.0.1:8080/>，是给值班大屏用的监控墙：

- 画面按 1920×1080 设计，浏览器里等比缩放，任何分辨率都能铺满；右上角「全屏」按钮可直接投屏
- **自适应布局**：1–4 路排 2 列、5–12 路排 3 列，行数随数量增长，最多 3×4；卡片密度（预览高度、字号、图表高度）跟着行数自动压缩。
  超过 12 路时看板不渲染卡片，直接显示「最多只能配置 12 路」的配置错误提示；监控进程仍继续运行，控制台同时输出 ERROR
- 六路卡片：实时画面、状态灯、指标大数字与最近 60 秒曲线、故障持续、静默时长、码率、音量 dB、重启次数
- 每张卡一张合并曲线：**青色面积 = 亮度、紫色线 = 码率、橙色线 = 延迟、绿色虚线 = 音量**，四条各走独立量程，悬停同时显示四个值
  （音量按 0 dB 最响、-60 dB 以下贴底归一化，悬停提示里显示真实 dB 值）
- 页脚「主指标」切换卡片大数字（亮度 / 码率 / 延迟），也可用 `?metric=latency` 直接打开
- 异常卡片红框发光、状态灯闪烁，原因压在画面底部
- 右上角「配置」（或 `?config=1`）打开监控源管理：表格列出当前所有流，可删除；下方表单填名称 + 地址即可新增。
  改动立即生效（动态启停 worker），并写回 `config.json`，重启后保留
- 右下角「主题」切换 16 套配色（9 深色 + 7 浅色），选择器按深浅分组，也可用 `?theme=light-mint` 直接打开，选择记在浏览器本地。

  | 深色 | 浅色 |
  | --- | --- |
  | 深空青 / 科技蓝 / 翡翠绿 / 星紫 / 鎏金 / 靛青 / 极光 / 玫瑰 / 石墨 | 日光 / 薄荷 / 紫藤 / 暖阳 / 樱粉 / 素白 / 雾蓝 |

  主题只改强调色、面板和背景，正常/断流/黑屏的语义色始终不变。
  浅色主题由根节点的 `data-mode="light"` 统一提供文字色、面板色和阴影，各主题只覆盖强调色与底色；
  切到浅色时会同步切换 AntD 的 `defaultAlgorithm`、图表配色与 tooltip 样式，语义色也会加深一档（绿 `#059669`、红 `#dc2626`）保证白底对比度。
- 右下角「关于」（或 `?about=1`）：版本、技术栈、本次运行统计、检测能力清单
- 右侧「报警历史」：同时记录**断流时间**和**恢复时间**，持续时长由两者算出。
  已恢复的行恢复时间与状态都是绿色；未恢复的那条持续时长实时递增（带「…」并标「计时中」）；
  **已中断**表示监控进程重启/退出时这次故障还没恢复，新进程不会再为它补恢复事件，
  这类记录不计入页脚的「未恢复」计数（否则会一直挂着一个永远消不掉的假警报）
- 「报警历史」右上角「清除」一键清空历史（二次确认）。正在故障中的流会保留一条开始记录，
  避免清空后当前故障从列表里消失、恢复时配对失败（页面层的告警同样保留）
- 右侧「运行概览」：运行时长、采集频率、判定阈值、告警通道状态
- 画面预览每 25 秒抓一帧（缓存 20 秒）。6 路约每分钟 14 次取帧，低配机器可在右下角关掉

前端是 **React 18 + Ant Design 5 + Vite**，源码在 `frontend/`，构建产物输出到 `web/dist/`，由监控进程直接托管。

```bash
cd frontend
npm install            # 首次
npm run build          # 产出 web/dist
npm run dev            # 可选：开发模式，5173 端口，/api 自动代理到 8080
```

UI 组件全部来自 Ant Design（`ConfigProvider` 的 darkAlgorithm + token 统一配色圆角）：
报警历史是 `Table`，类型是 `Tag`，状态是 `Badge`，亮度条是 `Progress`，运行概要是 `Descriptions`，
另有 `Tooltip`、`Switch`、`Button`。大屏的版式、卡片、网格背景仍是手写 CSS，方便做投屏效果。
图表用 **ECharts**（按需引入折线、坐标轴、提示框、阈值线）。

曲线效果：四条序列共用一个时间轴（后端统一按秒采样），亮度走绝对量程 0–255、码率 0–6 Mbps+、延迟 0–600 ms+、
音量按 dB 归一化到 0–100，互不压缩也不会糊在一起；悬停可同时读到四个数值，亮度序列保留黑场阈值虚线。
产物约 440KB gzip（业务 235KB + React 45KB + ECharts 162KB），本地部署不在意体积，全部本地托管、不加载外部资源。
`vite.config.js` 里把 React 和 ECharts 拆成独立 chunk，改业务代码不会让依赖缓存失效。
修改前端后重新 `npm run build` 即可，监控进程不用重启（静态文件每次请求都重新读取）。

默认只监听 `127.0.0.1`。要在局域网看，加 `--web-host 0.0.0.0`，注意接口没有鉴权，别直接暴露到公网。

内置接口（方便接 Prometheus 或自己写页面）：

| 接口 | 说明 |
| --- | --- |
| `GET /api/config` | 当前监控源列表、上限、配置文件路径 |
| `POST /api/streams` | 新增一路，body: `{"name":"...","url":"..."}` |
| `DELETE /api/streams?name=流名称` | 移除一路 |
| `DELETE /api/history` | 清空报警历史（保留进行中的故障），返回 `{"ok":true,"kept":N}` |
| `GET /api/status` | 所有流的状态、实时指标、判定参数 |
| `GET /api/history?limit=100` | 报警历史，开始/恢复已配对 |
| `GET /api/snapshot?name=流名称` | 当前画面 JPEG，失败返回 503 |

### 监控源管理

界面右上角「配置」按钮打开弹窗（也可直接访问 `/?config=1`）：

- 上面是当前所有监控源，点垃圾桶移除（二次确认）
- 下面是新增表单：名称 + 流地址（http/https/rtmp/rtsp）

写入规则：

| 检查项 | 行为 |
| --- | --- |
| 名称必须唯一、≤24 字 | 不满足返回 409 |
| 最多 12 路 | 达到上限后按钮禁用，接口返 409 |
| 地址协议 | 非 http/https/rtmp/rtsp 直接拒绝 |
| 地址可达性 | 加之前轻量探一次 m3u8，失败只提示不阻止（有些源需要 Referer） |
| 跨站提交 | 校验 `Origin` 与 `Host`，不一致返回 403 |

改动立即生效并写回 `config.json`——新流直接起 worker，删除的流会先停掉 ffmpeg 再移除，不用重启进程。
如果进程是用 `--url` 单流模式启动的（没有配置文件），弹窗会禁用新增并提示无法保存。

> 接口没有鉴权，任何能访问看板的人都能改配置。默认只监听 `127.0.0.1`；如果要开给局域网，建议再加一层反代鉴权。

### 码率与加载延迟

每出现一个新切片，探针会对这个切片发一次 `Range: bytes=0-2047` 请求，用响应头算两个网络指标：

| 指标 | 算法 | 含义 |
| --- | --- | --- |
| 码率 | `Content-Range 总字节数 × 8 ÷ EXTINF` | CDN 实际下发的媒体码率，掉零或明显低于声明值就是有问题 |
| 切片延迟 | 首包到达耗时（TTFB） | 拉取切片的响应速度，持续上涨说明 CDN 或回源变慢 |

每次只读 2KB，6 路每分钟约 40 个请求，对源站几乎没有压力。非 HLS 源（RTMP/FLV）拿不到这两个指标，卡片显示 `--`。


## 告警

按 webhook 域名自动适配企业微信、钉钉、飞书的机器人格式，其他地址按 `{"text": "..."}` POST。

- **失败重试**：网络错误 / 5xx 自动重试 2 次（间隔 1s、2s），仍失败只记 WARN，不影响监控主流程
- **业务拒收识别**：机器人返回 `errcode != 0`（关键词不匹配、IP 白名单、机器人被移除）时
  直接记录原因且**不重试**——这类问题重试也不会成功
- 钉钉机器人如果开了「自定义关键词」，建议把关键词设成「告警」

## 输出

- 控制台日志（`ALERT` 级别即告警）
- `events.jsonl`：结构化事件，含流名称、事件类型、原因、持续时长
- `snapshots/`：故障截图，文件名带 `_down`（断流）或 `_black`（黑屏）后缀

**日志滚动**：`events.jsonl` 超过 `log_max_bytes`（默认 20 MB）时滚动成 `events.jsonl.1`，
只保留上一份。Windows 上 NSSM 重定向的 `monitor.log` 不受程序控制，建议在服务里开启 NSSM 自带滚动：

```powershell
nssm set SlowTvMonitor AppRotateFiles 1
nssm set SlowTvMonitor AppRotateOnline 1
nssm set SlowTvMonitor AppRotateBytes 10485760
```

**截图清理**：`snapshot_keep_days`（默认 30 天）之前的截图会被删除。清理时机有两个：
进程启动时扫一遍，之后每 `snapshot_cleanup_interval`（默认 6 小时）再扫一次——
常驻进程几个月不重启也不会让目录无限增长。把间隔设为 0 则只在启动时清理。

**断流抓图**：断流告警时会存一张图——优先用看板最近缓存的「故障前最后一帧」，
实时拉不到就退回缓存；两者都没有则跳过并记一条 WARN。

## 已知限制

- 默认只监控流，不监控播放页面 / 播放器（页面探针见「页面监控（可选）」，默认关闭）。
- 监控机必须能直接访问流地址，带鉴权或防盗链的源需要把参数拼进 URL。
- 黑屏靠亮度和像素阈值判定，极端暗场景要按点位调阈值。
- 页面里的流地址是服务端按 id/key 渲染进 HTML 的，频道或活动调整后地址会变，需要重新取：

```bash
curl -sL "<页面地址>" | grep -oE "https?://[^\"']+\.m3u8" | sort -u
```