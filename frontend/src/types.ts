// 后端契约类型（与 narrative_field_8/server.py + coggraph.py 对齐）

export interface Template {
  label: string;
  description: string;
}

export interface CreateNpcReq {
  mode: "new" | "resume";
  template?: string;
  name: string;
  background?: string;
  memories?: string[];
  goals?: [string, string][];
  db_path?: string;
}

/** 角色卡（GET /api/saves 返回） */
export interface SaveCard {
  name: string;
  slug: string;
  template: string;
  background: string;
  created_at: number;
  fragment: number;
  edge: number;
  goal_count: number;
}

export interface NpcStatus {
  name: string;
  fragment: number;
  edge: number;
  archive?: number;
  round_count: number;
  sleep_every: number;
  warning?: boolean;
}

export interface NpcResponse {
  attitude?: string;
  emotion?: string;
  goal?: string;
  action?: string;
  dialogue?: string;
  inner_conflict?: string;
  error?: string;
}

export interface ActivatedItem {
  c: string;
  att: number;
}

/** SSE context/done 事件的认知前奏字段 */
export interface Prelude {
  context: string;
  seed_count: number;
  expanded_count: number;
  has_conflict: boolean;
  reinforced_conflicts: number;
  top_activated: ActivatedItem[];
}

/** done 事件 = Prelude + 完成字段 */
export interface DoneEvent extends Prelude {
  response: NpcResponse;
  fragment: number;
  edge: number;
  round_count: number;
  sleep_every: number;
  slept: boolean;
}

/** 图谱节点/边（后端 build_graph_data 返回的 vis-network shape） */
export interface GraphNode {
  id: string;
  label: string;
  title: string;
  shape: "dot" | "diamond";
  color: string;
  value: number;
  borderWidth?: number;
}

export interface GraphEdge {
  id: string;
  from: string;
  to: string;
  color: { color: string; opacity: number };
  width: number;
  arrows: "to" | "";
  dashes: boolean;
  title: string;
}

export interface GraphData {
  nodes: GraphNode[];
  edges: GraphEdge[];
}

export interface Belief {
  id: string;
  content: string;
  type: string;
  strength: number;
}

export type ChatRole = "user" | "assistant";

export interface ChatMessage {
  id: string;
  role: ChatRole;
  content: string;
  inner?: string; // 内心独白（assistant）
  streaming?: boolean; // 正在流式接收
  error?: boolean;
}
