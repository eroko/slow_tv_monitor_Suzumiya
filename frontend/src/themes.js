export const THEMES = [
  // 深色
  { id: "cyan", label: "深空青", mode: "dark", accent: "#22d3ee", accent2: "#0ea5e9", bg: "#04070c", panel: "rgba(13, 21, 32, .78)", series: ["#22d3ee", "#a78bfa", "#fb923c", "#34d399"] },
  { id: "blue", label: "科技蓝", mode: "dark", accent: "#60a5fa", accent2: "#3b82f6", bg: "#03070f", panel: "rgba(13, 21, 34, .78)", series: ["#60a5fa", "#22d3ee", "#fb923c", "#34d399"] },
  { id: "emerald", label: "翡翠绿", mode: "dark", accent: "#34d399", accent2: "#10b981", bg: "#030b09", panel: "rgba(11, 25, 21, .78)", series: ["#34d399", "#60a5fa", "#fbbf24", "#f472b6"] },
  { id: "violet", label: "星紫", mode: "dark", accent: "#a78bfa", accent2: "#8b5cf6", bg: "#07050f", panel: "rgba(21, 17, 35, .78)", series: ["#a78bfa", "#22d3ee", "#fb923c", "#34d399"] },
  { id: "gold", label: "鎏金", mode: "dark", accent: "#fbbf24", accent2: "#f59e0b", bg: "#0b0803", panel: "rgba(26, 20, 11, .78)", series: ["#fbbf24", "#60a5fa", "#fb923c", "#34d399"] },
  { id: "indigo", label: "靛青", mode: "dark", accent: "#818cf8", accent2: "#6366f1", bg: "#05060f", panel: "rgba(20, 22, 42, .78)", series: ["#818cf8", "#22d3ee", "#fb923c", "#34d399"] },
  { id: "teal", label: "极光", mode: "dark", accent: "#2dd4bf", accent2: "#14b8a6", bg: "#030b0a", panel: "rgba(16, 32, 30, .78)", series: ["#2dd4bf", "#60a5fa", "#fbbf24", "#a78bfa"] },
  { id: "rose", label: "玫瑰", mode: "dark", accent: "#f472b6", accent2: "#ec4899", bg: "#0d0509", panel: "rgba(38, 20, 30, .78)", series: ["#f472b6", "#22d3ee", "#fbbf24", "#34d399"] },
  { id: "slate", label: "石墨", mode: "dark", accent: "#94a3b8", accent2: "#64748b", bg: "#080a0d", panel: "rgba(24, 28, 35, .78)", series: ["#94a3b8", "#22d3ee", "#fb923c", "#34d399"] },
  // 浅色
  { id: "light", label: "日光", mode: "light", accent: "#0ea5e9", accent2: "#38bdf8", bg: "#eef2f8", panel: "rgba(255, 255, 255, .88)", series: ["#0ea5e9", "#8b5cf6", "#f97316", "#059669"] },
  { id: "light-mint", label: "薄荷", mode: "light", accent: "#059669", accent2: "#10b981", bg: "#edf7f2", panel: "rgba(255, 255, 255, .88)", series: ["#059669", "#2563eb", "#d97706", "#7c3aed"] },
  { id: "light-violet", label: "紫藤", mode: "light", accent: "#7c3aed", accent2: "#8b5cf6", bg: "#f5f2fb", panel: "rgba(255, 255, 255, .88)", series: ["#7c3aed", "#0891b2", "#ea580c", "#059669"] },
  { id: "light-amber", label: "暖阳", mode: "light", accent: "#d97706", accent2: "#f59e0b", bg: "#fdf6ec", panel: "rgba(255, 255, 255, .9)", series: ["#d97706", "#2563eb", "#db2777", "#059669"] },
  { id: "light-rose", label: "樱粉", mode: "light", accent: "#db2777", accent2: "#ec4899", bg: "#fdf2f6", panel: "rgba(255, 255, 255, .88)", series: ["#db2777", "#0ea5e9", "#f59e0b", "#059669"] },
  { id: "light-slate", label: "素白", mode: "light", accent: "#475569", accent2: "#64748b", bg: "#f2f4f7", panel: "rgba(255, 255, 255, .9)", series: ["#475569", "#0ea5e9", "#ea580c", "#059669"] },
  { id: "light-indigo", label: "雾蓝", mode: "light", accent: "#4f46e5", accent2: "#6366f1", bg: "#eef0fb", panel: "rgba(255, 255, 255, .88)", series: ["#4f46e5", "#0d9488", "#ea580c", "#16a34a"] },
];

export const DEFAULT_THEME = THEMES[0];

export function resolveTheme(id) {
  return THEMES.find((t) => t.id === id) || DEFAULT_THEME;
}
