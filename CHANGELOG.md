# Changelog

All notable changes to certeza. Versions follow `X.Y.Z`; every version point is kept in sync by
`python herramientas/subir_version.py --check`.

## 1.2.2 - 2026-12-23

### Fixed

- `certeza nube bootstrap` recovers the memory even if the search models were never uploaded to the cloud.
- `ask` no longer demands an amount when money is only one of the criteria ("what matters more, cost or quality").
- Semantic search failed to load on new installs since `tokenizers` 1.0.0 (2026-12-15) removed the functions certeza
  uses. The supported range is now pinned (`tokenizers<1`).
- `certeza skills` failed with `ModuleNotFoundError` when certeza was installed from PyPI.
- `certeza-server`: the limit of 20 failed keys now covers the last 60 seconds instead of each clock minute, which
  allowed up to 40 attempts in a row.

## 1.2.1 - 2026-12-22

### Fixed

- `motor/indice.py`: if `python-docx` cannot open a `.docx`, fall back to the standard-library reader instead of
  failing. This fixes the 1.2.0 CI failure in `tests/test_carpeta_externa.py`.

## 1.2.0 - 2026-12-22

Compact lexical search, clearer alternatives, continuous capture with encrypted drafts, startup lessons,
external folder queries, and lightweight real-usage telemetry — with **0 new mandatory dependencies** and
all test suites green (1,991 core + 91 server).

### Added

- **Compact 5-line lexical `search` (`motor/cli.py`, `motor/expandir.py`, `plantilla/seccion-memoria.md`):**
  returns 5 clean title lines by default (lexical-only in CLI, ~31% lower real session token cost at equal
  recall), automatically appending a short 65-char preview only for duplicate titles, short (≤3 words)
  decision titles, or quarantined entries. Full snippets remain available via `--con-fragmento`.
- **Titled alternatives in `ask` (`motor/pasaje.py`):** `[VERIFICA]` bands now display each alternative's
  title next to its ID instead of bare IDs.
- **Lightweight local usage tracking (`motor/telemetria.py`):** `query.log` and `mem.py stats` now record
  returned IDs on `search`/`ask` and document opens on `expand` (without storing query text unless opt-in),
  reporting open-after-search and re-search rates over a 120 s window.
- **Continuous capture, startup lessons, and living skills (`ingesta/captura.py`, `comandos/capturar.py`):**
  encrypted draft capture, `[LECCIONES VIGENTES]` surfaced at boot, and living skills workflow.
- **External folder queries, state concurrency, temporal relations, and user profiles (`comandos/carpeta.py`):**
  query external folders cleanly, safe concurrent state updates, temporal relation support, and profiles.
- **English CLI aliases & benchmark comparison (`docs/comparison.md`):** full English command aliases
  (`setup`/`init`, `start`, `status`, `cloud`, `connect`, `handover`, `view`, `health`, `pulse`, `ask-all`)
  and documented comparison against Basic Memory, qmd, claude-mem, MemPalace, and Mem0.

### Fixed

- `tests/test_golden_salida.py`: use current date for synthetic golden notes so tests do not age past 30 days.
- `ingesta/captura.py`: replace personal name literal in example text (`test_higiene_oss.py`).

## 1.1.0 - 2026-12-20

Major performance, memory, and precision release plus an on-demand agent skills catalog — with **0 new
dependencies** and **0 regressions** verified on Hard v2 (Turbo CI run `50608615060`: 191/269, `doc@1` 75.5%
+0.8 pp, sealed `test` 60.7% +0.9 pp, top-5+`[VERIFICA]` ceiling 86.2%, 0 forbidden leaks, MCP = CLI).

### Added

- **On-demand skills catalog (`skills_catalogo.py`, `certeza skills`, MCP `buscar_skill`):** index and search
  specialized agent skills in `~/.agents/skills-catalogo` on demand instead of preloading them at boot, keeping
  agent startup under 12 KB.
- **No-regression optimization harness (`herramientas/bucle_eval.py`, `docs/bucle-optimizacion.md`):**
  automated system + daily + blind-calibration + hard-benchmark verification loop.

### Changed / Performance

- **CLI & worker speed:** lexical CLI startup `178.5 → ~55 ms`; cold semantic worker `4,939 → 1,973 ms`;
  repeated query `775.7 → 76.3 ms` (`0.00 s` CPU); `ask-todos` across 27 projects `3,298 → 288 ms` (11.5×);
  `pulso` `544 → ~125 ms` (4.5×); `arranque` `220 → ~90 ms` (2.5×); `frescura` `830 → 320 ms` (auto `.pyc`
  cache in `plantilla/mem.py`); 1,000-chunk lexical indexing `1,726 → ~250 ms` (7×); parallel LPT embedder
  `17.6 → 62.6 chunks/s` (3.56×, 0.0 diff); 4× concurrent p95 `1,439 → 402 ms` (3.6×).
