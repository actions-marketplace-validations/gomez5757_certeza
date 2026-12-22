# How `certeza` compares to other AI agent memory tools

> **Positioning:** `certeza` is **verifiable project memory that prefers abstaining to guessing**, with **zero resident daemons**, **plain-text files you can read and diff**, and **end-to-end encrypted sync to a vault you own**. It works identically for code repositories and non-technical folders (clinics, operations, client email, study notes).

There are several strong open-source memory tools in 2026. They solve overlapping problems with very different trade-offs. This page compares `certeza` honestly against five of the most widely used alternatives so you can pick the right one for your workflow.

---

## Side-by-side comparison

| Capability | **certeza** | **Basic Memory** | **qmd** | **claude-mem** | **MemPalace** | **Mem0** |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| **Primary storage** | Plain Markdown + JSONL (SQLite rebuildable index) | Plain Markdown + wikilinks | Existing local Markdown (read-only search) | Local DB + LLM-compressed summaries | Verbatim transcripts in ChromaDB + SQLite | Vector + KV + Graph stores |
| **Mandatory dependencies / daemons** | **0 deps** (Python stdlib) · **0 daemons** | Python package + MCP server | Node/Bun + local GGUF models | Background daemon + LLM calls | ChromaDB + SQLite + MCP | Vector DB / Docker / Cloud + LLM extractor |
| **Local hybrid retrieval (BM25 + vector + rerank)** | Yes (ONNX optional, CPU, $0) | Yes (semantic + optional rerank) | **Yes** (BM25 + embeddings + LLM rerank) | Partial | Vector + spatial hierarchy | Yes (API/infra) |
| **Abstention-first without an LLM** | **Yes** (calibrated gate + optional Split Conformal) | No | No | No | No | No |
| **Decision chains (`supersede`) with no stale leaks** | **Yes** (verified in hard benchmark) | No | No | No | No | Partial |
| **End-to-end encrypted BYO cloud** | **Yes** (AES-256-GCM: GitHub, S3/R2, Drive, folder + mirrors) | Managed cloud option | No | No | No | Managed cloud / self-hosted |
| **Secret barrier before upload** | **Yes** (`lint` blocks secrets) | No | No | No | No | No |
| **Passive / automatic session capture** | No (hooks + explicit `decide`/state updates) | No | No | **Yes** | **Yes** | **Yes** |
| **Non-technical projects first-class** | **Yes** (no GitHub/code assumed) | Yes | Yes | Coding-focused | General/personal | App/user-focused |
| **Self-improvement via executable locks** | **Yes** (code/hooks/`.automejora/` before text) | No | No | No | No | No |
| **Multi-project federation** | **Yes** (`pulse` / `ask-all`, read-only isolation) | Workspaces | Collections | Per-project | Wings/Rooms | Scopes (`user`/`agent`/`run`) |
| **Public benchmarks (LongMemEval_S / LoCoMo)** | **Retrieval ($0, no LLM):** LME 96.6% R@5 (86.7% abst.) · LoCoMo 93.8% R@5 / 96.2% R@10 | Publishes harness, no official score | Not published | Not published | **Retrieval ($0, no LLM):** LME 96.6% R@5 · LoCoMo 88.9% R@10 | **End-to-end (LLM judge):** LoCoMo 66.9–68.5% (arXiv 2504.19413, `gpt-4o-mini`)* |

---

## Benchmarks & evaluation methodology

> **Methodological note:** Do **not** compare pure retrieval scores (`R@5` / `R@10`, no LLM, $0) directly against end-to-end QA leaderboards (where an LLM reads retrieved passages and another LLM judges the answer). They measure different things.

### 1. Retrieval-only benchmarks (no LLM, CPU, $0)

