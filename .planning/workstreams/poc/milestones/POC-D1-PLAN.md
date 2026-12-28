---
milestone: POC-D1
workstream: poc
owner: Shuki Zanyovka
status: planned
depends_on: [phase-2, phase-3, phase-4]
---

# POC-D1 | Four compact SGFP4 specialists

**Owner** Shuki Zanyovka, system architect. GitHub assignment pending access.
**Effort** Two working days, up to 16 hands-on hours from access and compute readiness. Log unattended compute time separately.
**Question** Can Python transfer knowledge from GLM-5.4 and DeepSeek V4 Pro through a configurable training backend to four compact specialists and preserve it after SGFP4 export?

Use GSD from the GNUS-NEO-SWARM root on a dedicated branch from develop. Read the PoC [roadmap](../ROADMAP.md), [requirements](../REQUIREMENTS.md) and [pipeline settings](../../../../gnus-poc/config/pipeline.yaml). Check active work before touching shared files. Keep changes in a run-specific config, tests and the smallest necessary pipeline fixes. Preserve existing defaults, checkpoints and other developers' runs. This experiment uses Phases 2–4 and leaves Phase 5 open.

## Python pipeline

Keep teacher calls, dataset caching, evaluation and SGFP4 packaging independent of hardware. Validate the backend before generating data. A change of trainer must reuse the frozen examples without new teacher calls. Run all four specialists on one working backend within the time box. A test adapter verifies dispatch only. Phase 5 retains responsibility for full Unsloth support.

## Day 1 | Prove one complete path

- [ ] **[D1-01](https://github.com/GeniusVentures/GNUS-NEO-SWARM/issues/116) · 2 h · Configure teachers and student.** Configure GLM-5.4 (`glm-5.4`) and DeepSeek V4 Pro (`deepseek-v4-pro`) as remote teachers in the run profile. Verify endpoint access, permitted training use, storage and compute. Confirm both model IDs against the endpoints and record any provider mapping. Select a compact student and set `training.backend` independently of the teachers. Implement config-driven dispatch through a Python `TrainingBackend` interface for LoRA training, checkpoint resume and merged weight export. Load only the selected backend. Use `mlx` on Apple Silicon or `unsloth` on NVIDIA when implemented. Test selection with a second test adapter and reject unknown or unavailable backends before paid calls. Remove the mandatory Fast cascade for this run. Reject unavailable models explicitly. Respect the configured cumulative USD 5 cap across runs and retries. Prefer approved cached outputs if needed. Keep credentials local. Use public or synthetic prompts only.
- [ ] **[D1-02](https://github.com/GeniusVentures/GNUS-NEO-SWARM/issues/117) · 2 h · Prepare four small datasets.** Use both GLM-5.4 and DeepSeek V4 Pro across the experiment. Validate answers against the rubric and use independent review for ambiguous cases. Cache approved responses by teacher revision, prompt and generation settings. Record provenance, accepted counts and spend per teacher. Start with 32 accepted teacher examples and 16 independent, scored test prompts per domain. Deduplicate across splits before training. Freeze seeds, rubric, data hashes and existing evaluation gates. Use executable checks for code in an isolated harness, reference answers for technical QA and facts, and labeled claim elements for patents. Keep test answers out of training and model selection.
- [ ] **[D1-03](https://github.com/GeniusVentures/GNUS-NEO-SWARM/issues/118) · 4 h · Run technical QA end to end.** Demonstrate one real backend. Use the compact student without loading the default 30B backbone. Estimate full size including embeddings, headers and unquantized tensors before training. Score the untouched student. Train a fresh LoRA specialist, record loss and checkpoint changes, then merge into a copy of the compact student. Use response-based distillation from verified, cached teacher text by default. Use logit loss only with compatible distributions and token alignment.

  Export the complete model using SGFP4 v2. Inventory every tensor, shape and encoding, plus tokenizer and config revisions. Validate encoded matrices with `gnus-poc/quantize/sgfp4_decoder.py` against the [format specification](https://github.com/GeniusVentures/GeniusCognitiveSystem/blob/main/docs/architecture/sgfp4-format.md). Reload in a clean process with the original weights and adapters unavailable. Score the same held-out prompts before export and after reload. A reference reconstruction proves portability of the weights only. Record native device readiness separately.

**Stop before scaling** if the first model exceeds budget, lacks a working training path, fails integrity checks or cannot run from its export. Record the failing command, evidence, smallest fix and remaining time. Preserve the successful checkpoints. Report partial results as incomplete.

## Day 2 | Repeat and compare

- [ ] **[D1-04](https://github.com/GeniusVentures/GNUS-NEO-SWARM/issues/119) · 4 h · Repeat from the same clean student.** Run code, encyclopedic and patents sequentially from the same pinned compact base using the selected backend and each domain’s cached teacher data. Change domains through configuration alone. Start each with fresh adapter and optimizer state. Each requires independent training evidence and a distinct complete artifact. Reuse the harness and immutable inputs. Never count adapter files, copies or quantization variants as extra models.
- [ ] **[D1-05](https://github.com/GeniusVentures/GNUS-NEO-SWARM/issues/120) · 2 h · Check quality and cost.** Run the existing benchmark and SGFP4 regression gates per specialist. Report backend, hardware, teacher mix, cache hits and per-teacher cost. Test a cache-only replay with API access disabled. Verify that missing entries fail clearly and the replay incurs no teacher charges. Report raw correct counts, changes from base to distilled and distilled to reloaded, failures and actual spend. Treat small samples as a smoke test. Flag any missing gate, regression or lack of demonstrated gain for review.
- [ ] **[D1-06](https://github.com/GeniusVentures/GNUS-NEO-SWARM/issues/121) · 2 h · Hand off a reproducible run.** Provide one cache-only replay command, pinned revisions, sanitized teacher and training profiles, tests and a summary beside this plan. Document how to change `training.backend` independently of GLM-5.4 and DeepSeek V4 Pro. List tested and unavailable backends. Preserve dataset hashes, cache references, checkpoints and evaluation results for future EGGROLL runs. Store weights outside Git in approved storage. Include artifact locations, SHA-256 manifests, teacher provenance, timing, peak memory and device measurements or explicit unverified fields. Verify a clean reload for all four.

## Review checklist

| Specialist | Base /16 | Distilled /16 | Reloaded /16 | Complete MB | Integrity and quality gates | Artifact and manifest |
|---|---|---|---|---|---|---|
| qa_technical | pending | pending | pending | pending | pending | pending |
| code | pending | pending | pending | pending | pending | pending |
| encyclopedic | pending | pending | pending | pending | pending | pending |
| patents | pending | pending | pending | pending | pending | pending |

Close only after four complete, independently trained exports pass reload, integrity and configured quality gates with a reproducible report. Record negative results honestly. The four models form a catalog. Target 200–300 MB per complete ELM, maximum 300 MB. Count all required weights even when shared. Keep each deployment within 500 MFLOPs and 1 GB for one to three resident ELMs with about 100 MB reserved for inference and KV cache. Measure actual residency and compute before claiming device fit. Offline training and reference decoding do not establish device fit.

**Optional follow-up** Save bounded choice scores and verified labels when available for a later conformal calibration experiment. Reserve a separate calibration split for that work. Keep EGGROLL training, full Phase 5 Unsloth integration, router changes and production deployment outside this milestone.
