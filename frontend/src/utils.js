export const STATE_TEXT = { ok: "正常", down: "断流", black: "黑屏", starting: "连接中", audio: "仅音频" };

export function fmtDur(sec) {
  if (sec == null) return "—";
  if (sec < 60) return Math.round(sec) + "s";
  if (sec < 3600) {
    return Math.floor(sec / 60) + "m" + String(Math.round(sec % 60)).padStart(2, "0") + "s";
  }
  return Math.floor(sec / 3600) + "h" + String(Math.floor((sec % 3600) / 60)).padStart(2, "0") + "m";
}

export function fmtUptime(sec) {
  const h = Math.floor(sec / 3600);
  const m = Math.floor((sec % 3600) / 60);
  if (h) return h + " 小时 " + m + " 分";
  if (m) return m + " 分 " + Math.floor(sec % 60) + " 秒";
  return Math.floor(sec) + " 秒";
}

/** kbps → 4.5 Mbps / 820 kbps */
export function fmtRate(kbps) {
  if (kbps == null) return "—";
  if (kbps >= 1000) return (kbps / 1000).toFixed(1) + " Mbps";
  return Math.round(kbps) + " kbps";
}

export function fmtNum(v) {
  if (v == null) return "—";
  const n = Math.round(v * 10) / 10;
  return Number.isInteger(n) ? String(n) : n.toFixed(1);
}
