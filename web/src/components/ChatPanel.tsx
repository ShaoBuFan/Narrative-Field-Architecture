import { useEffect, useRef, useState } from "react";
import type { ChatMessage } from "../types";
import MessageBubble from "./MessageBubble";

interface Props {
  messages: ChatMessage[];
  streaming: boolean;
  npcName: string | null;
  onSend: (scene: string) => void;
  onSleep: () => void;
  onDump: () => void;
}

export default function ChatPanel({ messages, streaming, npcName, onSend, onSleep, onDump }: Props) {
  const [text, setText] = useState("");
  const bottomRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages]);

  const submit = () => {
    const t = text.trim();
    if (!t || streaming) return;
    if (t === "/sleep") {
      onSleep();
    } else if (t === "/dump") {
      onDump();
    } else {
      onSend(t);
    }
    setText("");
  };

  return (
    <div className="chat-tab">
      <div className="chat-messages">
        {messages.length === 0 && (
          <div className="hint" style={{ padding: 16 }}>
            输入玩家行动/台词开始对话。命令：<code>/sleep</code> 手动整合，<code>/dump</code> 查看叙事场。
          </div>
        )}
        {messages.map((m) => (
          <MessageBubble key={m.id} msg={m} />
        ))}
        <div ref={bottomRef} />
      </div>
      <div className="chat-input">
        <input
          value={text}
          onChange={(e) => setText(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter") submit();
          }}
          placeholder={npcName ? `玩家行动/台词（/sleep /dump 可用）` : "请先创建 NPC"}
          disabled={!npcName || streaming}
        />
        <button onClick={submit} disabled={!npcName || streaming}>
          {streaming ? "…" : "发送"}
        </button>
      </div>
    </div>
  );
}
