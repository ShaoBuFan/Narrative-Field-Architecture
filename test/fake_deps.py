"""fake_deps.py —— 免装真实 chromadb/sentence_transformers/openai/torch 时的 sys.modules 桩。

仅在真实模块不可导入时注入；本机已装则跳过，避免不完整桩覆盖真实实现。
需要免依赖跑测试时，在测试文件首行 `import fake_deps`（已装环境为 no-op）。

注意：桩是最小实现，仅满足 narrative_field_8 的 import 与 FakeStore/FakeGraph 之外的
真实路径（NarrativeStore 需要 chromadb + SentenceTransformer，DeepSeekLLM 需要 openai）。
本仓库的 test/test_activation_runtime.py 用 FakeStore/FakeGraph 绕开真实存储，故不 import
本模块；它留作 bare-env 兜底与 v8.2 设计意图的记录。
"""
import importlib
import sys


def _have(name: str) -> bool:
    try:
        importlib.import_module(name)
        return True
    except ImportError:
        return False


def _install_stub(name: str, factory):
    if not _have(name):
        sys.modules[name] = factory()


def _chromadb_stub():
    class _Col:
        def __init__(self, name, metadata):
            self.name = name
            self._docs, self._metas, self._embs, self._ids = [], [], [], []
        def add(self, *, ids, embeddings, documents, metadatas):
            self._ids += list(ids); self._embs += list(embeddings)
            self._docs += list(documents); self._metas += list(metadatas)
        def get(self, **kw):
            return {"ids": list(self._ids), "documents": list(self._docs),
                    "metadatas": list(self._metas), "embeddings": list(self._embs)}
        def query(self, **kw):
            return {"ids": [list(self._ids)], "documents": [list(self._docs)],
                    "metadatas": [list(self._metas)], "distances": [[0.0]*len(self._ids)]}
        def update(self, *, ids, metadatas):
            for i, fid in enumerate(ids):
                if fid in self._ids:
                    self._metas[self._ids.index(fid)] = metadatas[i]
        def count(self):
            return len(self._ids)
    class _Client:
        def __init__(self, path=None): self.path = path
        def get_or_create_collection(self, *, name, metadata=None):
            return _Col(name, metadata)
    import types
    m = types.ModuleType("chromadb")
    m.PersistentClient = _Client
    return m


def _sentence_transformers_stub():
    import types, numpy as np, hashlib
    class _Enc:
        def __init__(self, *a, **k): pass
        def encode(self, text, normalize_embeddings=False):
            h = hashlib.md5(str(text).encode("utf-8")).digest()
            seed = int.from_bytes(h[:8], "big")
            rng = np.random.default_rng(seed)
            v = rng.standard_normal(64).astype(np.float32)
            v /= (np.linalg.norm(v) + 1e-9)
            return v
    m = types.ModuleType("sentence_transformers")
    m.SentenceTransformer = _Enc
    return m


def _openai_stub():
    import types
    class _OpenAI:
        def __init__(self, **k): pass
    m = types.ModuleType("openai")
    m.OpenAI = _OpenAI
    return m


def _torch_stub():
    import types
    class _Cuda:
        @staticmethod
        def is_available(): return False
    m = types.ModuleType("torch")
    m.cuda = _Cuda()
    return m


_install_stub("chromadb", _chromadb_stub)
_install_stub("sentence_transformers", _sentence_transformers_stub)
_install_stub("openai", _openai_stub)
_install_stub("torch", _torch_stub)
