---
milestone: POC-D2
workstream: poc
owner: Shuki Zanyovka
status: planned
depends_on: [POC-D1]
---

# POC-D2 | Curiosity-Driven Active Distillation

[GitHub milestone 2](https://github.com/GeniusVentures/GNUS-NEO-SWARM/milestone/2) · [Project 5](https://github.com/orgs/GeniusVentures/projects/5) · [Architecture §9](../Architecture.md#9-curiosity-driven-active-distillation) · [Roadmap](../ROADMAP.md)

**Owner** Shuki Zanyovka. Estimate two working days, 16 hands-on hours plus unattended compute. Begin after acceptance of [POC-D1](POC-D1-PLAN.md) and [#121](https://github.com/GeniusVentures/GNUS-NEO-SWARM/issues/121). If the trainable parent, lineage or evidence is missing, record the blocker. Leave D1 files, weights, scores, issues and acceptance criteria unchanged.

**Question** At equal budgets, does ranking student-generated technical QA questions improve the reloaded expert more than sampling them uniformly? Limit this pilot to one specialist and one round. The other three specialists remain untouched.

## Comparison protocol

| Control | Pilot setting |
|---|---|
| Starting point | Same accepted D1 technical QA trainable checkpoint and replay subset. Keep its SGFP4 package as the baseline. |
| Discovery | Aim for at least 64 eligible student proposals across distinct source families. Exclude all held-out and calibration material. |
| Selection | Draw 16 per arm. Active selects 12 ranked and 4 random from the remainder. Control draws 16 uniformly without replacement. Log overlap. |
| Supervision | Use the same seeded teacher allocation, review rules and token ceilings per arm. Reserve up to USD 2.50 per arm within a separate D2 ceiling of USD 5 including retries. Check access and spend before calls. |
| Training | Freeze ordered reserve lists before labeling. Replace rejected prompts only within budget. Match accepted counts to the smaller arm, record shortfalls and keep the same token, step, replay and seed settings. Stop if either arm has no usable examples. |
| Evaluation | Freeze 32 new target and 32 new retention prompts before selection. Score each model on identical cases under a fixed rubric. Keep audit results sealed until both candidates are frozen. |
| Deployment | Follow Architecture §§1 and 5. Cap each complete ELM at 300 MB. Preserve 500 MFLOPs and 1 GB per device for one to three resident experts with about 100 MB for inference and KV cache. |

## Tasks in order

- [ ] **[D2-01 · #122](https://github.com/GeniusVentures/GNUS-NEO-SWARM/issues/122) · Freeze the technical QA comparison and protect D1** (3 h)

  Verify that all four D1 exports passed the review in #121. Record immutable package and trainable parent hashes. Create isolated D2 run directories. Pin the student, tokenizer, trainer, SGFP4 profile, seeds, scoring rubric, teacher mix and budgets before the first teacher call.

  Prepare a public or synthetic discovery pool and separate, unseen target and retention tests. Keep source families disjoint from training, D1 tests and each other. Record hashes and the D1 parent's scores. Reject overlap and verify that a failed run cannot overwrite D1.

- [ ] **[D2-02 · #123](https://github.com/GeniusVentures/GNUS-NEO-SWARM/issues/123) · Rank student knowledge gaps and generate targeted questions** (4 h)

  Probe the frozen student. Log verified failures, confident mistakes, disagreement and uncertainty when available. Generate focused question variants from discovery cases, deduplicate them and reject irrelevant, private or unscorable prompts. Keep the original failure and rationale for each question.

  Use the architecture's ranking rule and reserve an exploration sample. Draw a seeded uniform control from the same eligible pool. Freeze both lists before asking either teacher. Test deterministic ranking, duplicate rejection, missing confidence and high-confidence errors. Do not use test labels to select examples.

- [ ] **[D2-03 · #124](https://github.com/GeniusVentures/GNUS-NEO-SWARM/issues/124) · Verify teacher answers and train matched SGFP4 candidates** (5 h)

  Use GLM-5.4 and DeepSeek V4 Pro with the same allocation policy for both lists. Validate against references, quarantine conflicts and cache approved examples with provenance. Enforce equal caps and the combined spend ceiling across retries. Report accepted counts, rejected rows and costs.

  Train two isolated copies of the same accepted D1 technical QA checkpoint with equal example counts, token and step budgets and identical retention replay. Use the configured Python backend. Export both to SGFP4 v2 and independently reload each without original weights. Reject fixtures, broken lineage and oversized packages.

- [ ] **[D2-04 · #125](https://github.com/GeniusVentures/GNUS-NEO-SWARM/issues/125) · Measure learning, retention and cost and replay offline** (4 h)

  Score the parent and both reloaded candidates on frozen unseen target and retention sets. Report paired wins, losses, ties, raw totals, regressions, teacher calls and tokens, spend, cache hits, training time, package size and device evidence. Distinguish reference reload from device validation.

  Replay with teacher calls disabled and verify the original four D1 hashes. Publish the sanitized recipe, one replay command, manifests, failure examples and a recommendation beside the plan. Report a negative or inconclusive result honestly. Keep promotion and live EGGROLL updates out of scope.

## Decision and handoff

| Reloaded model | Target correct /32 | Retention correct /32 | Accepted examples | Logical USD | Package MB | Integrity and quality |
|---|---|---|---|---|---|---|
| D1 parent | pending | pending | n/a | n/a | pending | pending |
| Uniform | pending | pending | pending | pending | pending | pending |
| Active | pending | pending | pending | pending | pending | pending |

Recommend a larger repeat only if active beats both uniform and parent on target correct count, matches or exceeds parent retention, stays within budget and passes all applicable D1 gates. A tie or reduced sample is inconclusive. Record regressions and failed gates explicitly. Small counts support a pilot decision only. Never promote automatically.

Close the experiment when the comparison, cost ledger, paired outcomes, package hashes, immutable D1 check and offline replay evidence are reproducible. A valid negative result can close D2. Missing evidence or a blocked run remains incomplete. Save the report as `POC-D2-SUMMARY.md` beside this plan and keep weights outside Git.
