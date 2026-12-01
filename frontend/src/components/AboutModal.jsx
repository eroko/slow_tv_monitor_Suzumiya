import { useEffect, useState } from "react";
import { Descriptions, Modal, Tag, Typography } from "antd";
import { fmtUptime } from "../utils";

const { Text } = Typography;

export default function AboutModal({ open, onClose, streams, uptime, todayCount }) {
  const [path, setPath] = useState("config.json");

  useEffect(() => {
    if (!open) return;
    fetch("/api/config", { cache: "no-store" })
      .then((r) => (r.ok ? r.json() : null))
      .then((d) => d && d.path && setPath(d.path))
      .catch(() => {});
  }, [open]);

  return (
    <Modal open={open} onCancel={onClose} footer={null} width={700} title="关于" className="about-modal">
      <div className="about-head">
        <div className="mark">ST</div>
        <div>
          <h2>
            慢直播 · 播出监控 <Tag color="cyan">v1.1.1</Tag>
          </h2>
          <p>Slow TV Monitoring Center</p>
        </div>
      </div>

      <div className="about-stats">
        <div>
          <b>{fmtUptime(uptime)}</b>
          <span>本次运行</span>
        </div>
        <div>
          <b>{streams}</b>
          <span>监控路数</span>
        </div>
        <div>
          <b>{todayCount}</b>
          <span>今日报警</span>
        </div>
      </div>

      <Descriptions
        column={2}
        size="small"
        colon={false}
        className="about-desc"
        items={[
          { key: "fe", label: "前端", children: "React 18 · Ant Design 5 · ECharts 5 · Vite 5" },
          { key: "be", label: "后端", children: "Python 3 · ffmpeg · 标准库 HTTP" },
          { key: "cfg", label: "配置文件", children: path },
          { key: "data", label: "数据目录", children: "events.jsonl · snapshots/" },
        ]}
      />

      <h3 className="about-sub">检测能力</h3>
      <ul className="about-list">
        <li>
          <b>断流</b> ffmpeg 无新画面 · m3u8 切片不推进 · 切片时间戳落后 · 进程退出
        </li>
        <li>
          <b>黑屏</b> 逐帧像素判定，持续 N 秒确认，附截图
        </li>
        <li>
          <b>网络</b> 实际码率（切片大小 ÷ 时长）· 切片首包延迟
        </li>
        <li>
          <b>页面</b> 真实 Chrome 打开直播页：是否起播 · 画面是否推进 · 是否黑屏 · 控制台报错
        </li>
        <li>
          <b>告警</b> 去抖确认 · 开始/恢复各一次 · 自动重连 · 企业微信/钉钉/飞书
        </li>
        <li>
          <b>看板</b> 1–12 路自适应布局 · 报警历史 · 监控源在线增删
        </li>
      </ul>

      <Text type="secondary" className="about-foot">
        数据只保存在本机，不上传任何第三方。
      </Text>
    </Modal>
  );
}
