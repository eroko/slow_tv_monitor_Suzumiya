import { useEffect, useState } from "react";
import { Badge, Empty } from "antd";

const STATE_TEXT = {
  ok: "正常",
  starting: "连接中",
  stall: "卡顿",
  black: "黑屏",
  error: "无法播放",
  disabled: "未启用",
};
const BADGE = { ok: "success", starting: "default", stall: "error", black: "warning", error: "error", disabled: "default" };

export default function PagesView({ pages = [], preview, enabled = false }) {
  const [tick, setTick] = useState(0);

  // 页面截图只做低帧率刷新，避免浏览器被截屏拖住
  useEffect(() => {
    const timer = setInterval(() => setTick((v) => v + 1), 5000);
    return () => clearInterval(timer);
  }, []);

  if (!enabled) {
    return (
      <div className="pages-empty">
        <Empty description="页面监控已关闭" image={Empty.PRESENTED_IMAGE_SIMPLE} />
        <p>
          把 <code>config.json</code> 里的 <code>"page_probe"</code> 改成 <code>true</code>
          并重启监控进程即可开启。
        </p>
        <p className="hint">
          页面监控需要启动本地 Chrome，单页约占 0.3~0.5 核、300~500 MB 内存；关掉不影响流监控。
        </p>
      </div>
    );
  }

  if (!pages.length) {
    return (
      <div className="pages-empty">
        <Empty description="开关已打开，但没有配置页面" image={Empty.PRESENTED_IMAGE_SIMPLE} />
        <p>
          在 <code>config.json</code> 的 <code>pages</code> 数组里加一项：
        </p>
        <pre>{'{\n  "pages": [\n    { "name": "直播页", "url": "https://.../share/xxx.shtml" }\n  ]\n}'}</pre>
        <p className="hint">需要本机装有 Chrome，且已 pip install playwright。</p>
      </div>
    );
  }

  return (
    <div className="page-grid">
      {pages.map((p) => (
        <article key={p.name} className={"page-card " + p.state}>
          <div className="page-shot">
            {preview ? (
              <img
                src={"/api/page_shot?name=" + encodeURIComponent(p.name) + "&t=" + tick}
                alt={p.name}
              />
            ) : (
              <div className="noimg"><span>预览已关闭</span></div>
            )}
          </div>

          <div className="page-meta">
            <div className="page-head">
              <span className={"dot " + (p.state === "ok" ? "ok" : p.state === "black" ? "black" : p.state === "starting" ? "" : "down")} />
              <h3>{p.name}</h3>
              <span className="page-device">{p.device === "mobile" ? "移动端" : "桌面"}</span>
              <Badge status={BADGE[p.state] || "default"} text={STATE_TEXT[p.state] || p.state} />
            </div>

            <div className="page-url" title={p.url}>{p.title || p.url}</div>

            {p.detail ? <div className="page-alert">{p.detail}</div> : null}

            <dl className="page-stats">
              <div><dt>播放进度</dt><dd>{p.current_time == null ? "--" : p.current_time.toFixed(0) + "s"}</dd></div>
              <div><dt>缓冲</dt><dd>{p.buffered == null ? "--" : p.buffered.toFixed(1) + "s"}</dd></div>
              <div><dt>丢帧</dt><dd>{p.dropped == null ? "--" : p.dropped}</dd></div>
              <div><dt>画面亮度</dt><dd>{p.yavg == null ? "--" : p.yavg.toFixed(0)}</dd></div>
              <div><dt>分辨率</dt><dd>{p.width ? p.width + "×" + p.height : "--"}</dd></div>
              <div><dt>控制台错误</dt><dd className={p.console_errors ? "hot" : undefined}>{p.console_errors ?? 0}</dd></div>
            </dl>
          </div>
        </article>
      ))}
    </div>
  );
}
