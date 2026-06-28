import React, { useEffect, useMemo, useRef, useState } from "react";
import ForceGraph2D from "react-force-graph-2d";
import type { GraphData, GraphNode, GraphEdge } from "../types";

// react-force-graph-2d 内部使用的节点类型（由 vis 格式适配而来）
interface FGNode {
  id: string;
  color: string;
  val: number;
  name: string;
  title: string;
  shape: "dot" | "diamond";
  x?: number;
  y?: number;
}

// react-force-graph-2d 内部使用的边类型；source/target 在引擎处理后会被解析为节点对象
interface FGLink {
  source: string | FGNode;
  target: string | FGNode;
  color: string;
  width: number;
  dashed: boolean;
  directed: boolean;
  title: string;
}

// 库的 ref 命令式方法类型不全，定义最小接口用于边界处理
interface ForceGraphHandle {
  d3Force: (name: string) => { strength: (n: number) => unknown } | undefined;
  d3ReheatSimulation: () => void;
  zoomToFit: (ms?: number, pad?: number) => void;
}

// 图例：节点类型 → 颜色
const LEGEND = [
  { symbol: "◇", label: "种子", color: "#4a90d9" },
  { symbol: "◆", label: "归纳", color: "#9b59b6" },
  { symbol: "⚡", label: "矛盾", color: "#e74c3c" },
  { symbol: "〰", label: "张力", color: "#e67e22" },
  { symbol: "◎", label: "目标", color: "#27ae60" },
  { symbol: "·", label: "事件", color: "#95a5a6" },
] as const;

// 图例：边类型 → 颜色 + 样式（dashed=虚线，arrow=有向箭头）
const EDGE_LEGEND = [
  { label: "支撑 supports", color: "#2ecc71", dashed: false, arrow: true },
  { label: "因果 causes", color: "#3498db", dashed: false, arrow: true },
  { label: "矛盾 contradicts", color: "#e74c3c", dashed: true, arrow: false },
  { label: "抽象 generalizes", color: "#7f8c8d", dashed: false, arrow: true },
  { label: "驱动 motivates", color: "#9b59b6", dashed: false, arrow: true },
] as const;

