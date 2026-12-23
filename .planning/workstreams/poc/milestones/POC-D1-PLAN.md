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
**Question** Can the current MLX pipeline transfer knowledge from a high-end teacher to four compact specialists and preserve it after SGFP4 export?

Use GSD from the GNUS-NEO-SWARM root on a dedicated branch from develop. Read the PoC [roadmap](../ROADMAP.md), [requirements](../REQUIREMENTS.md) and [pipeline settings](../../../../gnus-poc/config/pipeline.yaml). Check active work before touching shared files. Keep changes in a run-specific config, tests and the smallest necessary pipeline fixes. Preserve existing defaults, checkpoints and other developers' runs. This experiment uses Phases 2–4 and leaves Phase 5 open.

## Day 1 | Prove one complete path

- [ ] **D1-01 · 2 h · Freeze the experiment.** Verify teacher access, permitted training use, compute, available storage and a working MLX student. Use the configured DeepSeek v4 Fast cascade with DeepSeek v4 Pro or GLM-5.2 for domain escalation where available. Record actual teacher IDs and sample counts. Respect the configured cumulative USD 5 cap across runs and retries. Prefer approved cached outputs if needed. Keep credentials local. Use public or synthetic prompts only.
- [ ] **D1-02 · 2 h · Prepare four small datasets.** Start with 32 accepted teacher examples and 16 independent, scored test prompts per domain. Deduplicate across splits before training. Freeze seeds, rubric, data hashes and existing evaluation gates. Use executable checks for code in an isolated harness, reference answers for technical QA and facts, and labeled claim elements for patents. Keep test answers out of training and model selection.
- [ ] **D1-03 · 4 h · Run technical QA end to end.** Override the default 30B backbone with a supported compact student. Estimate full size including embeddings, headers and unquantized tensors before training. Score the untouched student. Train a fresh LoRA specialist, record loss and checkpoint changes, then merge into a copy of the compact student. Identify response-based distillation when using teacher text. Use logit loss only with compatible distributions and token alignment.

  Export the complete model using SGFP4 v2. Inventory every tensor, shape and encoding, plus tokenizer and config revisions. Validate encoded matrices with `gnus-poc/quantize/sgfp4_decoder.py` against the [format specification](https://github.com/GeniusVentures/GeniusCognitiveSystem/blob/main/docs/architecture/sgfp4-format.md). Reload in a clean process with the original weights and adapters unavailable. Score the same held-out prompts before export and after reload. A reference reconstruction proves portability of the weights only. Record native device readiness separately.

**Stop before scaling** if the first model exceeds budget, lacks a working training path, fails integrity checks or cannot run from its export. Record the failing command, evidence, smallest fix and remaining time. Preserve the successful checkpoints. Report partial results as incomplete.

## Day 2 | Repeat and compare

- [ ] **D1-04 · 4 h · Repeat from the same clean student.** Run code, encyclopedic and patents sequentially using the proven recipe. Each requires independent training evidence and a distinct complete artifact. Reuse the harness and immutable inputs. Never count adapter files, copies or quantization variants as extra models.
- [ ] **D1-05 · 2 h · Check quality and cost.** Run the existing benchmark and SGFP4 regression gates per specialist. Report raw correct counts, changes from base to distilled and distilled to reloaded, failures and actual spend. Treat small samples as a smoke test. Flag any missing gate, regression or lack of demonstrated gain for review.
- [ ] **D1-06 · 2 h · Hand off a reproducible run.** Provide one replay command, pinned revisions, sanitized config, tests and a summary beside this plan. Store weights outside Git in approved storage. Include artifact locations, SHA-256 manifests, teacher provenance, timing, peak memory and device measurements or explicit unverified fields. Verify a clean reload for all four.

## Review checklist

| Specialist | Base /16 | Distilled /16 | Reloaded /16 | Complete MB | Integrity and quality gates | Artifact and manifest |
|---|---|---|---|---|---|---|
| qa_technical | pending | pending | pending | pending | pending | pending |
| code | pending | pending | pending | pending | pending | pending |
| encyclopedic | pending | pending | pending | pending | pending | pending |
| patents | pending | pending | pending | pending | pending | pending |

Close only after four complete, independently trained exports pass reload, integrity and configured quality gates with a reproducible report. Record negative results honestly. The four models form a catalog. Target 200–300 MB per complete ELM, maximum 300 MB. Count all required weights even when shared. Keep each deployment within 500 MFLOPs and 1 GB for one to three resident ELMs with about 100 MB reserved for inference and KV cache. Measure actual residency and compute before claiming device fit. Offline training and reference decoding do not establish device fit.

**Optional follow-up** Save bounded choice scores and verified labels when available for a later conformal calibration experiment. Reserve a separate calibration split for that work. Keep EGGROLL, new backends, router changes and production deployment outside this milestone.
