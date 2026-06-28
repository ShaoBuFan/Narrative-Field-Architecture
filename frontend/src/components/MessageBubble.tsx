import ReactMarkdown from "react-markdown";
import type { ChatMessage } from "../types";

/**
 * 单条对话气泡组件
 * - 正常内容用 react-markdown 渲染
 * - streaming（打字中）时直接渲染纯文本，避免 markdown 半截解析闪烁
 * - inner 非空时显示内心独白
 * - error 气泡红色边框由 CSS 处理
 */
export default function MessageBubble({ msg }: { msg: ChatMessage }) {
  return (
    <div
      className={`msg ${msg.role}${msg.streaming ? " streaming" : ""}${
        msg.error ? " error" : ""
      }`}
    >
      <div className="msg-bubble">
        {/* streaming 时用纯文本，结束后用 markdown 解析 */}
        {msg.streaming ? (
          msg.content
        ) : (
          <ReactMarkdown>{msg.content}</ReactMarkdown>
        )}
      </div>
      {/* 内心独白（若有） */}
      {msg.inner ? <div className="msg-inner">💭 {msg.inner}</div> : null}
    </div>
  );
}
