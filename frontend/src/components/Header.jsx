import { Badge, Button, Segmented, Tooltip } from "antd";
import {
  FullscreenOutlined,
  FullscreenExitOutlined,
  SettingOutlined,
} from "@ant-design/icons";

const VIEWS = [
  { label: "流监控", value: "streams" },
  { label: "页面监控", value: "pages" },
];

export default function Header({
  streams, counts, connected, clock, date, fullscreen, onToggleFullscreen, onOpenConfig,
  view, onViewChange,
}) {
  return (
    <header className="hud">
      <div className="brand">
        <span className="beacon" />
        <div>
          <h1>
            慢直播<em>·</em>播出监控
          </h1>
          <div className="sub">slow tv monitoring center</div>
        </div>
      </div>

      <div className="kpis">
        <div className="kpi">
          <b>{streams.length}</b>
          <span>总路数</span>
        </div>
        <div className="kpi ok">
          <b>{counts.ok || 0}</b>
          <span>正常</span>
        </div>
        <div className="kpi bad">
          <b>{counts.down || 0}</b>
          <span>断流</span>
        </div>
        <div className="kpi warn">
          <b>{counts.black || 0}</b>
          <span>黑屏</span>
        </div>
      </div>

      <Segmented
        size="small"
        className="view-switch"
        options={VIEWS}
        value={view}
        onChange={onViewChange}
      />

      <div className="hud-right">
        <Badge
          status={connected ? "success" : "error"}
          text={connected ? "数据链路正常" : "连接中断"}
          className="link-badge"
        />
        <div className="clock">
          <b>{clock}</b>
          <span>{date}</span>
        </div>
        <Tooltip title="添加或移除监控源">
          <Button size="small" icon={<SettingOutlined />} onClick={onOpenConfig}>
            配置
          </Button>
        </Tooltip>
        <Button
          size="small"
          icon={fullscreen ? <FullscreenExitOutlined /> : <FullscreenOutlined />}
          onClick={onToggleFullscreen}
        >
          {fullscreen ? "退出全屏" : "全屏"}
        </Button>
      </div>
    </header>
  );
}