// Obsidian 风格力导向认知图谱
export default function CognitiveGraph({ data }: { data: GraphData }) {
  // 适配 vis 数据 → react-force-graph-2d 数据
  const adapted = useMemo(() => {
    const nodes: FGNode[] = data.nodes.map((n: GraphNode) => ({
      id: n.id,
      color: n.color,
      val: n.value,
      name: n.label,
      title: n.title,
      shape: n.shape,
    }));
    const links: FGLink[] = data.edges.map((e: GraphEdge) => ({
      source: e.from,
      target: e.to,
      color: e.color.color,
      width: e.width,
      dashed: e.dashes,
      directed: e.arrows === "to",
      title: e.title,
    }));
    return { nodes, links };
  }, [data]);

  const fgRef = useRef<ForceGraphHandle | null>(null);
  const wrapRef = useRef<HTMLDivElement>(null);
  const [size, setSize] = useState<{ width: number; height: number }>({
    width: 800,
    height: 600,
  });
  const [hovered, setHovered] = useState<FGNode | null>(null);
  const [mouse, setMouse] = useState<{ x: number; y: number }>({ x: 0, y: 0 });

  // 测量容器尺寸以撑满父级
  useEffect(() => {
    const el = wrapRef.current;
    if (!el) return;
    const update = (): void =>
      setSize({ width: el.clientWidth, height: el.clientHeight });
    update();
    const ro = new ResizeObserver(update);
    ro.observe(el);
    return () => ro.disconnect();
  }, []);

  // 调整排斥力，营造 Obsidian 风格的舒朗布局
  useEffect(() => {
    fgRef.current?.d3Force("charge")?.strength(-120);
  }, []);

  // data 变化后（sleep 整合 / 新记忆长入）重新加热布局并适配视图，
  // 否则 cooldownTicks 用尽后 simulation 停止，新节点不参与布局也不重绘。
  useEffect(() => {
    const fg = fgRef.current;
    if (!fg) return;
    fg.d3ReheatSimulation();
    // 稍延迟让布局收敛后再 fit，避免抖动
    const t = setTimeout(() => fg.zoomToFit(300, 40), 350);
    return () => clearTimeout(t);
  }, [adapted]);

  // 自绘节点：dot 实心圆 / diamond 菱形 + 标签
  const drawNode = (
    node: FGNode,
    ctx: CanvasRenderingContext2D,
    globalScale: number,
  ): void => {
    const { x, y, color, val, shape, name } = node;
    if (x == null || y == null) return;
    const r = Math.sqrt(val) * 2;

    if (shape === "diamond") {
      // 目标节点：菱形 + 深色描边
      ctx.beginPath();
      ctx.moveTo(x, y - r);
      ctx.lineTo(x + r, y);
      ctx.lineTo(x, y + r);
      ctx.lineTo(x - r, y);
      ctx.closePath();
      ctx.fillStyle = color;
      ctx.fill();
      ctx.strokeStyle = "rgba(0,0,0,0.65)";
      ctx.lineWidth = 1.5;
      ctx.stroke();
    } else {
      // 普通节点：实心圆
      ctx.beginPath();
      ctx.arc(x, y, r, 0, Math.PI * 2);
      ctx.fillStyle = color;
      ctx.fill();
    }

    // 标签：居中下方，12px 白色（按缩放反算保持视觉像素恒定）
    const fontSize = 12 / globalScale;
    ctx.font = `${fontSize}px sans-serif`;
    ctx.textAlign = "center";
    ctx.textBaseline = "top";
    ctx.fillStyle = "#ffffff";
    ctx.fillText(name, x, y + r + 2 / globalScale);
  };

  // 自绘边：线 + 虚线 + 有向箭头
  const drawLink = (link: FGLink, ctx: CanvasRenderingContext2D): void => {
    const source = typeof link.source === "string" ? null : link.source;
    const target = typeof link.target === "string" ? null : link.target;
    if (!source || !target) return;
    if (
      source.x == null ||
      source.y == null ||
      target.x == null ||
      target.y == null
    ) {
      return;
    }

    ctx.strokeStyle = link.color;
    ctx.lineWidth = link.width;
    ctx.setLineDash(link.dashed ? [4, 3] : []);
    ctx.beginPath();
    ctx.moveTo(source.x, source.y);
    ctx.lineTo(target.x, target.y);
    ctx.stroke();
    ctx.setLineDash([]);

    // 有向边：在终点节点边缘绘制小三角箭头
    if (link.directed) {
      const dx = target.x - source.x;
      const dy = target.y - source.y;
      const len = Math.sqrt(dx * dx + dy * dy);
      if (len === 0) return;
      const ux = dx / len;
      const uy = dy / len;
      const tr = Math.sqrt(target.val) * 2;
      const tipX = target.x - ux * (tr + 2);
      const tipY = target.y - uy * (tr + 2);
      const s = 6;
      const px = -uy;
      const py = ux;
      ctx.beginPath();
      ctx.moveTo(tipX, tipY);
      ctx.lineTo(tipX - ux * s + px * s * 0.5, tipY - uy * s + py * s * 0.5);
      ctx.lineTo(tipX - ux * s - px * s * 0.5, tipY - uy * s - py * s * 0.5);
      ctx.closePath();
      ctx.fillStyle = link.color;
      ctx.fill();
    }
  };

  // 容器内鼠标位置（tooltip 跟随）
  const handleMouseMove = (e: React.MouseEvent<HTMLDivElement>): void => {
    const el = wrapRef.current;
    if (!el) return;
    const rect = el.getBoundingClientRect();
    setMouse({ x: e.clientX - rect.left, y: e.clientY - rect.top });
  };

  return (
    <div className="graph-tab">
      <div
        ref={wrapRef}
        className="graph-canvas"
        style={{ position: "relative" }}
        onMouseMove={handleMouseMove}
      >
        {/* react-force-graph-2d 的 ref 命令式方法类型不全，按约定在此用 as any */}
        <ForceGraph2D
          ref={fgRef as any}
          graphData={adapted}
          width={size.width}
          height={size.height}
          nodeRelSize={6}
          nodeCanvasObject={(node, ctx, globalScale) =>
            drawNode(node as unknown as FGNode, ctx, globalScale)
          }
          linkCanvasObject={(link, ctx) =>
            drawLink(link as unknown as FGLink, ctx)
          }
          onNodeHover={(node) =>
            setHovered(node as unknown as FGNode | null)
          }
          d3VelocityDecay={0.3}
          cooldownTicks={100}
        />

        {/* 悬停 tooltip：渲染节点 title（已是 HTML）；display:block 覆盖 CSS 默认 display:none */}
        {hovered && hovered.title ? (
          <div
            className="graph-tooltip"
            style={{
              display: "block",
              left: mouse.x + 12,
              top: mouse.y + 12,
            }}
            dangerouslySetInnerHTML={{ __html: hovered.title }}
          />
        ) : null}
      </div>

      {/* 图例 */}
      <div className="graph-legend">
        <div className="legend-section">节点</div>
        {LEGEND.map((item) => (
          <div key={item.label}>
            <span className="dot" style={{ background: item.color }} />
            {item.symbol}
            {item.label}
          </div>
        ))}
        <div className="legend-section">边</div>
        {EDGE_LEGEND.map((item) => (
          <div key={item.label} className="edge-legend">
            <span
              className="line"
              style={{
                borderTopColor: item.color,
                borderTopStyle: item.dashed ? "dashed" : "solid",
              }}
            >
              {item.arrow && <span className="arrow" style={{ color: item.color }}>▶</span>}
            </span>
            {item.label}
          </div>
        ))}
      </div>
    </div>
  );
}
