import { theme as antdTheme } from "antd";

function rgba(hex, alpha) {
  const n = parseInt(hex.slice(1), 16);
  return "rgba(" + ((n >> 16) & 255) + ", " + ((n >> 8) & 255) + ", " + (n & 255) + ", " + alpha + ")";
}

/** 根据主题生成 AntD token，深浅色走不同算法 */
export function buildAntdTheme(t) {
  const light = t.mode === "light";
  return {
    algorithm: light ? antdTheme.defaultAlgorithm : antdTheme.darkAlgorithm,
    token: {
      colorPrimary: t.accent,
      colorInfo: t.accent,
      colorSuccess: light ? "#059669" : "#34d399",
      colorWarning: light ? "#d97706" : "#fbbf24",
      colorError: light ? "#dc2626" : "#f87171",
      colorBgBase: t.bg,
      colorBgContainer: t.panel,
      colorBgElevated: light ? "#ffffff" : t.bg,
      colorBorder: rgba(t.accent, light ? 0.3 : 0.2),
      colorBorderSecondary: rgba(t.accent, light ? 0.16 : 0.1),
      colorText: light ? "#0f172a" : "#e7f0fa",
      colorTextSecondary: light ? "#475569" : "#a9bccf",
      colorTextTertiary: light ? "#64748b" : "#7c8fa5",
      colorTextQuaternary: light ? "#94a3b8" : "#5b6c80",
      borderRadius: 10,
      borderRadiusLG: 14,
      borderRadiusSM: 6,
      fontFamily: '"PingFang SC", "Microsoft YaHei", "Segoe UI", system-ui, sans-serif',
      fontSize: 13,
      controlHeight: 30,
    },
    components: {
      Table: {
        headerBg: "transparent",
        headerColor: light ? "#64748b" : "#7c8fa5",
        headerSplitColor: "transparent",
        rowHoverBg: rgba(t.accent, light ? 0.07 : 0.06),
        borderColor: rgba(t.accent, light ? 0.16 : 0.07),
        cellPaddingBlockSM: 6,
        cellPaddingInlineSM: 10,
        fontSize: 13,
      },
      Tag: { defaultBg: rgba(t.accent, light ? 0.14 : 0.12), defaultColor: t.accent },
      Progress: { remainingColor: rgba(t.accent, 0.12) },
      Tooltip: { colorBgSpotlight: light ? "#ffffff" : "rgba(6, 11, 18, .96)", colorTextLightSolid: light ? "#0f172a" : "#ffffff" },
      Button: {
        defaultBg: light ? "#ffffff" : "rgba(15, 26, 39, .7)",
        defaultBorderColor: rgba(t.accent, light ? 0.28 : 0.18),
        defaultColor: light ? "#334155" : "#a9bccf",
      },
      Descriptions: { labelBg: "transparent" },
      Modal: { contentBg: light ? "#ffffff" : t.bg, headerBg: "transparent" },
    },
  };
}
