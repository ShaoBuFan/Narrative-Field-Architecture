import type {
  Template,
  NpcStatus,
  GraphData,
  Belief,
  Prelude,
  DoneEvent,
  CreateNpcReq,
  SaveCard,
} from "./types";

const BASE = "";

async function jsonOrThrow<T>(r: Response): Promise<T> {
  if (!r.ok) {
    let detail = r.statusText;
    try {
      detail = (await r.json()).detail ?? detail;
    } catch {
      /* ignore */
    }
    throw new Error(detail);
  }
  return r.json() as Promise<T>;
}

export async function getTemplates(): Promise<Template[]> {
  return jsonOrThrow(await fetch(`${BASE}/api/templates`));
}

export async function createNpc(req: CreateNpcReq): Promise<NpcStatus> {
  return jsonOrThrow(
    await fetch(`${BASE}/api/npc`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(req),
    })
  );
}

export async function getNpcStatus(name: string): Promise<NpcStatus> {
  return jsonOrThrow(await fetch(`${BASE}/api/npc/${encodeURIComponent(name)}`));
}

export async function unloadNpc(name: string): Promise<void> {
  await fetch(`${BASE}/api/npc/${encodeURIComponent(name)}`, { method: "DELETE" });
}

export async function getGraph(name: string): Promise<GraphData> {
  return jsonOrThrow(await fetch(`${BASE}/api/npc/${encodeURIComponent(name)}/graph`));
}

export async function getBeliefs(name: string): Promise<Belief[]> {
  return jsonOrThrow(await fetch(`${BASE}/api/npc/${encodeURIComponent(name)}/beliefs`));
}

export async function getDump(name: string): Promise<string> {
  const r = await fetch(`${BASE}/api/npc/${encodeURIComponent(name)}/dump`);
  const d = await jsonOrThrow<{ text: string }>(r);
  return d.text;
}

export async function sleepNpc(name: string): Promise<NpcStatus> {
  return jsonOrThrow(
    await fetch(`${BASE}/api/npc/${encodeURIComponent(name)}/sleep`, { method: "POST" })
  );
}

/** SSE 流式感知回调 */
export interface StreamCallbacks {
  onContext?: (prelude: Prelude) => void;
  onToken?: (delta: string) => void;
  onSleeping?: () => void;
  onDone?: (done: DoneEvent) => void;
  onError?: (msg: string) => void;
}

/**
 * 用 fetch + ReadableStream 消费 SSE（EventSource 不支持自定义 header 且仅 GET，
 * 这里用 GET 也可，但 fetch 流式更可控）。返回一个可 abort 的控制器。
 */
export function streamPerceive(name: string, scene: string, cb: StreamCallbacks) {
  const ctrl = new AbortController();
  const url = `${BASE}/api/npc/${encodeURIComponent(name)}/perceive/stream?scene=${encodeURIComponent(scene)}`;

  (async () => {
    try {
      const r = await fetch(url, { signal: ctrl.signal });
      if (!r.ok || !r.body) {
        cb.onError?.(`HTTP ${r.status}`);
        return;
      }
      const reader = r.body.getReader();
      const dec = new TextDecoder();
      let buf = "";
      for (;;) {
        const { done, value } = await reader.read();
        if (done) break;
        buf += dec.decode(value, { stream: true });
        let sep: number;
        while ((sep = buf.indexOf("\n\n")) >= 0) {
          const msg = buf.slice(0, sep);
          buf = buf.slice(sep + 2);
          let event = "message";
          const dataLines: string[] = [];
          for (const ln of msg.split("\n")) {
            if (ln.startsWith("event: ")) event = ln.slice(7);
            else if (ln.startsWith("data: ")) dataLines.push(ln.slice(6));
          }
          const data = dataLines.join("\n");
          handle(event, data, cb);
        }
      }
    } catch (e) {
      if (!ctrl.signal.aborted) cb.onError?.(String(e));
    }
  })();

  return ctrl;
}

function handle(event: string, data: string, cb: StreamCallbacks) {
  try {
    if (event === "token") {
      cb.onToken?.(data);
    } else if (event === "context") {
      cb.onContext?.(JSON.parse(data));
    } else if (event === "done") {
      cb.onDone?.(JSON.parse(data));
    } else if (event === "sleeping") {
      cb.onSleeping?.();
    } else if (event === "error") {
      cb.onError?.(JSON.parse(data).error ?? data);
    }
  } catch {
    /* ignore parse errors */
  }
}

// ── 存档：角色卡 ──

export async function getSaves(): Promise<SaveCard[]> {
  const r = await fetch(`${BASE}/api/saves`);
  return jsonOrThrow(r);
}

export async function deleteSave(name: string): Promise<void> {
  await fetch(`${BASE}/api/saves/${encodeURIComponent(name)}`, { method: "DELETE" });
}

export function exportSaveUrl(name: string): string {
  return `${BASE}/api/saves/${encodeURIComponent(name)}/export`;
}

export async function importSave(file: File): Promise<{ name: string }> {
  const form = new FormData();
  form.append("file", file);
  const r = await fetch(`${BASE}/api/saves/import`, { method: "POST", body: form });
  return jsonOrThrow(r);
}
