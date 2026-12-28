# PoC architecture | Compact expert training and SGFP4 delivery

**Scope** · GNUS-NEO-SWARM / gnus-poc · [Roadmap](ROADMAP.md) · [Requirements](REQUIREMENTS.md) · [POC-D1 plan](milestones/POC-D1-PLAN.md)

The Python pipeline turns verified teaching examples into compact Expert Language Models (ELMs). A successful run produces a complete SGFP4 package that a clean process can load and score, plus the training evidence needed to improve or roll back that model later.

This reconstruction preserves the [May 27 research](https://github.com/GeniusVentures/GNUS-NEO-SWARM/blob/c10223071a2fb1dd78a60d09c5bf4817f9da8e48/.planning/research/ARCHITECTURE.md) decisions on source data, synthetic examples, YAML configuration, stage boundaries and separate training and deployment artifacts. The current runner determines the implementation baseline. POC-D1 governs the first experiment. GCS specifications govern format, judgment and promotion contracts. The design below describes required behavior unless it explicitly identifies existing code or a follow-up.

## 1. What the first run must prove

Shuki Zanyovka owns [#116–121](https://github.com/GeniusVentures/GNUS-NEO-SWARM/issues?q=is%3Aissue%20POC-D1). Allow 16 hands-on hours across two days and record unattended compute separately. Prove technical QA first. Stop before training the other three if the first export exceeds budget, fails integrity checks or cannot answer from its own package.

| Work | Evidence required |
|---|---|
| [#116](https://github.com/GeniusVentures/GNUS-NEO-SWARM/issues/116) Configure | Both teachers, one compact student, a tested trainer selector and a cost and size estimate |
| [#117](https://github.com/GeniusVentures/GNUS-NEO-SWARM/issues/117) Prepare | Four frozen datasets with provenance, split hashes and scoring rules |
| [#118](https://github.com/GeniusVentures/GNUS-NEO-SWARM/issues/118) Prove | Technical QA scores for the original student, merged student and independently reloaded SGFP4 package |
| [#119](https://github.com/GeniusVentures/GNUS-NEO-SWARM/issues/119) Repeat | Separate code, encyclopedic and patents runs from the same clean base |
| [#120](https://github.com/GeniusVentures/GNUS-NEO-SWARM/issues/120) Verify | Quality gates, size, cost and replay with teacher access disabled |
| [#121](https://github.com/GeniusVentures/GNUS-NEO-SWARM/issues/121) Deliver | Four complete packages, manifests, sanitized profiles, one replay command and the review table |

The four models form a catalog. Each device hosts one to three experts within **500 MFLOPs and 1 GB total memory**. Target **200–300 MB per complete expert**, maximum 300 MB. Reserve about 100 MB for inference and KV cache. Account for resident weights, runtime allocations, temporary buffers and cache together. Reduce residency if the measured peak exceeds the limit. Record the workload, context length, operation count and peak memory for each tested configuration. A desktop reload alone leaves device fit unverified.

## 2. Existing code and gaps

The [runner](../../../gnus-poc/pipeline/runner.py) launches seven subprocess stages per specialist. Its [checkpoint validator](../../../gnus-poc/pipeline/checkpoint.py) supports recovery. The following observations refer to the [develop snapshot reviewed for this reconstruction](https://github.com/GeniusVentures/GNUS-NEO-SWARM/tree/15345eb3f79adc97b74d626eeb0dad3eed0ca6d0/gnus-poc). A successful subprocess exit alone cannot establish model quality.

| Stage | Existing entry point under gnus-poc | Required handoff |
|---|---|---|
| data_prep | [prepare_datasets.py](../../../gnus-poc/data/scripts/prepare_datasets.py) | Approved source records, domain and stable source IDs |
| synthetic_data | [synthetic.py](../../../gnus-poc/distill/synthetic.py) | The CLI enables the legacy cascade. Apply the run profile and persist verified teacher examples. |
| dedup | [dedup.py](../../../gnus-poc/training/dedup.py) | Remove duplicates and isolate related records before freezing splits. |
| train | [train_specialists_mlx.py](../../../gnus-poc/training/train_specialists_mlx.py) | The runner calls MLX directly. Dispatch through the configured trainer and capture real checkpoints. |
| evaluate | [evaluator.py](../../../gnus-poc/eval/evaluator.py) | The CLI counts samples and writes zero metrics. Run inference and save predictions with scored evidence. |
| distill | [distillation.py](../../../gnus-poc/distill/distillation.py) | The CLI writes a placeholder infinite loss. Record the actual training objective and measured loss. |
| quantize | [fp4_exporter.py](../../../gnus-poc/quantize/fp4_exporter.py) | The CLI exports a random 512 × 512 matrix. Connect the tensor encoder to real merged weights and package the whole model. |

Keep synthetic fixtures in tests. Reject missing predictions, nonfinite losses, empty model references and fixture weights on the delivery path. Tie each result to its input hashes. A genuine score of zero remains valid when per-example evidence supports it.

## 3. Configuration and teacher data

Resolve [pipeline defaults](../../../gnus-poc/config/pipeline.yaml), specialist settings and run overrides in that order. Validate the effective settings once, record a sanitized copy and pass the same revision to every stage. Resolve paths from the project root. Keep credentials in the local environment.

The shared defaults still reference a 30B base, GLM-5.2 and a Fast-first cascade. POC-D1 overrides those choices without altering other runs. The following YAML illustrates the intended configuration contract. The implementation must validate each field before use.

```yaml
models:
  glm-5.4:
    endpoint: litellm
    model_id: glm-5.4
  deepseek-v4-pro:
    endpoint: litellm
    model_id: deepseek-v4-pro
teacher:
  budget_cap_usd: 5.0
  cascade: false
  cache_only: false
training:
  backend: mlx
  base_model: "<pinned compact student revision>"
  objective: response_distillation
```

The example uses the existing LiteLLM endpoint. Map both IDs to approved provider configurations and verify the actual models returned. Check model IDs, permission to train on outputs, storage and trainer availability before paid generation. Replace the student placeholder and reject unresolved references. Keep teacher choice independent of hardware. No local 30B model or intermediate parent is required for POC-D1.

1. **Build prompts.** Use public or synthetic inputs. Supplement grounded domain examples with teacher demonstrations. Keep private records out of remote requests.
2. **Generate and verify.** Use both GLM-5.4 and DeepSeek V4 Pro across the experiment. Record the teacher per example. Choose the primary by domain evidence and use the other for ambiguous cases within budget. Prefer executable checks or trusted references over teacher agreement. Quarantine unresolved disagreements.
3. **Control spend.** Extend the [teacher client](../../../gnus-poc/distill/teacher.py) budget, retry and circuit-breaker behavior across both providers. Persist cumulative spend across domains, restarts and retries. Stop before a request could exceed USD 5. Never silently substitute another teacher.
4. **Cache and freeze.** Key responses by provider, actual model revision where available, prompt and template hashes, and generation settings. Store provenance, review outcome, cost and content hash separately from credentials. Freeze accepted records in a versioned dataset. Replaying with network access disabled must fail clearly on a cache miss and incur zero teacher charges.
5. **Separate evidence.** Start with 32 accepted examples and 16 independently scored test prompts per domain. Group source variants together and deduplicate across splits. Keep training, tuning, optional calibration and final testing disjoint. Use isolated execution for code, reference answers for technical QA and facts, and labeled claim elements for patents. These small tests establish pipeline behavior only.

## 4. Training and recovery

Python owns orchestration, data, evaluation and export. A narrow `TrainingBackend` owns hardware-specific model loading, LoRA updates, checkpoint save and resume, and merging into a copy of the pinned student. Select it through `training.backend` and import only the requested implementation. Use MLX on Apple Silicon first. A test adapter proves dispatch and failure handling. One real backend satisfies this milestone.

| Boundary | Contract |
|---|---|
| Preflight | Resolve the student, tokenizer, template, LoRA targets and backend versions. Estimate full package size before generating data. Reject unavailable trainers without fallback. |
| Train | Consume immutable examples, a pinned base, seed and hyperparameters. Return measured loss history, validation results, adapter identity and checkpoint references. |
| Resume | Verify data, base, tokenizer, config and backend compatibility. Restore step, optimizer, scheduler and random state where supported. Otherwise start a new run with explicit lineage. |
| Merge | Preserve the source checkpoint and adapter. Emit named tensors with shapes, dtypes, tied-weight relationships and the model configuration for export. |

For response distillation, the student learns from approved teacher answers during training. Score the untouched base first. The later distill stage records the training evidence without a second update. Use a separate logit-based loss only when distributions, vocabulary mapping and token positions are compatible. Sparse API log probabilities alone do not establish compatibility. If any later stage changes weights, evaluate the resulting checkpoint again before export.

Start each D1 specialist with fresh adapter and optimizer state. Publish a stage result only after validation. On restart, reuse results only when all relevant input hashes match. A trainer change can reuse the frozen examples but requires fresh training unless checkpoint compatibility is proven. An encoder change requires a new export, reload, evaluation and calibration check.

## 5. SGFP4 v2 and acceptance

Follow [GCS §22](https://github.com/GeniusVentures/GeniusCognitiveSystem/blob/main/docs/architecture/sgfp4-format.md) for encoding and decoding. Keep resumable checkpoints under the model store and immutable delivery packages under the artifact store. Keep weights outside Git. The Python-to-MNN handoff consists of versioned artifacts and test vectors.

1. Inventory every required tensor. Encode eligible matrices with adaptive v2 enabled, using the specified quadtree, layout, padding, packing and per-block FP4_AFFINE or T158_AFFINE mode. Preserve exact shapes and record any unquantized tensors. Include embeddings, output head, normalization values, tokenizer and model configuration. Resolve tied references within the package.
2. Record the specialist, parent and merged checkpoint hashes, adapter, dataset, trainer, tokenizer, encoder version, thresholds and tensor index in the manifest. Include offsets, lengths, reconstruction metadata, per-file SHA-256 hashes and total package bytes. Reject missing, overlapping or out-of-bounds payloads except declared shared references.
3. Check golden vectors and compare the runtime decoder against the [independent reference decoder](../../../gnus-poc/quantize/sgfp4_decoder.py) for identical bytes and shapes. Check reconstruction error against the original weights separately. Reject corruption and unsupported modes. Report reference-only tests separately from native MNN results.
4. Reload from the package in a clean process without the base weights, training checkpoints or adapter files. Score the same frozen prompts with the same decoding policy for the base, merged and reloaded models. Save raw results, deltas, latency, peak memory, effective bits per weight, ternary ratio and reconstruction error.
5. Apply the configured specialist floors, benchmark composite and mandatory SGFP4 regression checks. Preserve gate names and units, including the existing `sfgp4_regression` spelling in YAML. Report warnings, failed checks and missing evidence separately. A missing measurement cannot pass. Report all four results in the milestone table, including regressions and cases with no observed benefit.

## 6. Conformal prediction for bounded decisions

**Follow-up experiment.** Save eligible choice scores and verified outcomes during D1. Calibration and live routing remain outside D1 acceptance. Use the [GCS EJM contract](https://github.com/GeniusVentures/GeniusCognitiveSystem/blob/main/docs/architecture/model-and-router.md) for bounded choices such as a primary expert label. A case requiring several experts needs its own target definition and evaluation.

Freeze the deployed scorer, candidate set and decision policy before calibration. On a separate representative split of `n` verified examples, compute `s = 1 - p(true label)`. Choose an error rate `alpha` in advance. Take the one-based order statistic `k = ceil((n + 1) * (1 - alpha))` of the sorted scores. If `k > n`, use an infinite threshold and flag insufficient evidence. Include every candidate whose score is at or below the threshold. For example, 16 examples at 95% target coverage yield rank 17 and the full set. Keep the 16 D1 test items untouched.

| Result | Advisory routing response |
|---|---|
| One candidate | Propose the route subject to policy and verification. |
| Two or three | Consult eligible experts within the compute and privacy budget, or clarify ambiguous intent. |
| Empty, over budget or more than three | Seek evidence, clarify, decompose or abstain. Preserve the original set in the trace. |

Under exchangeability, [split conformal prediction](https://arxiv.org/abs/2107.07511) targets marginal inclusion of the correct label. It gives no per-answer factual guarantee. Truncating the set or filtering routes can lose coverage. Measure original coverage, effective routing errors, subgroup misses, set sizes, abstentions, calls and latency separately. Deterministic services retain authority over permissions and side effects.

Bind calibration to the exact model, adapter, quantization, tokenizer, scoring rule, candidate vocabulary, target population and split hash. On drift or a mismatch, fall back to the ordinary verification policy until recalibration. Use fresh calibration data after model selection and an untouched audit set for reporting.

## 7. Preserve EGGROLL learning across teacher updates

D1 records a reproducible starting point. [EGGROLL](https://github.com/GeniusVentures/GeniusCognitiveSystem/blob/main/docs/architecture/eggroll-swarm-retraining.md) owns evolutionary retraining. [Cognitive evolution control](https://github.com/GeniusVentures/GeniusCognitiveSystem/blob/main/docs/architecture/cognitive-evolution-control.md) governs replay and promotion. A new teacher creates a candidate branch. Keep the accepted specialist available throughout the experiment.

| Change | Continuity rule |
|---|---|
| New teacher or corrected examples, same compatible student | Branch from the accepted trainable checkpoint with its evolved changes applied once. Mix verified new examples with approved historical replay. Compare against the accepted model and a fresh-base control. |
| New architecture, tokenizer, tensor layout or incompatible adapter | Preserve the old lineage. Recompile semantic examples for the new student and transfer verified behavior by distillation. Start a new evolution history and revalidate retained skills. |
| New SGFP4 encoding only | Re-export the same trainable checkpoint. Repeat integrity, task, device and calibration checks. Keep the prior package available for rollback. |

**Retain two kinds of evidence.** Preserve the accepted trainable weights or exact base plus ordered deltas, merge status, adapter and head versions, generation, perturbation seeds, rank, scale, algorithm version, task shards, fitness definitions, results and acceptance history. Seeds alone cannot restore learning without the matching starting state and update history. Keep optimizer state separate from evolutionary state.

Preserve approved source decisions with criteria, semantic choices, verified outcomes, dependencies, provenance and privacy scope. Partition compiled examples by model lineage, expert, capability and judgment family. Recompile when the tokenizer or template changes. Keep replay data separate from calibration and final tests. Respect deletion and retention rules.

**Promote only with evidence.** Compare retained skills and new capabilities against the incumbent on matched tasks. Apply quality, policy, device and rollback checks before rewarding fewer expert calls or smaller prediction sets. Track regressions by specialist so an aggregate gain cannot hide a lost capability. Publish the candidate with its signed lineage, matched calibration and previous version reference. Limit rollout, monitor verified outcomes and restore the prior weights, routing policy and calibration together on failure. D1 ends at artifact handoff.

## 8. Verification before handoff

- [ ] Missing backend, denied teacher, depleted budget and cache miss each stop at the intended boundary.
- [ ] Changing trainers reuses frozen data. Restart tests reject stale checkpoints. Separate specialists cannot inherit each other’s training state.
- [ ] Fixture outputs cannot satisfy delivery checks. Corrupted tensors and incomplete packages fail before inference.
- [ ] All four exports reload independently and have measured results. Record untested device combinations explicitly.
- [ ] The replay command resolves pinned inputs without teacher calls. The handoff identifies the trainable parent and preserves future rollback evidence.

## 9. Curiosity-Driven Active Distillation

**POC-D2** starts after the [four-model handoff](milestones/POC-D1-PLAN.md). The [experiment plan](milestones/POC-D2-PLAN.md) tests whether the student can choose more useful questions than uniform sampling. Python runs this loop offline. D1 remains the immutable baseline.

### From a mistake to a training example

1. **Probe.** Give the frozen technical QA student discovery prompts with checkable answers. Record the prompt family, model revision, response, verifier outcome and any bounded choice scores. A verified mistake counts even when the student was confident.
2. **Propose.** Ask the student to identify the missing distinction and generate a question that changes one relevant condition. For example, after confusing a timeout with a refusal, vary whether the remote service replies. Keep the source ID and testable criterion. The proposed answer carries no authority.
3. **Select.** Filter for relevance, permitted use and a reliable way to score the answer. Remove duplicates and near copies of protected splits. Freeze a common candidate pool before either arm sees teacher answers.
4. **Teach.** Query GLM-5.4 and DeepSeek V4 Pro under §3. Verify responses against references or executable checks. Quarantine unresolved conflicts. Student-generated questions and teacher-generated answers are synthetic data. Store the source evidence separately.
5. **Learn.** Train from a copy of the accepted trainable parent with approved historical replay. Compare actual held-out improvement after SGFP4 reload. Use development feedback only to propose a later round. Never feed final test cases or their errors back into acquisition.

### Selection policy

For eligible questions, use a transparent first-pass priority score. Normalize each factor to [0, 1] and record the rule version, inputs, seed and selection reason.

```text
gap = max(verified_error, available_uncertainty, available_disagreement)
priority = gap * novelty * relevance * learnability / max(estimated_cost, cost_floor)
```

A verified error scores 1. Omit unavailable signals. A question without gap evidence can enter the exploration sample. Use source diversity for novelty, domain fit for relevance and evidence of a checkable, teachable distinction for learnability. Use a positive cost floor and frozen token estimates. Break ties by stable ID. Cap variants per family and reserve one in four slots for seeded random exploration. This score orders requests. It gives no probability of correctness.

Use §6 conformal set size only for bounded decisions with a matching calibration artifact and adequate independent data. Record missing calibration and continue with verified errors. A broad set can reflect ambiguous input. Clarify or discard underspecified questions before training.

### Evidence and limits

Compare ranked selection plus exploration with a seeded uniform draw from the same pool. This isolates **selection** among student proposals. A separate study would be needed to measure the effect of generating the questions themselves. Run one round and stop at the budget limit, exhausted eligible pool or failed integrity check. Record overlapping selections and reuse identical cached responses. Account for logical teacher cost per arm separately from actual shared spend.

Preserve the accepted parent, replay manifest, acquisition records and both candidate branches under §7. Treat verified learning gain and retained skills as evidence for future EGGROLL fitness. Do not reward uncertainty or the number of questions generated. No automatic promotion, live device training or collection of private workload traces belongs in D2.

## 10. Embedding-guided knowledge acquisition and distillation

[POC-D3](milestones/POC-D3-PLAN.md) tests whether a student learns more when its questions cover different gaps. Run the selection process offline after D2. Keep the student, trainer and SGFP4 export path fixed. The experiment changes which questions receive teacher answers.

### Reuse approved embeddings

1. Join each eligible question to its source text, stable ID, source family, permission scope and verified discovery outcome. Exclude calibration, audit and retention families before building the selection index. A vector inherits its source's restrictions. Never send private vectors or source records to a remote teacher.
2. Look up the content hash together with encoder revision, input template, preprocessing, pooling, dimensions and normalization. Reject incompatible spaces even if dimensions match. Recompute authorized misses with the pinned encoder. Log hits, misses, discarded records, elapsed time and storage. If the encoder or rights cannot be verified, exclude the record.
3. Keep the existing MinHash pass for textual duplicates. Use cosine similarity on normalized vectors to flag paraphrases and find coverage gaps. Inspect close pairs that change a condition, quantity or negation. For example, “connection refused” and “connection timed out” can occupy nearby positions while requiring distinct answers. Keep both when the verified criteria differ.
4. Freeze the eligible pool, discovery-only reference index, thresholds and workload weights before selection. Use a local batched or memory-mapped index. MCP may expose an approved source for ingestion. Keep network calls outside the training loop and measure ingestion separately.

### From discovery errors to a TURF batch

Use verified discovery failures to define gap IDs and a checkable rubric per gap. Embeddings propose matches. Require the rubric or an independent reviewer to confirm each link. Use conformal uncertainty only under §6. A similarity score alone establishes neither correctness nor a knowledge gap.

Run three selectors on the same pool. Seed four common random exploration questions, remove them from the remaining pool and choose twelve more per arm. Each arm uses the same eligibility rules, cost and token caps and source-family limits.

| Arm | Remaining twelve questions | Comparison |
| --- | --- | --- |
| A | Rank with the frozen §9 curiosity rule and its original novelty signal. | Reproduce the D2 policy on fresh cases. |
| B | Replace only novelty with one minus the maximum cosine similarity to the frozen training references, clipped to [0, 1]. Use 1 for an empty reference set. | B versus A measures embedding-guided novelty. |
| C | Optimize unduplicated gap coverage across the batch. Use B scores for the final quality tie-break. | C versus B measures the added effect of coverage selection. |

**TURF (Total Unduplicated Reach and Frequency)** adapts the [GCS expert selection proposal](https://github.com/GeniusVentures/GeniusCognitiveSystem/issues/39) to training examples. Here a question can address multiple gaps. This is a selection proxy. Only student evaluation can show that a gap closed.

For candidate `i` and gap `g`, let `A[i,g]` be the verified binary match, `x[i]` the binary selection and `w[g]` a positive frozen workload weight. Default to equal weights. Include exploration questions in every total.

```text
frequency[g] = sum_i A[i,g] * x[i]
reach        = sum_g w[g] * indicator(frequency[g] >= 1)
repeat       = sum_g w[g] * indicator(frequency[g] >= 2)
```

Maximize reach first. Among equal-reach batches maximize repeat coverage, then the sum of B scores, then use stable ID order. Each gap contributes once to reach. A third example of the same gap earns no further frequency credit. Require exactly 16 questions including the four fixed choices. Charge a positive estimated cost floor and enforce both budget limits and the family cap. For A and B take the highest ranked feasible questions while reserving room to complete the batch.

Solve C offline as a binary optimization problem. Record the solver, revision, seed, time limit, objective, bound and status. Verify a small fixture by enumeration. If exact search times out, report the best feasible solution and bound or a separately labeled greedy estimate. Never claim optimality for a heuristic. Record infeasibility explicitly. Freeze reserve order before labeling and recompute achieved reach on accepted examples.

### Distillation and continuity

Feed the accepted prompt and verified answer pairs to §4. Retain the same response loss in all arms. Embeddings guide acquisition here. Direct representation distillation is a separate follow-up that could align pooled student states with compatible cached teacher vectors through a training-only projection. It would require paired text, a separate control and validation after removing the projection.

Keep embeddings, the optimizer and gap matrix on the training host. Do not add an encoder or index to the deployed ELM. Apply §§5–7 to each candidate. Preserve selection manifests and retained-skill evidence for later EGGROLL replay. Never use reach alone as fitness or authority to replace a deployed specialist.
