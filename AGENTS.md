# certeza

Local-first, abstention-first memory and self-improvement system for AI agents (`certeza`).

## Repository guidelines
- The core package (`pyproject.toml`) must keep `dependencies = []` (Python 3.10+ standard library only) and work for both technical and non-technical projects on Windows, macOS and Linux.
- Source of truth for the embedded engine lives in `motor/`; after editing `motor/`, run `python ensamblar_mem.py` and verify `python ensamblar_mem.py --check`.
- Never commit secrets, personal paths or real user data.
- Run test suites separately (each subproject has its own `conftest.py`):
  - `python -m pytest -q tests`
  - `python -m pytest -q servidor/tests`
  - `python -m pytest -q puerta/tests`
  - `python -m pytest -q app/tests`
  - `cargo test --locked` (in `app/nucleo`)
  - `npx vitest run` (in `app/ui`)
  - `npm test` (in `integraciones/sdk-ts`)
- See `CONTRIBUTING.md` and `SECURITY.md` for contribution and security policies.
