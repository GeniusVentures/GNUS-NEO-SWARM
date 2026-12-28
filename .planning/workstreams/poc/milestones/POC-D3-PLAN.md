---
milestone: POC-D3
workstream: poc
owner: Shuki Zanyovka
status: planned
depends_on: [POC-D2]
---

# POC-D3 | Embedding-Guided Knowledge Acquisition and Distillation

[Milestone 3](https://github.com/GeniusVentures/GNUS-NEO-SWARM/milestone/3) · [Project 5](https://github.com/orgs/GeniusVentures/projects/5) · [Architecture §10](../Architecture.md#10-embedding-guided-knowledge-acquisition-and-distillation) · [Roadmap](../ROADMAP.md)

**Owner** Shuki Zanyovka (@shuki-zanyovka). Estimate two hands-on days (16 hours), excluding unattended compute. Start after [D2](POC-D2-PLAN.md) closes with reproducible evidence in [#125](https://github.com/GeniusVentures/GNUS-NEO-SWARM/issues/125). A negative result is acceptable. Missing evidence blocks the start. Keep [D1](POC-D1-PLAN.md) and D2 immutable, including datasets, scores, models and acceptance rules. Write all outputs under new D3 run IDs.

**Question** Does reusing existing embeddings improve verified technical QA learning per dollar and per training hour? Does TURF add value beyond independent ranking? Run one round on the same accepted D1 technical QA parent. Keep the historical D2 results as context only.

## Frozen comparison

- Use the three selectors in Architecture §10. A repeats curiosity ranking, B adds embedding novelty and C optimizes TURF reach and frequency. Use the same four exploratory questions plus twelve selected questions per arm. Start with at least 64 eligible proposals across source families. Limit each family to four slots. Sample exploration subject to feasibility.
- Keep discovery, training, calibration and final audit families separate. Use 32 new target and 32 new retention cases. Freeze their hashes and rubrics before selection. Seal scores until all candidates are frozen. Never rank questions against the audit embeddings.
- Pin the trainer, seed, step count, replay subset and SGFP4 profile. Freeze equal token and spend ceilings before calls. Use the same GLM-5.4 and DeepSeek V4 Pro allocation rule. Within the configured USD 5 aggregate ceiling reserve at most one third per arm including retries. Use authorized cached examples first. Do not draw on D1 or D2 budgets or increase the cap.
- Charge shared responses once in actual spend and at the same reference rate per arm for comparison. Record rejections and replacements. Match accepted counts to the smallest arm using frozen ordering. Label shortfalls inconclusive and stop if any arm has no usable examples.
- Keep index construction, TURF optimization and training offline on the training host. Each complete ELM must fit within 300 MB, targeting 200–300 MB. Respect 500 MFLOPs and 1 GB per device for one to three resident experts with about 100 MB for inference and KV cache. Report unsupported or unmeasured device results explicitly.

## Tasks in order

- [ ] **[D3-01 · #126](https://github.com/GeniusVentures/GNUS-NEO-SWARM/issues/126) · Freeze the comparison and build a reusable embedding index** (4 h)

  After #125, verify the D1 parent and D2 report. Snapshot both earlier runs read-only. Freeze at least 64 eligible technical QA proposals plus new disjoint target and retention tests. Record sources, rights, hashes, seeds, scorer, teacher allocation and costs before selection.

  Reuse approved vectors by content hash and embedding configuration. Recompute misses only from authorized inputs. Test incompatible revisions, duplicate IDs, split leakage and near-identical questions with opposite answers. Deliver the index manifest, hit rate, build time and a reproducible gap inventory.

- [ ] **[D3-02 · #127](https://github.com/GeniusVentures/GNUS-NEO-SWARM/issues/127) · Compare curiosity ranking, embedding novelty and TURF selection** (4 h)

  Build the audited candidate-to-gap matrix and implement all three selectors in Architecture §10. Use four common exploration slots and twelve selected slots per arm. Solve weighted maximum coverage offline with the frozen frequency tie-break and common budget constraints. Save selected IDs, ordered reserves, overlap and solver status.

  Test duplicate coverage, zero-cost inputs, deterministic ties, infeasible budgets and a rare gap. Compare a small exact fixture with exhaustive enumeration. Freeze manifests before teacher calls and keep held-out cases out of the index.

- [ ] **[D3-03 · #128](https://github.com/GeniusVentures/GNUS-NEO-SWARM/issues/128) · Distill three matched technical QA candidates and reload SGFP4** (5 h)

  Use the frozen selection manifests. Obtain verified GLM-5.4 and DeepSeek V4 Pro answers with the same teacher mix and budget per arm. Cache shared answers once and account for logical and actual spend separately. Match accepted counts, token limits, steps and retention replay.

  Run the same response-distillation objective through the configured Python trainer from three independent copies of the accepted D1 parent. Export and independently reload each complete SGFP4 v2 package. Verify hashes, corruption handling and device limits. Preserve all original checkpoints.

- [ ] **[D3-04 · #129](https://github.com/GeniusVentures/GNUS-NEO-SWARM/issues/129) · Measure verified learning per dollar and training hour** (3 h)

  Score the parent and three frozen reloads on 32 fresh target and 32 retention cases. Report paired outcomes, unique reach, repeat coverage, cache savings, learning per teacher dollar and training hour, selection overhead and peak memory. Apply the plan’s decision rule and explain losses or ties.

  Replay offline with teacher access disabled. Verify D1 and D2 hashes are unchanged. Deliver the results table, manifests and replay command in POC-D3-SUMMARY.md. No automatic promotion.

## Decision record

| Reloaded model | Target /32 | Retention /32 | Reach / repeat | Logical teacher USD | Training hours | Net gain / USD | Net gain / hour |
| --- | --- | --- | --- | --- | --- | --- | --- |
| D1 parent | pending | pending | n/a | n/a | n/a | n/a | n/a |
| A · Curiosity | pending | pending | pending | pending | pending | pending | pending |
| B · Embedding novelty | pending | pending | pending | pending | pending | pending | pending |
| C · TURF | pending | pending | pending | pending | pending | pending | pending |

Net gain equals new correct target answers minus previously correct answers lost relative to the parent. Divide by logical teacher dollars and by measured training hours separately. Report zero denominators as unavailable. Include actual total spend and end-to-end time including indexing, selection, validation and export. Report paired changes for B versus A and C versus B.

Recommend a larger TURF trial only if C beats the parent, A and B on target count, preserves at least parent retention, improves at least one efficiency measure over B without reducing the other, and passes all budget and quality gates. Report B separately if novelty alone wins. Treat ties, missing measurements or reduced samples as inconclusive. Close on reproducible evidence, including negative findings. Do not promote any candidate automatically.
