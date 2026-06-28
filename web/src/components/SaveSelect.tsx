import { useEffect, useRef, useState } from "react";
import type { SaveCard } from "../types";
import { getSaves, deleteSave, exportSaveUrl, importSave } from "../api";

interface Props {
  onLoad: (name: string) => void;
  onCreate: () => void;
}

const TPL_COLOR: Record<string, string> = {
  老板娘: "#4a90d9",
  守卫: "#e67e22",
  商人: "#27ae60",
};

export default function SaveSelect({ onLoad, onCreate }: Props) {
  const [saves, setSaves] = useState<SaveCard[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const fileRef = useRef<HTMLInputElement>(null);

  const refresh = () => {
    getSaves()
      .then(setSaves)
      .catch((e) => setError(String(e)));
  };

  useEffect(refresh, []);

  const handleDelete = async (name: string) => {
    if (!confirm(`确定删除角色卡「${name}」？此操作不可恢复。`)) return;
    try {
      await deleteSave(name);
      refresh();
    } catch (e) {
      setError(String(e));
    }
  };

  const handleImport = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const f = e.target.files?.[0];
    if (!f) return;
    try {
      await importSave(f);
      refresh();
    } catch (err) {
      setError(String(err));
    }
    e.target.value = "";
  };

  return (
    <div className="save-select">
      <div className="save-header">
        <h2>角色卡</h2>
        <div className="save-actions">
          <button className="btn-primary" onClick={onCreate}>+ 新建 NPC</button>
          <button className="btn-ghost" onClick={() => fileRef.current?.click()}>
            导入
          </button>
          <input
            ref={fileRef}
            type="file"
            accept=".zip"
            style={{ display: "none" }}
            onChange={handleImport}
          />
          <button className="btn-ghost" onClick={refresh}>刷新</button>
        </div>
      </div>

      {error && <div className="save-error">{error}</div>}

      {saves === null ? (
        <div className="loading">加载中…</div>
      ) : saves.length === 0 ? (
        <div className="save-empty">
          还没有角色卡。点击「+ 新建 NPC」创建第一个，或「导入」一份分享的存档。
        </div>
      ) : (
        <div className="save-grid">
          {saves.map((s) => (
            <div key={s.slug} className="save-card">
              <div
                className="save-card-avatar"
                style={{ background: TPL_COLOR[s.template] || "#7f8c8d" }}
              >
                {s.template ? s.template[0] : "?"}
              </div>
              <div className="save-card-body">
                <div className="save-card-name">{s.name}</div>
                <div className="save-card-meta">
                  {s.template && <span className="tag">{s.template}</span>}
                  {s.fragment >= 0 && <span>碎片 {s.fragment}</span>}
                  {s.edge >= 0 && <span>边 {s.edge}</span>}
                  {s.goal_count >= 0 && <span>目标 {s.goal_count}</span>}
                </div>
                {s.background && (
                  <div className="save-card-bg">{s.background}</div>
                )}
                {s.created_at > 0 && (
                  <div className="save-card-time">
                    {new Date(s.created_at * 1000).toLocaleString("zh-CN")}
                  </div>
                )}
              </div>
              <div className="save-card-ops">
                <button className="btn-primary" onClick={() => onLoad(s.name)}>
                  载入
                </button>
                <a
                  className="btn-ghost"
                  href={exportSaveUrl(s.name)}
                  download={`${s.slug}.zip`}
                >
                  导出
                </a>
                <button className="btn-danger" onClick={() => handleDelete(s.name)}>
                  删除
                </button>
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
