import { useCallback, useRef, useState } from "react";
import {
  createNpc as apiCreateNpc,
  streamPerceive,
  sleepNpc,
  getDump,
  getGraph,
  getBeliefs,
} from "../api";
import type {
  NpcStatus,
  ChatMessage,
  GraphData,
  Belief,
  Prelude,
  DoneEvent,
} from "../types";

let _idSeq = 0;
const newId = () => `${Date.now()}-${++_idSeq}`;

export interface NpcState {
  name: string | null;
  status: NpcStatus | null;
  messages: ChatMessage[];
  graph: GraphData;
  beliefs: Belief[];
  prelude: Prelude | null;
  loading: boolean;
  streaming: boolean;
  error: string | null;
}

export function useNpc() {
  const [state, setState] = useState<NpcState>({
    name: null,
    status: null,
    messages: [],
    graph: { nodes: [], edges: [] },
    beliefs: [],
    prelude: null,
    loading: false,
    streaming: false,
    error: null,
  });
  const abortRef = useRef<AbortController | null>(null);

  const patch = (p: Partial<NpcState>) => setState((s) => ({ ...s, ...p }));

  const createNpc = useCallback(async (req: Parameters<typeof apiCreateNpc>[0]) => {
    setState((s) => ({ ...s, loading: true, error: null }));
    try {
      const st = await apiCreateNpc(req);
      const graph = await getGraph(st.name);
      const beliefs = await getBeliefs(st.name);
      setState((s) => ({
        ...s,
        loading: false,
        name: st.name,
        status: st,
        messages: [],
        graph,
        beliefs,
        prelude: null,
        error: null,
      }));
    } catch (e) {
      setState((s) => ({ ...s, loading: false, error: String(e) }));
    }
  }, []);

  /** 载入已有角色卡（resume 模式） */
  const loadSave = useCallback(
    (name: string) => createNpc({ mode: "resume", name }),
    [createNpc]
  );

  const refreshGraph = useCallback(async (name: string) => {
    try {
      const g = await getGraph(name);
      const b = await getBeliefs(name);
      patch({ graph: g, beliefs: b });
    } catch {
      /* ignore */
    }
  }, []);

  const send = useCallback(
    (scene: string) => {
      if (!state.name) return;
      const name = state.name;
      // 用户消息
      const userMsg: ChatMessage = { id: newId(), role: "user", content: scene };
      // 助手占位（流式）
      const asstId = newId();
      const asstMsg: ChatMessage = {
        id: asstId,
        role: "assistant",
        content: "",
        streaming: true,
      };
      setState((s) => ({
        ...s,
        streaming: true,
        error: null,
        messages: [...s.messages, userMsg, asstMsg],
      }));

      abortRef.current = streamPerceive(name, scene, {
        onContext: (p: Prelude) => patch({ prelude: p }),
        onToken: (delta: string) => {
          setState((s) => ({
            ...s,
            messages: s.messages.map((m) =>
              m.id === asstId ? { ...m, content: m.content + delta } : m
            ),
          }));
        },
        onSleeping: () => {
          setState((s) => ({
            ...s,
            messages: [
              ...s.messages,
              {
                id: newId(),
                role: "assistant",
                content: "（NPC 进入睡眠整合…）",
              },
            ],
          }));
        },
        onDone: (done: DoneEvent) => {
          setState((s) => ({
            ...s,
            streaming: false,
            status: {
              name: s.name!,
              fragment: done.fragment,
              edge: done.edge,
              round_count: done.round_count,
              sleep_every: done.sleep_every,
            },
            prelude: done,
            messages: s.messages.map((m) =>
              m.id === asstId
                ? {
                    ...m,
                    streaming: false,
                    content: done.response.dialogue || m.content,
                    inner: done.response.inner_conflict || "",
                    error: !!done.response.error,
                  }
                : m
            ),
          }));
          refreshGraph(name);
        },
        onError: (msg: string) => {
          setState((s) => ({
            ...s,
            streaming: false,
            messages: s.messages.map((m) =>
              m.id === asstId
                ? { ...m, streaming: false, content: `⚠️ ${msg}`, error: true }
                : m
            ),
          }));
        },
      });
    },
    [state.name, refreshGraph]
  );

  const doSleep = useCallback(async () => {
    if (!state.name) return;
    patch({ streaming: true });
    try {
      const st = await sleepNpc(state.name);
      patch({ status: st, streaming: false });
      await refreshGraph(state.name);
    } catch (e) {
      patch({ streaming: false, error: String(e) });
    }
  }, [state.name, refreshGraph]);

  const doDump = useCallback(async () => {
    if (!state.name) return;
    try {
      const text = await getDump(state.name);
      setState((s) => ({
        ...s,
        messages: [
          ...s.messages,
          { id: newId(), role: "user", content: "/dump" },
          { id: newId(), role: "assistant", content: "```\n" + text + "\n```" },
        ],
      }));
    } catch (e) {
      patch({ error: String(e) });
    }
  }, [state.name]);

  const reset = useCallback(() => {
    abortRef.current?.abort();
    setState({
      name: null,
      status: null,
      messages: [],
      graph: { nodes: [], edges: [] },
      beliefs: [],
      prelude: null,
      loading: false,
      streaming: false,
      error: null,
    });
  }, []);

  return { state, createNpc, loadSave, send, doSleep, doDump, reset };
}
