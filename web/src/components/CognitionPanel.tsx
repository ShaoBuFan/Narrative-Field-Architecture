import type { Belief, Prelude } from "../types";

// 认知状态侧栏：情感基调 / 冲突 / 激活记忆 / 信念强度
export default function CognitionPanel({
  prelude,
  beliefs,
}: {
  prelude: Prelude | null;
  beliefs: Belief[];
}) {
  // prelude 为 null 时各面板使用的占位符
  const placeholder = "—";

  return (
    <div className="cognition">
      {/* 1. 情感基调：context 已是 "tone=+0.42(正向)" 格式字符串 */}
      <div className="panel">
        <div className="tone">{prelude?.context ?? placeholder}</div>
      </div>

      {/* 2. 冲突检测：有冲突时显示强化处数，否则显示无冲突 */}
      <div className="panel">
        {prelude === null ? (
          <div>{placeholder}</div>
        ) : prelude.has_conflict ? (
          <div className="conflict">
            ⚡ 叙事冲突（强化 {prelude.reinforced_conflicts} 处）
          </div>
        ) : (
          <div>无冲突</div>
        )}
      </div>

      {/* 3. 激活记忆：按注意力排序的顶部激活片段 */}
      <div className="panel">
        <h4>激活记忆</h4>
        {prelude === null ? (
          <div>{placeholder}</div>
        ) : prelude.top_activated.length === 0 ? (
          <ul>
            <li>（无）</li>
          </ul>
        ) : (
          <ul>
            {prelude.top_activated.map((a, idx) => (
              <li key={idx}>
                {a.c}
                <span className="att">att {a.att}</span>
              </li>
            ))}
          </ul>
        )}
      </div>

      {/* 4. 信念强度：各信念内容（截断 24 字）与强度值 */}
      <div className="panel">
        <h4>信念强度</h4>
        {prelude === null ? (
          <div>{placeholder}</div>
        ) : beliefs.length === 0 ? (
          <div>（无）</div>
        ) : (
          beliefs.map((b) => (
            <div className="belief" key={b.id}>
              <span>{b.content.slice(0, 24)}</span>
              <span className="str">str {b.strength}</span>
            </div>
          ))
        )}
      </div>
    </div>
  );
}
