import { Descriptions, Tag } from "antd";
import { fmtNum, fmtUptime } from "../utils";

export default function InfoPanel({ uptime, cfg, webhook }) {
  return (
    <aside className="panel info-panel">
      <div className="panel-head">
        <h3>运行概览</h3>
      </div>
      <Descriptions
        column={2}
        size="small"
        colon={false}
        className="info-desc"
        items={[
          { key: "uptime", label: "运行时长", children: fmtUptime(uptime) },
          { key: "refresh", label: "数据刷新", children: "2 秒" },
          { key: "fps", label: "采集频率", children: fmtNum(cfg.sample_fps) + " 帧/秒" },
          {
            key: "webhook",
            label: "告警通道",
            children: webhook ? (
              <Tag bordered={false} color="success">已启用</Tag>
            ) : (
              <Tag bordered={false} color="warning">未配置</Tag>
            ),
          },
          {
            key: "threshold",
            label: "判定阈值",
            span: 2,
            children:
              "断流 " + fmtNum(cfg.stall_timeout) + "s · 黑屏 " +
              fmtNum(cfg.black_min_duration) + "s · 切片停滞 " +
              fmtNum(cfg.hls_stall_timeout) + "s",
          },
        ]}
      />
    </aside>
  );
}
