import { useState } from "react";
import { App as AntApp, Badge, Button, Popconfirm, Table, Tag, Tooltip } from "antd";
import { DeleteOutlined } from "@ant-design/icons";
import { fmtDur } from "../utils";

const columns = [
  {
    title: "断流时间",
    dataIndex: "ts",
    width: 76,
    render: (v) => (
      <div className="ts" title={v || ""}>
        <b>{(v || "").slice(5, 10)}</b>
        <span>{(v || "").slice(11)}</span>
      </div>
    ),
  },
  { title: "流", dataIndex: "stream", ellipsis: true },
  {
    title: "类型",
    dataIndex: "type",
    width: 50,
    render: (t) => (
      <Tag bordered={false} color={t.includes("黑屏") ? "warning" : "error"}>
        {t}
      </Tag>
    ),
  },
  {
    title: "持续",
    dataIndex: "duration",
    width: 62,
    align: "right",
    render: (v, r) => (
      <span className="mono">{v == null ? "—" : fmtDur(v) + (r.live ? "…" : "")}</span>
    ),
  },
  {
    title: "恢复时间",
    dataIndex: "recover_ts",
    width: 76,
    render: (v, r) =>
      r.recovered && v ? (
        <div className="ts ok" title={v}>
          <b>{v.slice(5, 10)}</b>
          <span>{v.slice(11)}</span>
        </div>
      ) : (
        <span className="mono muted">—</span>
      ),
  },
  {
    title: "状态",
    dataIndex: "status",
    width: 74,
    render: (_, r) => (
      <div className="st">
        {r.recovered ? (
          <Badge status="success" text={<span className="ok-text">已恢复</span>} />
        ) : r.superseded || r.interrupted ? (
          <Badge status="default" text="已中断" />
        ) : (
          <Badge status="error" text="未恢复" />
        )}
        {r.live ? <span className="sub">计时中</span> : null}
      </div>
    ),
  },
];

export default function HistoryPanel({ history, openCount, todayCount, onRefresh }) {
  const { message } = AntApp.useApp();
  const [clearing, setClearing] = useState(false);
  const rows = history.slice(0, 16).map((h, i) => ({ ...h, key: h.ts + "-" + h.stream + "-" + i }));

  const clearAll = async () => {
    setClearing(true);
    try {
      const res = await fetch("/api/history", { method: "DELETE" });
      const body = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(body.error || "清除失败");
      message.success(
        body.kept ? "已清除历史，保留 " + body.kept + " 条进行中的故障" : "报警历史已清除"
      );
      if (onRefresh) onRefresh();
    } catch (err) {
      message.error(err.message);
    } finally {
      setClearing(false);
    }
  };

  return (
    <aside className="panel hist-panel">
      <div className="panel-head">
        <h3>报警历史</h3>
        <span className="cnt">{history.length} 条记录</span>
        <Popconfirm
          title="清除所有报警历史？"
          description="正在故障中的记录会保留"
          okText="清除"
          cancelText="取消"
          okButtonProps={{ danger: true }}
          onConfirm={clearAll}
        >
          <Tooltip title="一键清除报警历史">
            <Button
              size="small"
              type="text"
              danger
              className="hist-clear"
              icon={<DeleteOutlined />}
              loading={clearing}
            >
              清除
            </Button>
          </Tooltip>
        </Popconfirm>
      </div>

      <div className="hist-table">
        <Table
          columns={columns}
          dataSource={rows}
          size="small"
          pagination={false}
          scroll={{ y: 480 }}
          locale={{ emptyText: "暂无报警记录" }}
        />
      </div>

      <div className="panel-foot">
        <div>
          <span>未恢复</span>
          <b className="hot">{openCount}</b>
        </div>
        <div>
          <span>今日报警</span>
          <b>{todayCount}</b>
        </div>
        <div>
          <span>最近报警</span>
          <b className="small">{(history[0] && history[0].ts || "").slice(11) || "—"}</b>
        </div>
      </div>
    </aside>
  );
}
