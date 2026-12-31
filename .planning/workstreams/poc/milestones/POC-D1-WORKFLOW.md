# Shuki's POC-D1 workflow

Run GSD at the GNUS-NEO-SWARM root. Python lives in gnus-poc. Use workstream poc. Check the resolved path before writes. Phase 4.1 must resolve to `.planning/workstreams/poc/phases/04.1-teacher-and-trainer-configuration`. Preserve the current work branch and local edits.

## Resume #116

Run these commands in order, one at a time. Reuse valid evidence for the same code. Skip execution of the imported plan.

```text
/gsd-progress --ws poc
/gsd-code-review 4.1 --ws poc
/gsd-secure-phase 4.1 --ws poc
/gsd-verify-work 4.1 --ws poc
```

Give the agent this instruction once.

> Use the phase context, plan, summary and #116. Confirm the reviewer sees every changed Python and YAML file in the summary. Apply architecture, consistency and coding standards checks. Verify that an independent reviewer actually ran under the team's review budget. Fix routine issues within scope, add regression tests and recheck affected results. Record evidence in this phase directory. Use PASS, FAIL or UNVERIFIED with commands, exit codes, reviewed SHA and remaining issues. Keep missing evidence open. Ask Shuki for machine access. Group any unresolved architecture, rights, budget or policy decisions into one recommendation for Kenneth. No paid generation or training in 4.1.

From gnus-poc in the project environment run

```bash
python -m pytest -q tests/test_run_profile.py tests/test_teacher_run_profile.py tests/test_training_backends.py
python -m pytest -q
python training/preflight.py --niche qa_technical --profile config/runs/poc_d1.yaml --offline
```

Compare suite errors with the merge base in the same environment. Run the project formatter and linter in check-only mode. WSL x86_64 should refuse MLX and report unverified teachers. This checks refusal only.

On the approved Apple Silicon host, use the same code and local LiteLLM credentials. Run the metadata check from gnus-poc.

```bash
python training/preflight.py --niche qa_technical --profile config/runs/poc_d1.yaml
```

Require exit 0 and ready=true. Record both mappings, storage, installed versions and evidence of permission to train on and store outputs. Redact secrets. Keep the $5 ledger intact. Record any gaps, fix them and repeat the affected checks before 4.2.

## Follow the roadmap

| GSD phase | D1 task | Issue | Deliverable |
| --- | --- | --- | --- |
| 4.1 | D1-01 | #116 | Teacher and trainer readiness |
| 4.2 | D1-02 | #117 | Four frozen datasets |
| 4.3 | D1-03 | #118 | Technical QA train, export and reload |
| 4.4 | D1-04 | #119 | Three remaining exports |
| 4.5 | D1-05 | #120 | Quality, spend and cache replay |
| 4.6 | D1-06 | #121 | Reproducible handoff |

For 4.2 through 4.6 replace N with the next phase. Check the prior phase first. Use the installed client's command spelling. If a phase fails to resolve, correct its workstream or planning metadata before proceeding.

1. Read the existing context. Use `/gsd-discuss-phase N --ws poc` only for unresolved choices. Invoke architecture-review on the phase and its consumers.
2. Run `/gsd-plan-phase N --ws poc`. Add `--research` for stale research. Review the complete plan and dependencies.
3. Run `/gsd-execute-phase N --ws poc`. Check each wave before dependent work.
4. Run `/gsd-code-review N --ws poc`, `/gsd-secure-phase N --ws poc` and `/gsd-verify-work N --ws poc` for checks still outstanding. Recheck fixes on the final revision.
5. After acceptance, use `/gsd-ship N --ws poc` only when authorized and configured to target develop and reuse any existing PR. Preserve draft status until checks pass. Avoid duplicate PRs and automatic merges.

After 4.6 review #121 against the [D1 checklist](POC-D1-PLAN.md). Close only the D1 tracker when accepted. GSD's active milestone remains v1.0 with Phase 5 open. Reserve milestone audit and completion for the full milestone.
