import { useEffect, useRef } from "react";
import * as echarts from "echarts/core";
import { LineChart } from "echarts/charts";
import { GridComponent, MarkLineComponent, TooltipComponent } from "echarts/components";
import { CanvasRenderer } from "echarts/renderers";

echarts.use([LineChart, GridComponent, MarkLineComponent, TooltipComponent, CanvasRenderer]);

const DEFAULT_COLORS = ["#22d3ee", "#a78bfa", "#fb923c", "#34d399"];

function rgba(hex, alpha) {
  const n = parseInt(hex.slice(1), 16);
  return "rgba(" + ((n >> 16) & 255) + ", " + ((n >> 8) & 255) + ", " + (n & 255) + ", " + alpha + ")";
}

function peakOf(list) {
  let max = 0;
  for (const v of list || []) if (v != null && v > max) max = v;
  return max;
}

function buildOption({ yavg, bitrate, latency, audio }, height, colors, light) {
  const [cMain, cBitrate, cLatency, cAudio] =
    colors && colors.length >= 4 ? colors : DEFAULT_COLORS;
  // 三条线各走各的轴：亮度用绝对量程，码率/延迟用固定量程，避免三条线都贴在顶部
  const maxYavg = 255;
  const maxBitrate = Math.max(6, Math.ceil((peakOf(bitrate) / 1000) * 1.1 * 2) / 2);
  const maxLatency = Math.max(600, Math.ceil((peakOf(latency) * 1.1) / 100) * 100);
  const mbps = (bitrate || []).map((v) => (v == null ? null : Number((v / 1000).toFixed(2))));

  // 音量换算成 0~100：0 dB 最响在顶，-60 dB 以下（静音）贴底
  const audioRaw = audio || [];
  const audioNorm = audioRaw.map((v) =>
    v == null ? null : Math.max(0, Math.min(100, ((v + 60) / 60) * 100))
  );

  const hiddenAxis = { type: "value", show: false, min: 0 };

  return {
    animation: true,
    animationDuration: 600,
    animationDurationUpdate: 450,
    animationEasingUpdate: "linear",
    grid: { left: 0, right: 0, top: 8, bottom: 2 },
    xAxis: { type: "category", boundaryGap: false, show: false },
    yAxis: [
      {
        ...hiddenAxis,
        max: maxYavg,
        splitNumber: 3,
        splitLine: {
          show: true,
          lineStyle: { color: light ? "rgba(15, 23, 42, .08)" : "rgba(56, 189, 248, .06)", width: 1 },
        },
      },
      { ...hiddenAxis, max: maxBitrate, position: "right" },
      { ...hiddenAxis, max: maxLatency, position: "right" },
      // 音量用 0~100 归一化（0 dB 在顶、-60 dB 贴底），和 dB 原值分开存
      { type: "value", show: false, min: 0, max: 100 },
    ],
    tooltip: {
      trigger: "axis",
      backgroundColor: light ? "rgba(255, 255, 255, .97)" : "rgba(6, 11, 18, .94)",
      borderColor: rgba(cMain, light ? 0.35 : 0.25),
      borderWidth: 1,
      padding: [6, 10],
      extraCssText: light ? "box-shadow: 0 6px 18px rgba(15, 23, 42, .12);" : "",
      textStyle: { color: light ? "#0f172a" : "#dbe7f3", fontSize: 11 },
      axisPointer: { type: "line", lineStyle: { color: rgba(cMain, 0.35) } },
      formatter: (params) =>
        (params || [])
          .map((p) => {
            const v = p.value;
            if (v == null) return "";
            if (p.seriesName === "亮度") return p.marker + "亮度 " + Math.round(v) + " YAVG";
            if (p.seriesName === "码率") return p.marker + "码率 " + v.toFixed(2) + " Mbps";
            if (p.seriesName === "音量") {
              const raw = audioRaw[p.dataIndex];
              return p.marker + "音量 " + (raw == null ? "--" : Math.round(raw) + " dB");
            }
            return p.marker + "延迟 " + Math.round(v) + " ms";
          })
          .filter(Boolean)
          .join("<br/>"),
    },
    series: [
      {
        name: "亮度",
        type: "line",
        yAxisIndex: 0,
        data: yavg,
        smooth: 0.35,
        symbol: "none",
        lineStyle: { width: 2, color: cMain, shadowColor: cMain, shadowBlur: 6 },
        areaStyle: {
          // 画布绝对坐标渐变，底部淡出，平直数据也不会糊成实心块
          color: new echarts.graphic.LinearGradient(0, 0, 0, height, [
            { offset: 0, color: rgba(cMain, 0.16) },
            { offset: 1, color: rgba(cMain, 0) },
          ], true),
        },
        markLine: {
          silent: true,
          symbol: "none",
          lineStyle: { color: "rgba(248, 113, 113, .32)", type: "dashed", width: 1 },
          label: { show: false },
          data: [{ yAxis: 25 }],
        },
      },
      {
        name: "码率",
        type: "line",
        yAxisIndex: 1,
        data: mbps,
        smooth: 0.35,
        symbol: "none",
        connectNulls: true,
        lineStyle: { width: 1.4, color: cBitrate },
      },
      {
        name: "延迟",
        type: "line",
        yAxisIndex: 2,
        data: latency,
        smooth: 0.35,
        symbol: "none",
        connectNulls: true,
        lineStyle: { width: 1.4, color: cLatency },
      },
      {
        name: "音量",
        type: "line",
        yAxisIndex: 3,
        data: audioNorm,
        smooth: 0.35,
        symbol: "none",
        connectNulls: true,
        lineStyle: { width: 1.4, color: cAudio, type: "dashed" },
      },
    ],
  };
}

export default function MetricChart({ yavg = [], bitrate = [], latency = [], audio = [], colors, light = false }) {
  const holder = useRef(null);
  const chart = useRef(null);
  const latest = useRef({ yavg, bitrate, latency, audio });
  latest.current = { yavg, bitrate, latency, audio };
  const latestColors = useRef(colors);
  latestColors.current = colors;
  const latestLight = useRef(light);
  latestLight.current = light;

  useEffect(() => {
    const el = holder.current;
    if (!el) return undefined;
    const scale = Math.min(window.innerWidth / 1920, window.innerHeight / 1080) || 1;
    const instance = echarts.init(el, null, {
      renderer: "canvas",
      devicePixelRatio: Math.min(2, (window.devicePixelRatio || 1) * scale),
    });
    chart.current = instance;

    // 容器尺寸随布局密度变化，重设尺寸的同时要重画渐变（渐变按画布绝对坐标）
    const apply = () => {
      instance.setOption(
        buildOption(latest.current, el.clientHeight || 66, latestColors.current, latestLight.current),
        { lazyUpdate: true }
      );
    };
    apply();
    const observer = new ResizeObserver(() => {
      instance.resize();
      apply();
    });
    observer.observe(el);
    const onResize = () => instance.resize();
    window.addEventListener("resize", onResize);

    return () => {
      observer.disconnect();
      window.removeEventListener("resize", onResize);
      instance.dispose();
      chart.current = null;
    };
  }, []);

  useEffect(() => {
    const el = holder.current;
    if (chart.current && el) {
      chart.current.setOption(
        buildOption({ yavg, bitrate, latency, audio }, el.clientHeight || 66, colors, light),
        { lazyUpdate: true }
      );
    }
  }, [yavg, bitrate, latency, audio, colors, light]);

  return <div className="chart" ref={holder} />;
}
