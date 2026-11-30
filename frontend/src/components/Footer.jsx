import { Popover, Segmented, Switch, Typography } from "antd";
import { fmtNum, fmtUptime } from "../utils";

const { Text } = Typography;

const METRICS = [
  { label: "亮度", value: "yavg" },
  { label: "码率", value: "bitrate" },
  { label: "延迟", value: "latency" },
];

export default function Footer({
  streams, uptime, preview, onTogglePreview, metric, onMetricChange, onOpenAbout,
  themes = [], themeId, onThemeChange, colors = [], cfg = {},
}) {
  // 判据直接读后端返回的实际配置，改阈值后这里跟着变（与「运行概览」同一口径）
  const judge = [
    cfg.stall_timeout != null ? "断流 " + fmtNum(cfg.stall_timeout) + "s" : null,
    cfg.black_min_duration != null ? "黑屏 " + fmtNum(cfg.black_min_duration) + "s" : null,
    cfg.hls_stall_timeout != null ? "切片停滞 " + fmtNum(cfg.hls_stall_timeout) + "s" : null,
  ]
    .filter(Boolean)
    .join(" · ");

  return (
    <footer className="foot">
      <Text type="secondary">监控对象：{streams.length} 路 HLS 慢直播</Text>
      <span className="sep">/</span>
      <Text type="secondary">判据：{judge || "—"}</Text>
      <span className="sep">/</span>
      <Text type="secondary">运行 {fmtUptime(uptime)}</Text>
      <div className="right">
        <span className="legend">
          <i style={{ background: colors[0] || "#22d3ee" }} />亮度
          <i style={{ background: colors[1] || "#a78bfa" }} />码率
          <i style={{ background: colors[2] || "#fb923c" }} />延迟
          <i style={{ background: colors[3] || "#34d399" }} />音量
        </span>
        <span className="metric-switch">
          <Text type="secondary">主指标</Text>
          <Segmented size="small" options={METRICS} value={metric} onChange={onMetricChange} />
        </span>
        <span className="switch">
          <Switch size="small" checked={preview} onChange={onTogglePreview} />
          <Text type="secondary">画面预览</Text>
        </span>
        <Text type="secondary">2s 刷新</Text>
        <Popover
          trigger="click"
          placement="topRight"
          content={
            <div className="theme-list">
              <div className="theme-group">深色</div>
              {themes
                .filter((t) => t.mode !== "light")
                .map((t) => (
                  <button
                    key={t.id}
                    type="button"
                    className={"theme-item" + (t.id === themeId ? " active" : "")}
                    onClick={() => onThemeChange(t.id)}
                  >
                    <i style={{ background: t.accent, color: t.accent }} />
                    {t.label}
                  </button>
                ))}
              <div className="theme-group">浅色</div>
              {themes
                .filter((t) => t.mode === "light")
                .map((t) => (
                  <button
                    key={t.id}
                    type="button"
                    className={"theme-item" + (t.id === themeId ? " active" : "")}
                    onClick={() => onThemeChange(t.id)}
                  >
                    <i style={{ background: t.accent, color: t.accent }} />
                    {t.label}
                  </button>
                ))}
            </div>
          }
        >
          <span className="about-link">主题</span>
        </Popover>
        <span className="about-link" onClick={onOpenAbout}>关于</span>
      </div>
    </footer>
  );
}
