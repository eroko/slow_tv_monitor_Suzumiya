import { useEffect, useRef, useState } from "react";

const INITIAL = {
  streams: [],
  pages: [],
  pageProbe: false,
  counts: {},
  history: [],
  uptime: 0,
  updated: "",
  connected: false,
  webhook: false,
  cfg: {},
};

export default function useMonitorData(interval = 2000) {
  const [state, setState] = useState(INITIAL);
  const timer = useRef(null);
  const refreshRef = useRef(null);

  useEffect(() => {
    let alive = true;

    const tick = async () => {
      try {
        const [statusRes, histRes] = await Promise.all([
          fetch("/api/status", { cache: "no-store" }),
          fetch("/api/history?limit=60", { cache: "no-store" }),
        ]);
        if (!statusRes.ok) throw new Error("HTTP " + statusRes.status);
        const data = await statusRes.json();
        let history = null;
        if (histRes.ok) history = (await histRes.json()).items || [];
        if (!alive) return;
        setState((prev) => ({
          streams: data.streams || [],
          pages: data.pages || [],
          pageProbe: !!data.page_probe,
          counts: data.counts || {},
          uptime: data.uptime_sec || 0,
          updated: data.now || "",
          webhook: !!data.webhook,
          cfg: data.config || {},
          history: history ?? prev.history,
          connected: true,
        }));
      } catch (err) {
        if (alive) setState((prev) => ({ ...prev, connected: false }));
      }
      if (alive) timer.current = setTimeout(tick, interval);
    };

    refreshRef.current = tick;
    tick();
    return () => {
      alive = false;
      refreshRef.current = null;
      clearTimeout(timer.current);
    };
  }, [interval]);

  // 外部（比如清空报警历史后）可以立即拉一次，不用等下一个轮询周期
  return { ...state, refresh: () => refreshRef.current && refreshRef.current() };
}
