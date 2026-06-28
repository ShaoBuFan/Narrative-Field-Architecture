import { useEffect, useState } from "react";
import { useNpc } from "./hooks/useNpc";
import NpcPanel from "./components/NpcPanel";
import ChatPanel from "./components/ChatPanel";
import CognitionPanel from "./components/CognitionPanel";
import CognitiveGraph from "./components/CognitiveGraph";
import SaveSelect from "./components/SaveSelect";
import type { CreateNpcReq } from "./types";

type View = "home" | "create" | "chat";

export default function App() {
  const { state, createNpc, loadSave, send, doSleep, doDump } = useNpc();
  const [view, setView] = useState<View>("home");
  const [tab, setTab] = useState<"chat" | "graph">("chat");

  // 创建/载入 NPC 成功后切到对话视图
  useEffect(() => {
    if (state.name && state.status) setView("chat");
  }, [state.name, state.status]);

  const handleCreate = (req: CreateNpcReq) => {
    createNpc(req);
  };

  const handleLoad = (name: string) => {
    loadSave(name);
  };

  const backHome = () => {
    setView("home");
  };

  return (
    <>
      <div className="app-header">
        <span onClick={backHome} style={{ cursor: "pointer" }}>AiNPC 叙事场</span>
        {view === "chat" && state.status && (
          <span className="sub">
            {state.status.name} · Fragment={state.status.fragment} · Edge={state.status.edge} ·
            第 {state.status.round_count}/{state.status.sleep_every} 轮
          </span>
        )}
      </div>
      <div className="app-body">
        {view === "home" && (
          <SaveSelect onLoad={handleLoad} onCreate={() => setView("create")} />
        )}

        {view === "create" && (
          <div className="create-view">
            <NpcPanel
              onCreate={handleCreate}
              loading={state.loading}
              onCancel={backHome}
            />
          </div>
        )}

        {view === "chat" && state.name && (
          <div className="main">
            <div className="tabs">
              <div className={`tab${tab === "chat" ? " active" : ""}`} onClick={() => setTab("chat")}>
                对话
              </div>
              <div className={`tab${tab === "graph" ? " active" : ""}`} onClick={() => setTab("graph")}>
                认知图谱
              </div>
            </div>
            <div className="tab-content">
              {tab === "chat" ? (
                <>
                  <ChatPanel
                    messages={state.messages}
                    streaming={state.streaming}
                    npcName={state.name}
                    onSend={send}
                    onSleep={doSleep}
                    onDump={doDump}
                  />
                  <CognitionPanel prelude={state.prelude} beliefs={state.beliefs} />
                </>
              ) : (
                <CognitiveGraph data={state.graph} />
              )}
            </div>
          </div>
        )}
      </div>
    </>
  );
}
