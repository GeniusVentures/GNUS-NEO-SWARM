# Roadmap: gnus-poc

## Overview

gnus-poc evolves from a fragile sequential training script into a hardened ELM training and distillation pipeline with benchmark-validated quality gates. The roadmap progresses through four phases: **hardening** (Phase 1, making the pipeline production-grade), **training quality** (Phase 2, KD convergence + evaluation + rules-based routing), **quantization** (Phase 3, SGFP4 dual-mode export), and **benchmark validation** (Phase 4, established suite scoring as quality gate).

Scope is bounded to what a Python training pipeline can prove. Distributed swarm execution, EGGROLL retraining, GAML memory, reputation/consensus, Tool Intermediary, and epistemic arbitration belong to the GNUS-NEO-SWARM C++ parent repo — not gnus-poc.

## Phases

- [x] **Phase 1: Pipeline Hardening** — Multi-teacher cascade with dual-backend API, subprocess pipeline execution, budget persistence, retry/circuit breaker, validated checkpoints
- [x] **Phase 2: Training & Distillation Quality** — KD convergence with temperature sweeping, valid LoRA adapters, evaluation metrics, rules-based specialist routing (completed 2026-06-21)
- [x] **Phase 3: FP4 Quantization & Artifact Integrity** — SGFP4 v2 adaptive macroblock quantization (4×4 to 64×64), Laplacian error analysis, quadtree layout, dual-mode + Log mode, provenance manifests (completed 2026-08-17)
- [x] **Phase 4: Benchmark Evaluation** — Established benchmark suite scoring as quality gate with manual feedback loop to distillation (completed 2026-08-17)
- [ ] **Phase 4.1: Teacher and trainer configuration** (D1-01, #116)
- [ ] **Phase 4.2: Specialist datasets** (D1-02, #117)
- [ ] **Phase 4.3: Technical QA export** (D1-03, #118)
- [ ] **Phase 4.4: Remaining specialist exports** (D1-04, #119)
- [ ] **Phase 4.5: Quality and cost evaluation** (D1-05, #120)
- [ ] **Phase 4.6: Reproducible handoff** (D1-06, #121)
- [ ] **Phase 5: PTDS v4 Specialist Distillation** — Teacher→Parent→Specialist 3-tier distillation, SGFP4 hybrid quantization, role-based specialist taxonomy

## POC-D1 | Four compact SGFP4 specialists

Shuki Zanyovka owns Phases 4.1 through 4.6. Phase 4.1 awaits review and verification. Allow two hands-on days. Use GLM-5.4 and DeepSeek V4 Pro as remote teachers. Select the student trainer through Python configuration (`training.backend`). Prove one real backend using Phases 2–4. Follow the [six-task plan and acceptance checklist](milestones/POC-D1-PLAN.md).

- [ ] Day 1 (D1-01 through D1-03) · Verify both teachers, cache approved examples, pin the compact student and budget, and test backend selection. Distill, export and independently reload technical QA.
- [ ] Day 2 (D1-04 through D1-06) · Repeat for code, encyclopedic and patents. Compare all four against baseline, verify SGFP4 quality gates and demonstrate replay without teacher calls.

## POC-D2 | Curiosity-Driven Active Distillation

**Planned** for Shuki Zanyovka after POC-D1 acceptance. Allow two hands-on days for one technical QA experiment. Follow the [four-task plan](milestones/POC-D2-PLAN.md), [architecture §9](Architecture.md#9-curiosity-driven-active-distillation) and [GitHub milestone](https://github.com/GeniusVentures/GNUS-NEO-SWARM/milestone/2).

- [ ] Freeze the D1 parent and evaluation sets, then rank student-generated questions against a seeded uniform control (#122, #123).
- [ ] Train and reload both SGFP4 candidates under matched budgets. Report learning gain, retention, cost and offline replay without changing D1 (#124, #125).

## POC-D3 | Embedding-Guided Knowledge Acquisition and Distillation

**Planned** for Shuki Zanyovka after D2 evidence review. Estimate two hands-on days. See the [D3 plan](milestones/POC-D3-PLAN.md), [Architecture §10](Architecture.md#10-embedding-guided-knowledge-acquisition-and-distillation) and [milestone 3](https://github.com/GeniusVentures/GNUS-NEO-SWARM/milestone/3).

- [ ] [#126](https://github.com/GeniusVentures/GNUS-NEO-SWARM/issues/126) and [#127](https://github.com/GeniusVentures/GNUS-NEO-SWARM/issues/127) · Freeze the technical QA pool, reuse approved embeddings and compare curiosity, embedding novelty and TURF batch coverage.
- [ ] [#128](https://github.com/GeniusVentures/GNUS-NEO-SWARM/issues/128) and [#129](https://github.com/GeniusVentures/GNUS-NEO-SWARM/issues/129) · Distill and reload three matched SGFP4 candidates. Measure retention and learning per dollar and training hour. Preserve D1 and D2.

## Phase Details

### Phase 1: Pipeline Hardening

**Goal**: The 7-stage training pipeline executes reliably end-to-end with multi-teacher cascade, dual-backend API (OpenAI + Anthropic), budget enforcement, retry with exponential backoff, circuit breaker protection, and validated checkpoints.
**Depends on**: Nothing (first phase)
**Requirements**: PIPE-01, PIPE-02, PIPE-03, TEACH-01, TEACH-02, TEACH-03, TEACH-04, TEACH-05
**Success Criteria** (what must be TRUE):

  1. Pipeline completes all 7 stages for all 5 specialist niches without unhandled errors, producing verifiable output artifacts at each stage.
  2. Multi-teacher cascade routes Level 1 (DSv4 Fast) always, escalating to domain-routed Level 2 when confidence below threshold. Benchmark table drives Level 2 selection.
  3. Both `openai` and `anthropic` API backends are functional — endpoint `apiType` determines which SDK is used per call.
  4. Pipeline checkpoints skip already-completed stages on re-run; `--from-stage` resumes from any stage; `--force` bypasses all checkpoints.
  5. Per-specialist YAML configs override global defaults at runtime; invalid configs produce descriptive error messages at load time.
  6. Budget cap stops all teacher API calls when cumulative spend exceeds the limit, with spend state persisted between runs.
  7. Retry with exponential backoff recovers from rate limits (429) and server errors (5xx); circuit breaker opens after consecutive failures and supports half-open recovery.
  8. Checkpoints validate stage outputs (file existence, content quality, schema) before marking complete — not just empty `.done` files.

**Plans**: 5 plans

Plans:

- [ ] 01-01-PLAN.md — Config layer: endpoints/models two-layer structure, benchmark table, ConfigLoader with validation and per-specialist overrides
- [ ] 01-02-PLAN.md — Multi-backend TeacherClient: OpenAI + Anthropic backend architecture with apiType dispatch
- [ ] 01-03-PLAN.md — Pipeline runner: subprocess execution, error-type handling, validated checkpoint system
- [ ] 01-04-PLAN.md — Multi-teacher cascade with benchmark routing, budget persistence, half-open circuit breaker
- [ ] 01-05-PLAN.md — Integration: update synthetic.py and distillation.py for new TeacherClient API

### Phase 2: Training & Distillation Quality

**Goal**: Knowledge distillation converges with configurable KD loss, temperature sweeping produces analysis data, specialist training produces valid LoRA adapters, evaluation persists metrics per run, and a rules-based router maps query patterns to specialists.
**Depends on**: Phase 1 (needs hardened pipeline and teacher client)
**Requirements**: DIST-01, DIST-02, DIST-03, TRAIN-01, TRAIN-02, TRAIN-03, ROUTE-01, ROUTE-02
**Success Criteria** (what must be TRUE):

  1. KD loss decreases over training steps and converges to below the configured `distill_loss_target` threshold.
  2. Temperature sweeping runs multiple distillation passes at configurable temperatures, producing per-temperature loss curves.
  3. Synthetic data passes quality checks: minimum length, no empty responses, deduplication by normalized text hash.
  4. LoRA adapter training produces loadable adapter weights that change inference behavior, with `training_metadata.json` recording loss and hyperparameters.
  5. Hyperparameters from YAML config are respected at runtime; invalid combinations produce clear validation errors.
  6. Model evaluation produces accuracy, perplexity, and latency metrics (mean/P95) persisted to `artifacts/evaluations/` per run.
  7. Rules-based router classifies queries by keyword/syntax patterns and selects appropriate specialists from YAML config.

**Plans**: 5 plans

Plans:

- [x] 02-01-PLAN.md — Config extensions: training convergence, eval gates, router config, per-specialist thresholds
- [x] 02-02-PLAN.md — Convergence tracking: ConvergenceTracker with plateau detection, two-tier stopping, sweep analysis
- [x] 02-03-PLAN.md — Training quality validation: AdapterValidator with multi-prong checks, post-training validation
- [x] 02-04-PLAN.md — Evaluation metrics & gating: MetricStore, ThresholdAdapter, auto-gating, trend analysis
- [x] 02-05-PLAN.md — Rules-based router: GQHSM-compatible state machine, YAML-driven rule engine, fallback chaining

### Phase 3: FP4 Quantization & Artifact Integrity

**Goal**: SGFP4 v2 adaptive macroblock quantization — variable block sizes (4×4 to 64×64) with encode-side Laplacian error analysis, quadtree layout, dual-mode per-block selection (FP4_AFFINE/T158_AFFINE + Log mode), and provenance manifests with integrity hashes.
**Depends on**: Phase 2 (needs trained and evaluated specialists to quantize)
**Requirements**: QUANT-01, QUANT-02, QUANT-03
**Success Criteria** (what must be TRUE):

  1. Encoder supports adaptive macroblock hierarchy (64×64 → 32×32 → 16×16 → 8×8 → 4×4) with encode-side Laplacian-weighted error to select block size per region.
  2. 64×64 superblock container with layout enum (0-5): one 64×64, four 32×32s, sixteen 16×16s, sixty-four 8×8s, mixed quadtree, full 4×4 stamps.
  3. Both FP4_AFFINE and T158_AFFINE modes evaluated per block; mode flag (bit 0 of offset) set correctly. Log mode (bit 1) supported per PTDS v4 §6.
  4. Payload scales with block area — not fixed 2048 bytes. 4×4 FP4 = 8 bytes, 64×64 FP4 = 2048 bytes.
  5. Variable effective bitrate: typical average ~2.7-3.3 bpw (vs fixed 4.0 bpw in v1).
  6. Error tolerance thresholds per macroblock size, configurable in pipeline.yaml.
  7. Quantization results feed back into Phase 2 evaluation gating to identify distillation paths that map well to SGFP4.
  8. Model manifest records source model identity, adapter identity, quantization parameters, encoder version, timestamp, and content hash for integrity verification.

**Plans**: 3/3 plans complete

Plans:

- [x] 03-01-PLAN.md — SGFP4 v2 encoder core: Laplacian pyramid, adaptive macroblock quadtree, layout enum, variable payload, per-block header
- [x] 03-02-PLAN.md — Config & checkpoint extensions: pipeline.yaml error thresholds, ConfigLoader validation, CheckpointValidator v2 checks
- [x] 03-03-PLAN.md — Evaluation integration: MetricStore SGFP4 dimensions, Benchmarker SGFP4 auto-gating

### Phase 4: Benchmark Evaluation

**Goal**: Quantized specialist models are scored against established benchmark suites (MMLU, HumanEval, GSM8K, domain-specific) as a quality gate. Failed benchmarks feed back into distillation strategy refinement.
**Depends on**: Phase 3 (needs quantized models to benchmark)
**Requirements**: BMARK-01, BMARK-02, BMARK-03
**Success Criteria** (what must be TRUE):

  1. Each quantized specialist runs against its domain-relevant benchmark suite and produces structured scores.
  2. Benchmarks act as a quality gate — models below configurable thresholds are flagged for distillation refinement.
  3. Benchmark results persist with model identity, quantization config, and timestamp for trend analysis across runs.
  4. Failed benchmarks produce actionable feedback (which categories underperformed, by how much) to guide manual distillation strategy adjustments.

**Plans**: 4/4 plans complete

- [x] 04-01-PLAN.md
- [x] 04-02-PLAN.md
- [x] 04-03-PLAN.md
- [x] 04-04-PLAN.md

### Phase 4.1: Teacher and trainer configuration

**Goal**: Verify teacher access, the pinned student and independent Python backend selection before generation.
**Depends on**: Phase 4
**Requirements**: D1-01
**Success Criteria** (what must be TRUE):

  1. Both teacher IDs, provider mappings, usage rights, storage and Apple Silicon readiness have evidence.
  2. Tests prove lazy backend selection, rejection before paid calls, profile isolation and cumulative $5 enforcement.

**Plans**: 1 plan

- [x] 04.1-01-PLAN.md (implementation recorded, acceptance pending)

[D1-01 context](phases/04.1-teacher-and-trainer-configuration/04.1-CONTEXT.md) · [Issue #116](https://github.com/GeniusVentures/GNUS-NEO-SWARM/issues/116)

### Phase 4.2: Specialist datasets

**Goal**: Freeze approved training data and independent tests for all four domains.
**Depends on**: Phase 4.1
**Requirements**: D1-02
**Success Criteria** (what must be TRUE):

  1. Each domain has 32 accepted examples and 16 disjoint scored tests with frozen hashes and rubric.
  2. Both teachers have traceable costs and provenance. Verify specialist prompt lookup before generation.

**Plans**: TBD

Run `/gsd-plan-phase 4.2 --ws poc` after Phase 4.1 passes.

[D1-02 context](phases/04.2-specialist-datasets/04.2-CONTEXT.md) · [Issue #117](https://github.com/GeniusVentures/GNUS-NEO-SWARM/issues/117)

### Phase 4.3: Technical QA export

**Goal**: Train, merge, export and independently reload one technical QA specialist.
**Depends on**: Phase 4.2
**Requirements**: D1-03
**Success Criteria** (what must be TRUE):

  1. The dispatcher, MLX checkpoint resume and merged weights work on real hardware.
  2. The complete SGFP4 package passes integrity and clean reload with matched scores recorded. Hold scaling on failure.

**Plans**: TBD

Run `/gsd-plan-phase 4.3 --ws poc` after Phase 4.2 passes.

[D1-03 context](phases/04.3-technical-qa-export/04.3-CONTEXT.md) · [Issue #118](https://github.com/GeniusVentures/GNUS-NEO-SWARM/issues/118)

### Phase 4.4: Remaining specialist exports

**Goal**: Produce distinct code, encyclopedic and patent specialists from the same clean base.
**Depends on**: Phase 4.3
**Requirements**: D1-04
**Success Criteria** (what must be TRUE):

  1. Three separate runs use fresh adapters and optimizers with frozen inputs.
  2. Each complete export has independent evidence and passes clean reload.

**Plans**: TBD

Run `/gsd-plan-phase 4.4 --ws poc` after Phase 4.3 passes.

[D1-04 context](phases/04.4-remaining-specialist-exports/04.4-CONTEXT.md) · [Issue #119](https://github.com/GeniusVentures/GNUS-NEO-SWARM/issues/119)

### Phase 4.5: Quality and cost evaluation

**Goal**: Measure quality, integrity and spend, including a cache-only replay.
**Depends on**: Phase 4.4
**Requirements**: D1-05
**Success Criteria** (what must be TRUE):

  1. Each domain has raw baseline, distilled and reloaded results against configured gates.
  2. Replay with API disabled makes no paid calls and missing cache entries fail clearly.

**Plans**: TBD

Run `/gsd-plan-phase 4.5 --ws poc` after Phase 4.4 passes.

[D1-05 context](phases/04.5-quality-and-cost-evaluation/04.5-CONTEXT.md) · [Issue #120](https://github.com/GeniusVentures/GNUS-NEO-SWARM/issues/120)

### Phase 4.6: Reproducible handoff

**Goal**: Deliver four independently reloadable packages and a reproducible report.
**Depends on**: Phase 4.5
**Requirements**: D1-06
**Success Criteria** (what must be TRUE):

  1. All four exports pass the milestone checklist with hashes, storage references and replay instructions.
  2. Report actual device measurements or label them unverified. Keep weights outside Git.

**Plans**: TBD

Run `/gsd-plan-phase 4.6 --ws poc` after Phase 4.5 passes.

[D1-06 context](phases/04.6-reproducible-handoff/04.6-CONTEXT.md) · [Issue #121](https://github.com/GeniusVentures/GNUS-NEO-SWARM/issues/121)

### Phase 5: PTDS v4 Specialist Distillation

**Goal**: Implement Teacher→Parent→Specialist 3-tier distillation per PTDS v4 §3, support SGFP4 hybrid quantization, and introduce role-based specialist taxonomy.
**Depends on**: Phase 4 (needs benchmark-validated specialists from MLX pipeline to compare against)
**Requirements**: TBD (to be defined in discuss-phase)
**Success Criteria** (what must be TRUE):

  1. The configured trainer produces a reproducible LoRA checkpoint that can resume training on the same backend.
  2. 3-tier distillation pipeline: Teacher → Parent (7-13B) → Specialist (0.2-3B) with KL divergence loss.
  3. SGFP4 hybrid quantization (FP4/Ternary + Log mode) produces compliant export artifacts.
  4. Role-based specialists (Planner, Solver, Verifier, Arbiter, Refiner) replace or complement domain specialists.
  5. Backend-agnostic training abstraction (TrainingBackend) enables config-driven dispatch.

**Plans**: 3 plans

## Progress

**Execution Order:**
Phases execute in numeric order: 1 -> 2 -> 3 -> 4 -> 4.1 -> 4.2 -> 4.3 -> 4.4 -> 4.5 -> 4.6 -> 5

| Phase | Plans Complete | Status | Completed |
|-------|----------------|--------|-----------|
| 1. Pipeline Hardening | 5/5 | Shipped | PR #75 |
| 2. Training & Distillation Quality | 5/5 | Shipped | PR #76 |
| 3. FP4 Quantization & Artifact Integrity | 3/3 | Complete   | 2026-08-17 |
| 4. Benchmark Evaluation | 4/4 | Complete   | 2026-08-17 |
| 4.1. Teacher and trainer configuration | 1/1 | Pending verification | - |
| 4.2. Specialist datasets | 0/? | Not started | - |
| 4.3. Technical QA export | 0/? | Not started | - |
| 4.4. Remaining specialist exports | 0/? | Not started | - |
| 4.5. Quality and cost evaluation | 0/? | Not started | - |
| 4.6. Reproducible handoff | 0/? | Not started | - |
| 5. PTDS v4 Specialist Distillation | 0/? | Not started | - |

## Scope Boundaries

**In scope (gnus-poc v1):**

- Multi-teacher cascade (DSv4 Fast → domain-routed Level 2)
- Dual-backend teacher API (OpenAI + Anthropic SDKs)
- 7-stage pipeline execution with validated checkpoints
- Budget enforcement, retry, circuit breaker
- Knowledge distillation with KD loss + temperature sweeping
- LoRA specialist training with MLX
- Model evaluation metrics (accuracy, perplexity, latency)
- Rules-based specialist routing (YAML config)
- SGFP4 quantization export with dual-mode selection
- Benchmark evaluation gate (MMLU, HumanEval, GSM8K, domain suites)

**Deferred to parent repo (GNUS-NEO-SWARM C++):**

- EGGROLL swarm retraining and evolutionary optimization
- GAML agentic memory layer
- Reputation-weighted consensus
- Distributed swarm execution (libp2p, IPFS-lite)
- Tool Intermediary / secure agent architecture
- Epistemic arbitration / GQHSM
- Hierarchical Critical Thinking Specialists (HCTS)
- Multi-node beehive aggregation
