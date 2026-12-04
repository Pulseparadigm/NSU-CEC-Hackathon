# Rules for Claude

## Never touch the C: drive
- Do NOT read, write, create, or cache anything on C:. Everything stays inside `D:\Hackathon`.
- Use `D:\Hackathon\.tmp` for scratch/temp files instead of the session scratchpad or `/tmp`.
- Redirect tool caches to D: on every command that may use them, e.g.:
  - `TEMP` / `TMP` → `D:\Hackathon\.tmp`
  - `PIP_CACHE_DIR` → `D:\Hackathon\.cache\pip`
  - `npm_config_cache` → `D:\Hackathon\.cache\npm`
  - `HF_HOME` → `D:\Hackathon\.cache\huggingface`, `TORCH_HOME` → `D:\Hackathon\.cache\torch`
  - Python venvs live inside `D:\Hackathon` (e.g. `D:\Hackathon\.venv`), never in a global install.
- Do not write Claude memory files (they live on C:). Put persistent notes in this file instead.
