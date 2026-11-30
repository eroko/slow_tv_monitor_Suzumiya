import { useEffect, useMemo, useState } from "react";
import { App as AntApp, ConfigProvider } from "antd";
import zhCN from "antd/locale/zh_CN";
import { THEMES, resolveTheme } from "./themes.js";
import { buildAntdTheme } from "./theme.js";
import useMonitorData from "./hooks/useMonitorData";
import useThumbnails from "./hooks/useThumbnails";
import { useClock, useFullscreen, useScale } from "./hooks/useLayout";
import Header from "./components/Header";
import StreamCard from "./components/StreamCard";
import HistoryPanel from "./components/HistoryPanel";
import PagesView from "./components/PagesView";
import InfoPanel from "./components/InfoPanel";
import Footer from "./components/Footer";
import ConfigModal from "./components/ConfigModal";
import AboutModal from "./components/AboutModal";

export default function App() {
  useScale();
  const { clock, date, today } = useClock();
  const { streams, counts, history, uptime, connected, webhook, cfg, refresh, pages, pageProbe } =
    useMonitorData(2000);
  // ?view=pages 可直接打开展示页面监控
  const [view, setView] = useState(() =>
    new URLSearchParams(window.location.search).get("view") === "pages" ? "pages" : "streams"
  );
  const [preview, setPreview] = useState(() => localStorage.getItem("preview") !== "0");
  const [metric, setMetric] = useState(() => {
    const allowed = ["yavg", "bitrate", "latency"];
    const fromUrl = new URLSearchParams(window.location.search).get("metric");
    const cached = localStorage.getItem("metric");
    const picked = allowed.includes(fromUrl) ? fromUrl : cached;
    return allowed.includes(picked) ? picked : "yavg";
  });
  const [fullscreen, toggleFullscreen] = useFullscreen();
  // ?config=1 可直接打开配置弹窗（方便投屏端或书签进入）
  const [configOpen, setConfigOpen] = useState(
    () => new URLSearchParams(window.location.search).get("config") === "1"
  );
  const [aboutOpen, setAboutOpen] = useState(
    () => new URLSearchParams(window.location.search).get("about") === "1"
  );
  const [themeId, setThemeId] = useState(() => {
    const fromUrl = new URLSearchParams(window.location.search).get("theme");
    return resolveTheme(fromUrl || localStorage.getItem("theme") || "").id;
  });
  const activeTheme = resolveTheme(themeId);

  useEffect(() => {
    document.documentElement.dataset.theme = activeTheme.id;
    document.documentElement.dataset.mode = activeTheme.mode || "dark";
  }, [activeTheme]);
  const shots = useThumbnails(streams, preview, 25000);

  // 自适应布局：1-4 路用 2 列，5 路以上 3 列，最多 4 行（3×4）
  const total = streams.length;
  const cols = total <= 1 ? 1 : total <= 4 ? 2 : 3;
  const rows = Math.min(4, Math.max(1, Math.ceil(total / cols)));
  const MAX_STREAMS = 12;
  const overLimit = total > MAX_STREAMS;

  const openCount = useMemo(
    // 已中断（进程重启导致）的记录不算「未恢复」，否则页脚会一直挂着一个假警报
    () => history.filter((h) => !h.recovered && !h.superseded && !h.interrupted).length,
    [history]
  );
  const todayCount = useMemo(
    () => history.filter((h) => (h.ts || "").slice(0, 10) === today).length,
    [history, today]
  );

  const onTogglePreview = () => {
    const next = !preview;
    localStorage.setItem("preview", next ? "1" : "0");
    setPreview(next);
  };

  return (
    <ConfigProvider theme={buildAntdTheme(activeTheme)} locale={zhCN}>
      <AntApp>
        <div id="stage">
      <div id="screen">
        <Header
          streams={streams}
          counts={counts}
          connected={connected}
          clock={clock}
          date={date}
          fullscreen={fullscreen}
          onToggleFullscreen={toggleFullscreen}
          onOpenConfig={() => setConfigOpen(true)}
          view={view}
          onViewChange={setView}
        />

        <div className="main">
          {view === "pages" ? (
            <PagesView pages={pages} preview={preview} enabled={pageProbe} />
          ) : overLimit ? (
            <div className="limit-card">
              <div className="code">CONFIG ERROR</div>
              <h2>最多只能配置 12 路监控</h2>
              <p>
                当前配置了 <strong>{total}</strong> 路，请修改 <code>config.json</code> 后重启监控进程
              </p>
            </div>
          ) : (
            <div
              className={"grid d" + rows}
              style={{
                gridTemplateColumns: "repeat(" + cols + ", 1fr)",
                gridTemplateRows: "repeat(" + rows + ", 1fr)",
              }}
            >
              {streams.map((s) => (
                <StreamCard
                key={s.name}
                stream={s}
                shot={shots[s.name]}
                preview={preview}
                metric={metric}
                colors={activeTheme.series}
                bar={[activeTheme.accent2, activeTheme.accent]}
                light={activeTheme.mode === "light"}
              />
              ))}
            </div>
          )}

          <div className="side">
            <HistoryPanel
              history={history}
              openCount={openCount}
              todayCount={todayCount}
              onRefresh={refresh}
            />
            <InfoPanel uptime={uptime} cfg={cfg} webhook={webhook} />
          </div>
        </div>

        <ConfigModal open={configOpen} onClose={() => setConfigOpen(false)} />
        <AboutModal
          open={aboutOpen}
          onClose={() => setAboutOpen(false)}
          streams={streams.length}
          uptime={uptime}
          todayCount={todayCount}
        />

        <Footer
          streams={streams}
          cfg={cfg}
          uptime={uptime}
          preview={preview}
          onTogglePreview={onTogglePreview}
          onOpenAbout={() => setAboutOpen(true)}
          themes={THEMES}
          themeId={activeTheme.id}
          colors={activeTheme.series}
          onThemeChange={(id) => {
            localStorage.setItem("theme", id);
            setThemeId(id);
          }}
          metric={metric}
          onMetricChange={(value) => {
            localStorage.setItem("metric", value);
            setMetric(value);
          }}
        />
        </div>
        </div>
      </AntApp>
    </ConfigProvider>
  );
}
