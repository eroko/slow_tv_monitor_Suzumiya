import { useEffect, useState } from "react";
import {
  App as AntApp,
  Button,
  Form,
  Input,
  Modal,
  Popconfirm,
  Table,
  Typography,
} from "antd";
import { DeleteOutlined, PlusOutlined } from "@ant-design/icons";

export default function ConfigModal({ open, onClose }) {
  const { message } = AntApp.useApp();
  const [data, setData] = useState({ streams: [], max: 12, saved: false, path: "" });
  const [loading, setLoading] = useState(false);
  const [saving, setSaving] = useState(false);
  const [form] = Form.useForm();

  const load = async () => {
    setLoading(true);
    try {
      const res = await fetch("/api/config", { cache: "no-store" });
      if (!res.ok) throw new Error("HTTP " + res.status);
      setData(await res.json());
    } catch (err) {
      message.error("读取配置失败：" + err.message);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    if (open) load();
  }, [open]);

  const onAdd = async (values) => {
    setSaving(true);
    try {
      const res = await fetch("/api/streams", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(values),
      });
      const body = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(body.error || "添加失败");
      message.success("已添加「" + values.name + "」");
      if (body.warning) message.warning(body.warning, 6);
      form.resetFields();
      await load();
    } catch (err) {
      message.error(err.message);
    } finally {
      setSaving(false);
    }
  };

  const onRemove = async (name) => {
    try {
      const res = await fetch("/api/streams?name=" + encodeURIComponent(name), { method: "DELETE" });
      const body = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(body.error || "删除失败");
      message.success("已移除「" + name + "」");
      await load();
    } catch (err) {
      message.error(err.message);
    }
  };

  const full = data.streams.length >= data.max;

  const columns = [
    { title: "名称", dataIndex: "name", width: 170, ellipsis: true },
    { title: "流地址", dataIndex: "url", ellipsis: true, render: (v) => <span className="mono">{v}</span> },
    {
      title: "",
      dataIndex: "op",
      width: 64,
      align: "right",
      render: (_, r) => (
        <Popconfirm
          title="移除这一路监控？"
          okText="移除"
          cancelText="取消"
          okButtonProps={{ danger: true }}
          onConfirm={() => onRemove(r.name)}
        >
          <Button size="small" danger type="text" icon={<DeleteOutlined />} />
        </Popconfirm>
      ),
    },
  ];

  return (
    <Modal
      open={open}
      onCancel={onClose}
      footer={null}
      width={760}
      title="监控源配置"
      className="config-modal"
    >
      <Typography.Paragraph type="secondary" style={{ marginBottom: 12 }}>
        改动立即生效，并写回 <code>{data.path || "config.json"}</code>，重启后依然保留。
        {!data.saved && <span style={{ color: "#fbbf24" }}> 当前进程不是用配置文件启动的，修改无法保存。</span>}
      </Typography.Paragraph>

      <Table
        columns={columns}
        dataSource={data.streams.map((s, i) => ({ ...s, key: s.name + i }))}
        size="small"
        loading={loading}
        pagination={false}
        scroll={{ y: 320 }}
        locale={{ emptyText: "还没有配置任何流" }}
      />

      <Form form={form} layout="inline" onFinish={onAdd} style={{ marginTop: 16 }} disabled={full || !data.saved}>
        <Form.Item
          name="name"
          rules={[{ required: true, message: "请填写名称" }, { max: 24, message: "不超过 24 个字" }]}
        >
          <Input placeholder="名称，如 东门机位" style={{ width: 170 }} />
        </Form.Item>
        <Form.Item
          name="url"
          rules={[
            { required: true, message: "请填写流地址" },
            { pattern: /^(https?|rtmp|rtsp):\/\//i, message: "地址需以 http/https/rtmp/rtsp 开头" },
          ]}
        >
          <Input placeholder="m3u8 / flv / rtmp 地址" style={{ width: 380 }} />
        </Form.Item>
        <Form.Item>
          <Button type="primary" htmlType="submit" icon={<PlusOutlined />} loading={saving} disabled={full}>
            添加
          </Button>
        </Form.Item>
      </Form>

      {full && (
        <Typography.Text type="warning">
          已达到 {data.max} 路上限，请先移除一路再添加。
        </Typography.Text>
      )}
    </Modal>
  );
}