- **RAM & disk footprint:** semantic worker RAM `1,639 → ~340 MB` (−79%) via ONNX external-data mmap and Win64
  working-set cap (~282 MB after 30 queries across 3 DBs); ONNX model cache `2,444 → 1,204 MB` (−1.24 GB,
  zero-copy + safe GC); Q8 vector storage `2,743 → 1,687 B/chunk` (backwards-compatible with float16).
- **Retrieval quality:** calibration paraphrases `17.5% → 47.5%` with 0 wrong answers; calibration traps
  `65% → 90%`; `search` Recall@5 `95% → 100%` with fewer tokens (`57.2 → 38.4 tok`).

### Fixed

- Cross-platform CI fixes: `test_privacidad.py` SVG path exclusions (`iconos.tsx`, `Privacidad.tsx`),
  `test_ingesta.py` frontmatter hash collision on Linux, Windows `icacls` explicit ACE cleanup in
  `nube/config.py`, and macOS CI timing margin in `test_worker_cola.py`.

## 1.0.0 - 2026-12-12

First stable release. Retrieval is unchanged: the paired A/B run on the hard benchmark, without cache, gives
identical traces row for row on all 345 questions (0 gained, 0 lost).

- **certeza-app (`app/`):** native Tauri v2 + React + CodeMirror 6 desktop workspace (and team web UI at
  `certeza-server /app`), with 6 screens, editorial dark/light themes, 1-click project switcher, byte-for-byte
  Markdown preservation (200-note golden test), strict CSP, and zero external network assets.
- **Security audit & remediation:** full static and threat-model audit (Cloudflare `security-audit` + Google
  `mantis`) with all critical chains, high, medium, and key low findings fixed and covered by regression tests
  (strict ID/path validation in inbox/notes, policy hardening on sync/OAMF, linear-time `Responde a:` parser,
  trusted proxies and separated `confirmar` permission on `certeza-server`, base-ref verification on
  `certeza-puerta`, and registered-project restriction on plugin hooks).
- Open memory format OAMF v0: `export`, `import`, JSON schema and a conformance suite shipped in the package.
- Health panel, exam on an isolated copy and an SVG timeline in the viewer.
- TypeScript SDK for certeza-server (`integraciones/sdk-ts`, not published to npm).
- Full Spanish/English CLI messages (`--lang` or `CERTEZA_LANG`; the system `LANG` no longer changes the
  language, so CI runners with `en_US.UTF-8` keep the Spanish default).
- Memory layers (project, private and team) with a certeza-server client.
- certeza-server `/salud` reports the real package version.

## 0.3.0 - 2026-12-11

Privacy and per-client data release, aimed at law firms, consultancies and other non-technical teams. Guide in
Spanish: `docs/guia-no-tecnicos.md`.

Retrieval is unchanged: the paired A/B run on the hard benchmark gives the same answers as the previous
snapshot on all 345 questions, and the MCP server answers the same as the CLI.

### Added

- Privacy policy enforced in code (`certeza politica ver|fijar|comprobar`): `air-gapped` (nothing leaves the
  machine: an in-process network guard, no cloud, no git fetch/pull/push, no model downloads), `privado`
  (end-to-end encrypted cloud only) and `equipo` (also the shared server backend). A damaged config falls back
  to `air-gapped`; `CERTEZA_PRIVACIDAD` can only make the mode stricter.
- Recovery kit: `certeza clave kit` writes the master key as 24 BIP-39 words; `certeza clave repartir -k K -n N`
  splits it with Shamir k-of-n; `certeza clave restaurar` puts it back.
- `MEM3` cloud format with a vault keyring: data keys wrapped by the master key, master key rotation that only
  re-encrypts the keyring (`nube rotar-clave`), migration from `MEM2` (`nube migrar`) and rollback protection
  (a project that moved to `MEM3` never accepts or writes `MEM2` again).
- Per-client crypto-erasure (`certeza cliente listar|estado|borrar`): every client folder
  (`memoria/clientes/<id>/` and `memoria/notas/clientes/<slug>/`) goes in its own `MEM3` block with its own data
  key. Deleting a client destroys that key, purges older keyrings on the primary store and every mirror, deletes
  the local files and their copies in backups and conflicts, and writes a certificate in
  `memoria/.mem/certificados-borrado/` without file names or contents. What the key does not cover (old
  `MEM2`/`MEM1` revisions, `MEM3` revisions with the client in the common block, Git history, other machines) is
  reported, and the guarantee is `total` or `parcial`. `--simular` only inventories; `--purgar-historico
  --confirmar <id>` also deletes old revisions where the store allows it.
