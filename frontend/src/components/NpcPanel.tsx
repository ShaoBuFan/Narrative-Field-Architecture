// frontend/src/components/NpcPanel.tsx
// NPC 新建表单（角色卡首页的"新建"入口）
import { useState, type FormEvent } from "react";
import type { CreateNpcReq } from "../types";

const TEMPLATES = ["老板娘", "守卫", "商人"] as const;

export default function NpcPanel({
  onCreate,
  loading,
  onCancel,
}: {
  onCreate: (req: CreateNpcReq) => void;
  loading: boolean;
  onCancel?: () => void;
}) {
  const [template, setTemplate] = useState<string>(TEMPLATES[0]);
  const [name, setName] = useState<string>("");
  const [background, setBackground] = useState<string>("");
  const [memories, setMemories] = useState<string>("");
  const [goals, setGoals] = useState<string>("");

  function parseMemories(text: string): string[] | undefined {
    const list = text.split("\n").map((s) => s.trim()).filter((s) => s.length > 0);
    return list.length > 0 ? list : undefined;
  }

  function parseGoals(text: string): [string, string][] | undefined {
    const list: [string, string][] = [];
    for (const raw of text.split("\n")) {
      const line = raw.trim();
      if (!line) continue;
      const idx = line.indexOf("|");
      if (idx === -1) continue;
      const content = line.slice(0, idx).trim();
      const dir = line.slice(idx + 1).trim();
      if (!content) continue;
      if (dir !== "pursue" && dir !== "avoid") continue;
      list.push([content, dir]);
    }
    return list.length > 0 ? list : undefined;
  }

  function handleSubmit(e: FormEvent<HTMLFormElement>): void {
    e.preventDefault();
    const trimmedName = name.trim();
    if (!trimmedName) return;
    onCreate({
      mode: "new",
      name: trimmedName,
      template,
      background: background.trim() || undefined,
      memories: parseMemories(memories),
      goals: parseGoals(goals),
    });
  }

  return (
    <form className="npc-panel npc-panel-create" onSubmit={handleSubmit}>
      <div className="npc-panel-head">
        <h3>新建 NPC</h3>
        {onCancel && (
          <button type="button" className="btn-ghost" onClick={onCancel}>
            返回
          </button>
        )}
      </div>

      <label>模板</label>
      <select value={template} onChange={(e) => setTemplate(e.target.value)}>
        {TEMPLATES.map((t) => (
          <option key={t} value={t}>{t}</option>
        ))}
      </select>

      <label>名字 *</label>
      <input
        type="text"
        value={name}
        onChange={(e) => setName(e.target.value)}
        placeholder="必填（恢复时需一致）"
        required
      />

      <label>背景</label>
      <input
        type="text"
        value={background}
        onChange={(e) => setBackground(e.target.value)}
        placeholder="可选，例如：边境酒馆的老板娘"
      />

      <label>初始记忆（每行一条，留空用模板默认）</label>
      <textarea
        value={memories}
        onChange={(e) => setMemories(e.target.value)}
        placeholder={"每行一条，例如：\n曾在边境目睹一场屠杀\n收留过一个受伤的旅人"}
        rows={3}
      />

      <label>目标（每行 "内容|pursue" 或 "内容|avoid"，留空用模板默认）</label>
      <textarea
        value={goals}
        onChange={(e) => setGoals(e.target.value)}
        placeholder={'例如：\n守护酒馆|pursue\n不再轻信陌生人|avoid'}
        rows={3}
      />

      <button type="submit" disabled={loading}>
        {loading ? "加载中…" : "创建"}
      </button>
    </form>
  );
}
