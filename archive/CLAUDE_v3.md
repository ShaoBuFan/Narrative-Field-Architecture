# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project Overview

Narrative Field Architecture v3.0 — an AI NPC cognition system that models NPC memory as a **vector space → narrative graph**. NPCs remember experiences as narrative fragments connected by typed edges, with graph-derived abstraction scoring and memory decay.

## Running

```bash
# Set API key and run the demo
$env:DEEPSEEK_API_KEY = "your-key"
python ainpc.py
```

The demo creates a `demo_ng_db/` directory (wiped on each run) containing the Chroma vector store and SQLite graph database.

## Dependencies

```
chromadb  sentence-transformers  openai
```

Embedding model: `BAAI/bge-m3` (loaded via SentenceTransformer, GPU preferred).
LLM: DeepSeek Chat API (configurable via `DEEPSEEK_URL`).

VS Code uses conda for environment management (see `.vscode/settings.json`).

## Architecture

All code lives in `ainpc.py`. The architecture is a layered memory system:

### Storage Layers (persisted to disk)

| Layer | Storage | Purpose |
|---|---|---|
| `ExperienceArchive` | SQLite (`graph.db`) | Raw experiences with time-based decay (`0.95^days`, deleted at retention < 0.05). Source of truth; never deleted during compression. |
| `NarrativeGraph` | SQLite (`graph.db`) | Typed directed edges between narrative fragments with weight decay. |
| `NarrativeStore` | ChromaDB (`chroma/`) | Vector embeddings of narrative fragments for semantic retrieval. |

### Edge Types (`NarrativeGraph`)

- **`supports`** — Source is supporting evidence for target
- **`causes`** — Source directly causes target (causal chain)
- **`contradicts`** — Source contradicts target (treated as undirected for querying)
- **`generalizes`** — Source is a concrete instance, target is its abstraction

Re-adding an existing edge increments its weight (+0.2, cap 3.0) instead of creating a duplicate.

### Abstraction Score

`abstraction_score(fragment) = sigmoid(generalizes_in_degree - 2)`

- Computed purely from graph structure, not by LLM
- ~0.12 = concrete event (L0), ~0.50 = mid-level (L2), ~0.88 = worldview (L4)
- Updated during `reorganize()` for all fragments

### Processing Loops

**OnlineLoop** (`perceive`): Real-time when NPC encounters a scene.
1. Semantic activation via ChromaDB vector search (top-6)
2. Graph expansion: traverse `generalizes` upward (find high-level beliefs), detect `contradicts` edges
3. Build context with source labels (`[语义]`, `[↑图推导]`, `[⚡矛盾]`)
4. If contradictions exist, inject a tension warning into the system prompt
5. LLM generates JSON response: `attitude`, `emotion`, `goal`, `action`, `dialogue`, `inner_conflict`

**OfflineLoop** (`sleep`): Background consolidation cycle.
1. `compress_and_store` — LLM compresses raw experiences from buffer into narrative fragments (originals preserved in Archive)
2. `extract_edges` — For each new fragment, LLM identifies relationships with semantically similar existing fragments
3. `reorganize` — Batch LLM scan of all fragments to find missed edges, generate higher-level narratives (patterns/contradictions/tensions), update all abstraction scores
4. `decay` — Edge weights decay (`0.98^days`), edges < 0.1 deleted; experiences decay in Archive

### Top-Level API (`NarrativeFieldAgent`)

```python
npc = NarrativeFieldAgent("NPC Name", api_key, db_path="./db")
npc.seed(content, abstraction_score, importance, emotional_weight)  # inject fragment
npc.seed_edge(src_id, tgt_id, relation, weight)                       # manual edge
npc.perceive(scene) → dict   # real-time: returns LLM response + conflict info
npc.sleep(days=1.0)          # offline: compress → edges → reorganize → decay
npc.dump()                   # print graph state
```

### Fragment Types

- `seed` (◇) — Background/injected fragments
- `pattern` (◆) — Higher-level narrative synthesized from ≥3 supporting fragments
- `contradiction` (⚡) — Rebuttal narrative from conflicting evidence
- `tension` (〰) — Ambiguous tension between conflicting evidence
- `neutral` (·) — Default

All fragments coexist as competitors; old narratives are never overwritten.
