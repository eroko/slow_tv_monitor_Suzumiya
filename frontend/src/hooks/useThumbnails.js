import { useCallback, useEffect, useRef, useState } from "react";

/** 定时抓帧，返回 { 流名称: { url, err } } */
export default function useThumbnails(streams, enabled, interval = 25000) {
  const [shots, setShots] = useState({});
  const streamsRef = useRef(streams);
  streamsRef.current = streams;
  const liveUrls = useRef({});

  const refresh = useCallback(async () => {
    if (!enabled || document.hidden) return;
    const targets = streamsRef.current.filter((s) => s.state !== "down");
    await Promise.all(
      targets.map(async (s) => {
        try {
          const res = await fetch(
            "/api/snapshot?name=" + encodeURIComponent(s.name) + "&t=" + Date.now()
          );
          if (!res.ok) throw new Error("HTTP " + res.status);
          const url = URL.createObjectURL(await res.blob());
          const old = liveUrls.current[s.name];
          liveUrls.current[s.name] = url;
          setShots((prev) => ({ ...prev, [s.name]: { url, err: false } }));
          if (old) setTimeout(() => URL.revokeObjectURL(old), 2000);
        } catch (err) {
          setShots((prev) => ({
            ...prev,
            [s.name]: { url: prev[s.name]?.url ?? null, err: true },
          }));
        }
      })
    );
  }, [enabled]);

  // 首次拿到流列表时补抓一轮（此时 streams 还是空的）
  const names = streams.map((s) => s.name).join("|");
  useEffect(() => {
    if (names) refresh();
  }, [names, refresh]);

  useEffect(() => {
    refresh();
    const timer = setInterval(refresh, interval);
    const onVisible = () => {
      if (!document.hidden) refresh();
    };
    document.addEventListener("visibilitychange", onVisible);
    return () => {
      clearInterval(timer);
      document.removeEventListener("visibilitychange", onVisible);
      Object.values(liveUrls.current).forEach((url) => URL.revokeObjectURL(url));
      liveUrls.current = {};
    };
  }, [refresh, interval]);

  return shots;
}