| System | LongMemEval_S (500 q) | LoCoMo (1,986 q) | Abstention measured? | Notes |
| :--- | :--- | :--- | :---: | :--- |
| **certeza** | **96.6% R@5** · **90.2% R@1** · 97.0% R@10 | **93.8% R@5** · **74.7% R@1** · **96.2% R@10** | **Yes** (86.7% LME · 59.2% LoCoMo adv.) | Full breakdown & reproducible scripts in [benchmarks-publicos.md](benchmarks-publicos.md). Also MIRACL dev nDCG@10 0.845 (es) / 0.836 (en) and Hard v2 (91.3% no-deception, 86.2% agent ceiling, 130–170 tokens/right answer). |
| **MemPalace** (raw, no LLM rerank) | **96.6% R@5** | 88.9% R@10 | Not reported in headline | Reported in MemPalace's `BENCHMARKS.md` (ChromaDB default embeddings, verbatim storage). With optional paid LLM rerank, MemPalace reports up to 100% R@5. |
| **Basic Memory**, **qmd**, **claude-mem** | Not officially published | Not officially published | — | Basic Machines maintains an open benchmark harness (`basic-memory-benchmarks`); `qmd` and `claude-mem` do not publish official LongMemEval/LoCoMo tables. |

### 2. End-to-end QA benchmarks (LLM reader + LLM-as-a-judge)

- **Mem0** (and graph-based systems like **Zep/Graphiti** or **Letta**) publish end-to-end QA accuracy scored by an LLM judge (e.g., Mem0 arXiv 2504.19413: **66.9%** base / **68.5%** graph on LoCoMo with `gpt-4o-mini`; later vendor runs with larger frontier models and judges report higher numbers).
- Because those runs pay for an LLM to extract, read, and judge every question—and vary heavily with the judge model and retrieval budget—they are **not directly comparable** to `certeza`'s $0 CPU retrieval numbers. Full discussion in [benchmarks-publicos.md](benchmarks-publicos.md).

---

## Where each tool wins

### Choose `certeza` when…
- **A wrong answer hurts more than "not found".** `certeza` is built around abstention: if the memory does not link the entities, dates, codes, or facts you asked about, `ask` says so instead of handing noisy chunks to an LLM to hallucinate over.
- **Decisions change over time and old values must stop winning.** `memoria/decisiones.jsonl` with `supersede` ensures superseded prices, schedules, or architecture choices do not leak back into answers.
- **You want zero operational overhead.** The core engine is a single Python file with zero third-party dependencies and zero background daemons; it runs inside CI, cloud sandboxes, Windows, macOS, and Linux.
- **Privacy and ownership are non-negotiable.** Your memory lives as readable Markdown and JSONL in your folder, secrets are blocked before sync, and optional cloud sync encrypts everything client-side with AES-256-GCM to your own private repo, R2/S3 bucket, Google Drive, or local synced folder.
- **You manage non-technical work alongside code.** Clinics, renovations, consulting, legal/admin folders, or study notes work with the exact same engine and MCP server.

### Choose another tool when…
- **Choose `Basic Memory`** if you want a PKM-first Markdown knowledge graph centered on wikilinks and note-taking workflows, with a managed cloud workspace out of the box.
- **Choose `qmd`** if you already have a large folder of Markdown notes and only want a fast, pure local search/rerank CLI + MCP over them without any structured state, lessons, or decision lifecycle.
- **Choose `claude-mem`** if you live exclusively inside Claude Code and want completely passive background capture and automatic session compression without asking the agent to maintain structured files.
- **Choose `MemPalace`** if you want verbatim archival of every raw conversation organized spatially (Wings/Rooms/Drawers) and prefer zero-discipline ingestion over curated, human-editable Markdown files.
- **Choose `Mem0`** if you are building a multi-user SaaS application or chatbot and need a hosted or containerized SDK to personalize per-user preferences across millions of chat turns.

---

## Honest trade-offs of `certeza`

1. **Write discipline vs. passive capture:** Because `certeza` does not run a background daemon summarizing every chat turn with an LLM, it relies on agent hooks and explicit writes (`mem.py decide`, rewriting `memoria/estado.md`, adding notes). In return, the memory stays small, auditable, and free of silent compression errors.
2. **Precision over recall on pure paraphrases:** Without shared words, the strict abstention thresholds prefer returning "not found" (with grey-zone candidates or `--alt` rewordings) rather than guessing. Pure vector search tools feel more permissive on vague queries, at the cost of higher false positives on traps.
3. **Bilingual CLI (Spanish primary, English aliases):** The codebase and some CLI messages originated in Spanish; every major command now accepts English aliases (`setup`/`init`, `start`, `status`, `cloud`, `connect`, `handover`, `view`, `health`, `pulse`, `ask-all`, `propagate`, `ingest`, `consolidate`, `related`, `repeated-lessons`) so English-first teams can use it naturally.
