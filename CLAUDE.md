# Rules for Claude

## Ask, don't self-confirm (user rule)
If unsure about ANY requirement, data interpretation, threshold, design choice or risky action, STOP and ask the user to confirm. Never assume the answer yourself and never treat your own earlier suggestion as approved. Record confirmed decisions in `context/03_PLAN_AND_DECISIONS.md` (decision log).

## START HERE (project knowledge lives in `context/`)
Project: NeuraHack 2026 - Water Loss & Leak Prioritization Command Platform (7h hackathon).
Before doing anything, read in order: `context/00_STATUS_HANDOFF.md` (current state + how to start) ->
`context/01_PROJECT_BRIEF.md` -> `context/02_DATA_NOTES.md` -> `context/03_PLAN_AND_DECISIONS.md`.
Original inputs: `NeuraHack_2026___AI_Hackathon_Problem_Statement.pdf` and `Data_Pack/` (never edit).
**Before finishing any session, update `context/00_STATUS_HANDOFF.md`** (state, progress log, open questions) and log design changes in `03_PLAN_AND_DECISIONS.md`.

## Cross-platform code (Windows + macOS + Linux)
The *product* must run on all three OSes: pathlib + relative paths, no hard-coded drive letters in code/docs, `python run.py` as the entry point, explicit utf-8 file encoding. Details in `context/03_PLAN_AND_DECISIONS.md`. (The D:-only rule below applies to this dev machine's tooling, not to the code.)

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

## Kaggle
- Kaggle user: `pickachu768`. Token lives in `D:\Hackathon\.env` (gitignored; never commit or print it).
- CLI is in the venv: load env first, e.g. bash: `set -a; . ./.env; set +a; .venv/Scripts/kaggle ...`
- Download datasets into `D:\Hackathon\data\` (use `-p data`).
