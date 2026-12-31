# POC-D1-01 record | Configure teachers, student and trainer selection

**Issue** [#116](https://github.com/GeniusVentures/GNUS-NEO-SWARM/issues/116) · **Plan** [POC-D1-PLAN.md](POC-D1-PLAN.md) · **GSD phase** 4.1 · **Branch** `poc-d1/01-config-teachers-student` (from `develop` @ `8fe4b73`) · **Date** 2026-12-31 · **Code revision** `fe33675` · **Status** engineering-complete; two gates open (independent review, Apple Silicon/endpoint evidence) — see [verification](../phases/04.1-teacher-and-trainer-configuration/04.1-VERIFICATION.md). No credentials in this record.

## Review outcome (2026-12-31)

| Gate | Result | Record |
|---|---|---|
| Architecture + consistency | 1 Blocker + 12 Warnings on `40d2d45`; all in-scope fixed `f24bbca`; W-1 (duplicate MLX path) deferred to #118 | [04.1-ARCHITECTURE-REVIEW.md](../phases/04.1-teacher-and-trainer-configuration/04.1-ARCHITECTURE-REVIEW.md) |
| Security | 5 Warnings on `f24bbca`; W-1..W-4 fixed `fe33675`; W-5, I-6, I-7 inherited → owner decisions | [04.1-SECURITY-REVIEW.md](../phases/04.1-teacher-and-trainer-configuration/04.1-SECURITY-REVIEW.md) |
| Independent codex review | **BLOCKED** — `review_budget.py` does not admit `.planning/workstreams/…/phases/…` task paths | [04.1-REVIEW.md](../phases/04.1-teacher-and-trainer-configuration/04.1-REVIEW.md) |
| Regression (HEAD vs BASE, same venv) | 247 vs 136 passed; failure and error sets byte-identical | [04.1-VERIFICATION.md](../phases/04.1-teacher-and-trainer-configuration/04.1-VERIFICATION.md) |

## Teachers (run profile `gnus-poc/config/runs/poc_d1.yaml`)

| Setting | Value |
|---|---|
| Roster (replaces the shared default roster) | `glm-5.4` → `model_id: glm-5.4`, `deepseek-v4-pro` → `model_id: deepseek-v4-pro`, both on endpoint `litellm` (`http://127.0.0.1:4000`, apiType `openai`) |
| Primary (`teacher.level1`) | `glm-5.4` |
| Cascade | `false` — the mandatory `deepseek-v4-fast` first pass is removed; `generate_with_cascade` now refuses when the profile sets it |
| Cache-only replay switch | `teacher.cache_only: false` (set `true` for #120: every teacher call then raises before reaching the endpoint) |
| Budget | `budget_cap_usd: 5.0`, cumulative through the shared `artifacts/.budget_state.json` (spent at record time: $0.0000) |
| Unknown model | `TeacherClient` raises `TeacherConfigError` naming the model; the removed `deepseek-v4-fast` / `glm-5.2` are rejected in this run |

Model confirmation is a free probe (`GET /models`, LiteLLM `GET /model/info` for the provider mapping) through `TeacherClient.describe_models`. It has **not** been run against a live endpoint: LiteLLM is not reachable from this WSL machine and no API key is configured here.

## Student and trainer

| Setting | Value |
|---|---|
| `training.backend` | `mlx` (set independently of the teachers) |
| `training.base_model` | `mlx-community/Qwen3-0.6B-bf16` |
| `training.base_revision` | `42096995f6402fde107068cf530136fe64b604f8` (commit hash; branch names are refused) |
| `training.objective` | `response_distillation` |
| `training.max_package_mb` | 300 |
| Backend dispatch | `training/backends/` — `TrainingBackend` contract (`check_available`, `train`, `resume`, `merge`), registry, `MlxTrainingBackend` imported only when `mlx` is selected; unknown → `UnknownTrainingBackendError`, wrong hardware / missing package → `TrainingBackendUnavailableError`, never a fallback |
| Test adapter | `tests/test_training_backends.py` registers throw-away adapters; the production registry contains `mlx` only |

## Size estimate (from the Hub's safetensors index and `config.json`; no weights downloaded)

596,049,920 parameters, 1,192.1 MB bf16 on disk, 155,582,464 embedding parameters, tied output head (`qwen3`). MB = 10⁶ bytes.

| Encoding scenario | typical 2.7–3.3 bpw | ceiling 4.0 bpw |
|---|---|---|
| every matrix quantized | 201.2 – 245.9 MB | 298.0 MB ✓ |
| embeddings kept unquantized (bf16) | 459.9 – 492.9 MB | 531.4 MB ✗ |

**The 300 MB ceiling is met only if the embeddings go through SGFP4.** Keeping them in bf16 puts the package at ~460–530 MB. Headers, tokenizer and norms are not modelled; measure the complete package in #118. A 1.7B student would not fit.

## Compute readiness

`python training/preflight.py --niche qa_technical --profile config/runs/poc_d1.yaml --offline` → `ready: false`, exit 1, with exactly two blockers on this machine:

1. `backend: training backend 'mlx' needs Apple Silicon; this machine is Linux x86_64`
2. `teachers: unverified (--offline)`

The same command without `--offline` on a machine without a key stops at `No API key found for endpoint 'litellm'` before any request. Re-run it on the Apple Silicon host with `LITELLM_API_KEY` set; it is the gate before paid generation.

## Verified here (WSL, Python 3.10, no MLX)

- 68 new tests in `test_training_backends.py`, `test_run_profile.py`, `test_teacher_run_profile.py`; 204 passed in the full suite, the 16 remaining errors are pre-existing missing optional packages (`lm_eval`, `torch`, `transformers`) in the throw-away venv.
- `MlxTrainingBackend` train/resume/merge paths exercised against a fake `mlx_lm` with the **mlx-lm 0.32.2** signatures read from its source (`TrainingCallback.on_train_loss_report/on_val_loss_report`, `resume_adapter_file`, `utils.load(..., return_config=True)` + `update_modules` + `utils.save`). `requirements.txt` pins only `mlx-lm>=0.14.0`; the real run must confirm the installed version.
- Shared defaults unchanged: `ConfigLoader(PROJECT_ROOT)` without a profile yields the old roster, `cascade` on, no `backend`; the loader self-test passes 18/18.
- `ruff check` (E, F, RUF100, BLE001, RUF012, PLW1510) clean on every new file and on the edited backends.

## Unverified / not done

- Endpoint access, permitted training use, storage and provider mapping for both teachers (needs LiteLLM + key).
- Real MLX training, checkpoint resume and merged export on Apple Silicon (#118).
- `pipeline/runner.py` still launches `training/train_specialists_mlx.py --niche`, which that script does not accept; switching the runner to the dispatcher belongs with #118's train-stage rewrite. The checkpoint validator also still expects PEFT's `adapter_model.safetensors` while MLX writes `adapters.safetensors` (pre-existing, recorded in `04-benchmark-evaluation/deferred-items.md`).
- `distill/synthetic.py` reads `cfg["system_prompt"]`, but `ConfigLoader` surfaces it under `cfg["specialist"]`; it falls back to the generic prompt (pre-existing, to fix with #117's generation rewrite).