- `certeza expediente crear|listar|estado`: client case files with `ficha.md`, `actuaciones.md` and
  `vencimientos.md`.
- `certeza informe aepd`: a technical support report for data protection with measured facts only (privacy
  mode, case files, decisions in quarantine, access log entries, cloud encryption, secrets, personal data,
  erasure certificates) and links to the Spanish DPA guides. Missing facts show as "sin registro aún". It is not
  legal advice.
- Provenance and quarantine for decisions and notes (author, agent, model, channel; `verificada` or
  `cuarentena`), search index v6. Quarantined content never comes out as a firm answer: it is shown as
  `[VERIFICA]` with the command to confirm it.
- Verifiable receipt (`mem.py ask --recibo`, `recibo: true` in the MCP `ask` tool) and an MCP access log in
  `memoria/.mem/accesos.jsonl` with argument hashes, never text.
- Personal data scanner (DNI, NIE, CIF, IBAN, card, phone, email, with check digits): in the `despacho` and
  `consultoria` profiles, `lint` warns with file and line and holds the cloud upload.

### Fixed (security review P4)

- `cliente borrar|listar|estado` in an `air-gapped` project no longer stops with a network block: they work
  locally without reading cloud credentials, and the certificate says `parcial` if the project was synced before.
- The keyring epoch can no longer go back: if the cloud offers an older keyring than this machine has seen (a
  restored store), nothing is read or written.
- Client ids that Windows would silently map to another folder (trailing dot or space, reserved names such as
  `con` or `nul`, invalid characters) are rejected.
- A mirror skipped because of its configuration is listed as pending in the erasure certificate, which is then
  `parcial`.

### Changed

- Version 0.3.0 in all 11 version points. The `.mcpb` bundle and the Claude Code plugin pin `certeza==0.3.0`, and
  the MCP Registry `server.json` points to the 0.3.0 bundle with its SHA-256.

## 0.2.0 - 2026-12-11

Packaging and first-run release. Retrieval is unchanged: the paired A/B run on the hard benchmark gives the
same answers as 0.1.0 on all 345 questions.

### Added

- `certeza conectar` (`connect`): connects the MCP server to 11 clients (Claude Code, Claude Desktop including
  the Microsoft Store install, Codex, Cursor, Windsurf, VS Code / Copilot, Cline, Roo Code, Continue, Zed and
  Antigravity / Gemini CLI). Preview by default; `--aplicar` writes atomically with a backup and
  `--restaurar ID` puts the previous bytes back. Files with comments (JSONC), broken files, read-only files and
  a Codex `config.toml` that already declares certeza are left untouched and the snippet is printed instead.
  Paths and sources per client: `docs/clientes-mcp.md`.
- `certeza doctor --arreglar` (`--fix`): applies only fixes from a closed list (engine, managed `.gitignore` and
  `.gitattributes` lines, certeza hooks, missing `MEMORY.md`, damaged search index), with a restorable backup
  in `memoria/.mem/backups/`. `--simular` (`--dry-run`) writes nothing. State, lessons, decisions and notes are
  never modified. If a fix fails or is interrupted, the backup is restored automatically.
- `certeza demo`: creates a sample project and queries it, offline, in a few seconds.
- `certeza ver`: writes a single-file, read-only HTML viewer of the memory, with no scripts, no network access
  and a `default-src 'none'` Content-Security-Policy.
- `certeza relevo`: a handover block of at most 1.5 KB (state, lessons and decisions) for the next session or
  agent.
- `certeza montar --perfil`: 6 sector profiles (desarrollo, consultoria, despacho, investigacion, operaciones,
  personal) and `--vocabulario tecnico|usuario` for the wording of the generated texts.
- Distribution: `uvx --from certeza certeza-mcp`, an `.mcpb` bundle (`distribucion/construir.py`), an MCP
  Registry `server.json`, a Claude Code plugin and a GitHub Actions release workflow with trusted publishing.
  Nothing is published automatically: see `docs/publicar.md` and `docs/lanzamiento-v0.2.md`.

### Changed

- `herramientas/subir_version.py` keeps 11 version points in sync, including the three distribution manifests.
- The source distribution excludes `tests/` and `memoria/` (`MANIFEST.in`).

## 0.1.0

First open-source version: local engine, MCP server, optional encrypted cloud copy and benchmarks.
