import { Progress, Tag, Tooltip } from "antd";
import MetricChart from "./MetricChart";
import { fmtDur, STATE_TEXT } from "../utils";

const TAG_COLOR = { ok: "success", down: "error", black: "warning", starting: "default" };

function placeholderOf(state, preview) {
  if (!preview) return "预览已关闭";
  if (state === "down") return "画面中断";
  if (state === "black") return "黑屏中";
  if (state === "starting") return "连接中…";
  return "取画面中…";
}

/** 三个指标：数值、单位、量程，大数字和曲线跟随页脚切换 */
function metricView(s, metric) {
  if (metric === "bitrate") {
    return {
      value: s.bitrate == null ? null : s.bitrate / 1000,
      label: "码率 Mbps",
      digits: 1,
      pct: (s.bitrate || 0) / 6000 * 100,
      history: s.bitrate_history,
    };
  }
  if (metric === "latency") {
    return {
      value: s.latency,
      label: "切片首包延迟 ms",
      digits: 0,
      pct: (s.latency || 0) / 1500 * 100,
      history: s.latency_history,
    };
  }
  return {
    value: s.yavg,
    label: "画面亮度 YAVG",
    digits: 0,
    pct: (s.yavg || 0) / 255 * 100,
    history: s.yavg_history,
  };
}

export default function StreamCard({ stream, shot, preview, metric, colors, bar, light }) {
  const s = stream;
  const view = metricView(s, metric);
  const banner =
    (s.reasons && s.reasons[0]) ||
    (s.state === "black"
      ? "画面全黑，亮度 " + Math.round(s.yavg || 0) + "，已持续 " + Math.round(s.black_sec || 0) + "s"
      : "");
  const broken = Math.round(Math.max(s.down_sec || 0, s.black_sec || 0));
  const pct = Math.round(Math.max(0, Math.min(100, view.pct)));

  return (
    <article className={"card " + s.state}>
      <div className={"preview" + (banner ? " has-alert" : "")}>
        {preview && shot?.url ? (
          <img src={shot.url} alt={s.name} />
        ) : (
          <div className="noimg">
            <span>{placeholderOf(s.state, preview)}</span>
          </div>
        )}
        <div className="scrim" />
        <div className="card-head">
          <span className={"dot " + s.state} />
          <h2>{s.name}</h2>
          <Tag bordered={false} color={TAG_COLOR[s.state]} className="state-tag">
            {STATE_TEXT[s.state] || s.state}
          </Tag>
        </div>
        <Tooltip title={"累计解码 " + s.frames.toLocaleString() + " 帧"}>
          <div className="stamp">{s.frames.toLocaleString()} 帧</div>
        </Tooltip>
        {banner ? (
          <div className="alert-line">{banner}</div>
        ) : shot?.err ? (
          <div className="stale">画面获取失败</div>
        ) : null}
      </div>

      <div className="card-body">
        <div className="meter-row">
          <div className="yavg">
            <b>{view.value == null ? "--" : view.value.toFixed(view.digits)}</b>
            <span>{view.label}</span>
          </div>
          <div className="yavg-wrap">
            <Progress
              percent={pct}
              showInfo={false}
              size={["100%", 6]}
              strokeColor={{
                "0%": (bar && bar[0]) || "#0ea5e9",
                "100%": (bar && bar[1]) || "#22d3ee",
              }}
              trailColor="rgba(var(--accent-rgb), .1)"
            />
            {metric === "yavg" && <span className="tick" />}
          </div>
        </div>

        <MetricChart
          yavg={s.yavg_history}
          bitrate={s.bitrate_history}
          latency={s.latency_history}
          audio={s.audio_history}
          colors={colors}
          light={light}
        />

        <dl className="stats">
          <div>
            <dt>故障持续</dt>
            <dd className={broken > 0 ? "hot" : undefined}>{broken > 0 ? fmtDur(broken) : "—"}</dd>
          </div>
          <div>
            <dt>静默</dt>
            <dd>{s.silent_sec == null ? "--" : s.silent_sec.toFixed(0) + "s"}</dd>
          </div>
          <div>
            <dt>码率 Mbps</dt>
            <dd>{s.bitrate == null ? "--" : (s.bitrate / 1000).toFixed(1)}</dd>
          </div>
          <div>
            <dt>音量 dB</dt>
            <dd className={s.audio_db == null ? undefined : s.audio_alive ? undefined : "mute"}>
              {s.audio_db == null ? "--" : s.audio_db.toFixed(0)}
            </dd>
          </div>
          <div>
            <dt>重启次数</dt>
            <dd>{s.restarts}</dd>
          </div>
        </dl>
      </div>
    </article>
  );
}
