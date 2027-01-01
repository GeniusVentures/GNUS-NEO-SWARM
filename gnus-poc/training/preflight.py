"""Pre-paid-call readiness check for a run profile (POC-D1, GNUS-NEO-SWARM#116).

Resolves the effective settings once and answers, before any teacher request:
is the configured trainer usable here, are the configured teachers listed by
their endpoint, is budget left under the shared cap, and does the pinned
student fit the package limit? The record it prints carries no credentials.

Every rule here is read from its owner — the trainer from the backend
registry, teacher switches and the cap from ``TeacherClient`` and its ledger,
the size limit from ``student_profile`` — so preflight can never disagree with
the path it gates.

CLI:
    python training/preflight.py --niche qa_technical --profile config/runs/poc_d1.yaml
    python training/preflight.py --niche qa_technical --profile ... --offline

``--offline`` skips the endpoint probe (no LiteLLM reachable, no API key) and
marks the teacher models unverified instead of failing.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Callable, List, Optional

DEFAULT_PROJECT_ROOT = Path(__file__).resolve().parent.parent
# Script mode puts training/ first on sys.path, where training/config.py would
# shadow the config/ package; import from the project root instead.
sys.path.insert(0, str(DEFAULT_PROJECT_ROOT))

from config.loader import ConfigLoader, ConfigValidationError  # noqa: E402
from distill.teacher import DEFAULT_BUDGET_CAP_USD, TeacherClient, read_budget_state  # noqa: E402
from distill.teacher_errors import TeacherConfigError  # noqa: E402
from training.backends import TrainingBackendError, prepare_backend  # noqa: E402
from training.student_profile import (  # noqa: E402
    StudentProfile,
    estimate_package_mb,
    fetch_student_profile,
    package_fit,
)


def run_preflight(
    project_root: Path,
    niche: str,
    run_profile: Optional[Path] = None,
    *,
    verify_endpoint: bool = True,
    fetch_profile: Callable[[str, str], StudentProfile] = fetch_student_profile,
) -> dict:
    """Return a credential-free readiness record for one specialist in a run.

    ``record["ready"]`` is ``True`` only when ``record["errors"]`` is empty.
    Nothing here trains, generates or downloads weights. A failed probe is an
    error in the record, never an exception out of this function.
    """
    errors: List[str] = []
    record = {"niche": niche, "run_profile": str(run_profile) if run_profile else None}

    try:
        cfg = ConfigLoader(project_root, run_profile=run_profile).get_effective_config(niche)
    except ConfigValidationError as exc:
        return {**record, "ready": False, "errors": [f"config: {exc}"]}

    record["backend"] = _backend_status(cfg, errors)
    record["teachers"] = _teacher_status(project_root, cfg, errors, verify_endpoint)
    record["student"] = _student_status(cfg, errors, fetch_profile)
    record["errors"] = errors
    record["ready"] = not errors
    return record


def _backend_status(cfg: dict, errors: List[str]) -> dict:
    training = cfg.get("training", {})
    name = training.get("backend")
    status = {"name": name, "available": False, "version": None, "detail": None}
    if name is None:
        errors.append("training.backend is not set; the run cannot pick a trainer")
        return status
    try:
        backend = prepare_backend(name)
    except TrainingBackendError as exc:
        status["detail"] = str(exc)
        errors.append(f"backend: {exc}")
        return status
    status.update(available=True, version=backend.version)
    return status


def _teacher_status(project_root: Path, cfg: dict, errors: List[str], verify_endpoint: bool) -> dict:
    models = cfg.get("models", {})
    teacher_cfg = cfg.get("teacher", {})
    status = {
        "primary": teacher_cfg.get("level1"),
        "cascade": bool(teacher_cfg.get("cascade", True)),
        "cache_only": bool(teacher_cfg.get("cache_only", False)),
        "budget_cap_usd": float(teacher_cfg.get("budget_cap_usd", DEFAULT_BUDGET_CAP_USD)),
        "spent_usd_estimated": None,
        "budget_exhausted": None,
        "endpoint_check": "skipped (--offline)" if not verify_endpoint else "done",
        "models": {name: {"model_id": m.get("model_id", name), "listed": None} for name, m in models.items()},
    }

    # The ledger and the cap rule have one home each. Offline (--offline) must
    # not need an API key: the key is only for the endpoint we are skipping.
    try:
        status["spent_usd_estimated"] = read_budget_state(project_root)["cumulative_cost_usd"]
    except TeacherConfigError as exc:
        errors.append(f"teachers: {exc}")
        return status
    status["budget_exhausted"] = status["spent_usd_estimated"] >= status["budget_cap_usd"]
    if status["budget_exhausted"]:
        errors.append(
            f"teachers: budget cap ${status['budget_cap_usd']:.2f} already spent "
            f"(${status['spent_usd_estimated']:.4f} estimated)"
        )
    if not verify_endpoint:
        errors.append("teachers: unverified (--offline); run again with the endpoint reachable")
        return status

    # Online: the client is the one home of cascade/cache_only semantics.
    try:
        client = TeacherClient(project_root, config=cfg)
    except TeacherConfigError as exc:  # no API key, unknown apiType, corrupt ledger
        errors.append(f"teachers: {exc}")
        return status
    status["cascade"] = client.cascade_enabled
    status["cache_only"] = client.cache_only
    status["budget_cap_usd"] = client.budget_cap
    status["spent_usd_estimated"] = client.total_cost
    status["budget_exhausted"] = client.budget_exhausted()

    report = client.describe_models(sorted(models))
    status["models"] = report
    for name, entry in report.items():
        if entry["listed"] is False:
            errors.append(
                f"teachers: endpoint '{entry['endpoint']}' does not list model "
                f"'{entry['model_id']}' (configured as '{name}')"
            )
        elif entry["listed"] is None:
            detail = f" ({entry['detail']})" if entry.get("detail") else ""
            errors.append(f"teachers: model '{name}' could not be verified against its endpoint{detail}")
    return status


def _student_status(cfg: dict, errors: List[str], fetch_profile) -> dict:
    training = cfg.get("training", {})
    status = {
        "model": training.get("base_model"),
        "revision": training.get("base_revision"),
        "objective": training.get("objective"),
        "max_package_mb": training.get("max_package_mb"),
        "profile": None,
        "estimate_mb": None,
        "size_ok": None,
        "requires_quantized_embeddings": None,
    }
    if not status["model"]:
        errors.append("student: training.base_model is not set")
    if not status["revision"]:
        errors.append("student: training.base_model is not pinned to a commit hash")
    if not status["model"] or not status["revision"]:
        return status
    try:
        profile = fetch_profile(status["model"], status["revision"])
    except (ValueError, KeyError, TypeError, OSError) as exc:  # Hub unreachable/unparsable, unpinned
        errors.append(f"student: could not resolve {status['model']}: {exc}")
        return status

    estimate = estimate_package_mb(profile)
    status["profile"] = {**profile.to_dict(), "bf16_mb": round(profile.bf16_bytes / 1e6, 1)}
    status["estimate_mb"] = estimate
    if status["max_package_mb"] is not None:
        fit = package_fit(estimate, status["max_package_mb"])
        status["size_ok"] = fit["size_ok"]
        status["requires_quantized_embeddings"] = fit["requires_quantized_embeddings"]
        if not fit["size_ok"]:
            errors.append(
                f"student: even fully quantized the package is ~"
                f"{estimate['all_matrices_quantized']['ceiling_mb']} MB > {status['max_package_mb']} MB"
            )
    return status


def main() -> int:
    parser = argparse.ArgumentParser(description="POC-D1 readiness check (no paid calls)")
    parser.add_argument("--niche", required=True, help="Specialist niche to resolve")
    parser.add_argument("--profile", default=None, help="Run profile layered over pipeline.yaml")
    parser.add_argument("--offline", action="store_true", help="Skip the teacher endpoint probe")
    parser.add_argument("--out", default=None, help="Also write the JSON record to this path")
    parser.add_argument("--project-root", default=str(DEFAULT_PROJECT_ROOT))
    args = parser.parse_args()

    record = run_preflight(
        Path(args.project_root),
        args.niche,
        Path(args.profile) if args.profile else None,
        verify_endpoint=not args.offline,
    )
    text = json.dumps(record, indent=2)
    print(text)
    if args.out:
        out = Path(args.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(text + "\n", encoding="utf-8")
    return 0 if record["ready"] else 1


if __name__ == "__main__":
    sys.exit(main())
