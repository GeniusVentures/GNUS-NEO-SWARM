"""Real-MLX integration tests for the ``mlx`` TrainingBackend (POC-D1-01, #116).

These are the only tests that load the real trainer package and a real student.
They are:

* marked ``integration`` — the default CI command (``-m "not slow and not
  integration"``) never selects them;
* gated on ``GNUS_POC_MLX_INTEGRATION=1`` — even when selected, they skip
  unless the variable is set, so no model download happens by accident;
* never allowed to contact a teacher endpoint. The shared ``TeacherClient``
  is not used here; the student is the only network resource.

Downloading the pinned student (~1.2 GB bf16) and running on the self-hosted
Apple Silicon runner requires the owner's approval (POC-D1 plan: "Do not
download large models … without approval"). Record the approval reference in
the phase verification record next to the run URL.

Run explicitly on Apple Silicon:

    GNUS_POC_MLX_INTEGRATION=1 python -m pytest -m integration tests/test_mlx_integration.py -v
"""

from __future__ import annotations

import json
import os
import platform
from pathlib import Path

import pytest

from training.backends import (
    TrainingBackendUnavailableError,
    known_backend_names,
    prepare_backend,
    run_training,
)
from training.backends.base import TrainingSpec
from training.backends.mlx import ADAPTER_FILE, METADATA_FILE, MIN_MLX_LM_VERSION, MlxTrainingBackend
from training.config import TrainingConfig

pytestmark = pytest.mark.integration

#: The pinned student from config/runs/poc_d1.yaml — the real object of #116.
STUDENT = "mlx-community/Qwen3-0.6B-bf16"
STUDENT_REVISION = "42096995f6402fde107068cf530136fe64b604f8"

ENABLED = os.environ.get("GNUS_POC_MLX_INTEGRATION") == "1"
requires_integration = pytest.mark.skipif(
    not ENABLED, reason="GNUS_POC_MLX_INTEGRATION=1 not set (needs owner approval: downloads the student)"
)


# -- discovery: available and unavailable --------------------------------------------------


def test_mlx_is_discoverable_as_the_only_production_backend():
    assert known_backend_names() == ("mlx",)


def test_real_backend_availability_matches_the_host():
    """On Apple Silicon with mlx installed the backend reports available; the
    error message names exactly what is missing otherwise. Either outcome is a
    pass — the assertion is that the decision is correct for *this* host."""
    backend = MlxTrainingBackend()
    on_apple_silicon = platform.system() == "Darwin" and platform.machine() == "arm64"
    try:
        backend.check_available()
        assert on_apple_silicon, "check_available passed on a non-Apple-Silicon host"
        from importlib.metadata import version

        assert tuple(int(x) for x in version("mlx-lm").split(".")[:2]) >= MIN_MLX_LM_VERSION[:2]
    except TrainingBackendUnavailableError as exc:
        assert not on_apple_silicon or "mlx-lm" in str(exc) or "Metal" in str(exc), str(exc)


def test_missing_trainer_package_is_reported_as_unavailable(monkeypatch):
    """Simulate mlx-lm not being installed: the backend must surface
    ``TrainingBackendUnavailableError`` naming the package — never a raw
    ImportError. Patches the import itself so the real ``_import_trainer``
    logic runs (identical on WSL and on Apple Silicon)."""
    import importlib

    real_import_module = importlib.import_module

    def missing(name, *args, **kwargs):
        if name == "mlx_lm" or name.startswith("mlx_lm."):
            raise ImportError(f"No module named '{name}'")
        return real_import_module(name, *args, **kwargs)

    monkeypatch.setattr("training.backends.mlx.importlib.import_module", missing)
    with pytest.raises(TrainingBackendUnavailableError, match="mlx-lm is not installed"):
        MlxTrainingBackend()._import_trainer()


# -- pinned revision and lineage (real Hub metadata, no weights) ---------------------------


@requires_integration
def test_pinned_student_revision_resolves_to_the_expected_commit():
    from training.student_profile import fetch_student_profile

    profile = fetch_student_profile(STUDENT, STUDENT_REVISION)
    assert profile.revision == STUDENT_REVISION
    assert profile.model_type == "qwen3"
    assert profile.tie_word_embeddings is True
    assert profile.parameters == 596_049_920


# -- the real path: load → train → checkpoint → resume → merge ----------------------------


def _frozen_data(tmp_path: Path, n: int = 8) -> Path:
    """A tiny frozen split. Long enough to form batches, short enough to train in seconds."""
    data = tmp_path / "data"
    data.mkdir(parents=True, exist_ok=True)
    lines = [
        json.dumps(
            {
                "text": f"Technical question {i}: explain how a hash map handles collisions and why "
                f"the load factor matters. Answer: buckets hold chained entries; as the ratio "
                f"of entries to buckets rises, chains lengthen and lookups degrade toward linear "
                f"time, so the map resizes to keep the factor bounded."
            }
        )
        for i in range(n)
    ]
    (data / "train.jsonl").write_text("\n".join(lines) + "\n")
    (data / "valid.jsonl").write_text("\n".join(lines[: max(2, n // 4)]) + "\n")
    return data


def _spec(tmp_path: Path, adapter_dir: Path, resume_from: Path | None = None) -> TrainingSpec:
    return TrainingSpec(
        niche="qa_technical",
        base_model=STUDENT,
        base_revision=STUDENT_REVISION,
        data_dir=_frozen_data(tmp_path),
        adapter_dir=adapter_dir,
        hyperparameters=TrainingConfig(
            iters=4,
            batch_size=1,
            val_batches=1,
            num_layers=2,
            lora_rank=4,
            steps_per_report=1,
            steps_per_eval=2,
            save_every=2,
            grad_checkpoint=False,
        ),
        resume_from=resume_from,
    )


@pytest.fixture(scope="module")
def mlx_backend():
    if not ENABLED:
        pytest.skip("GNUS_POC_MLX_INTEGRATION=1 not set (needs owner approval: downloads the student)")
    return prepare_backend("mlx")  # raises if this host cannot run it — the test is then honest about that


@requires_integration
def test_real_train_checkpoint_resume_and_merge(tmp_path, mlx_backend):
    """The full contract on the real trainer and the pinned student.

    Verifies: the student loads at the pinned revision; a fresh LoRA run writes
    an adapter, periodic checkpoints and lineage metadata with finite losses;
    ``resume`` continues from that adapter with weights reloaded and the
    optimizer fresh; ``merge`` fuses the adapter into a copy whose files all
    come from the pinned snapshot.
    """
    spec = _spec(tmp_path, tmp_path / "adapters")
    outcome = mlx_backend.train(spec)
    try:
        # adapter + at least one periodic checkpoint exist
        assert outcome.adapter_path == spec.adapter_dir / ADAPTER_FILE and outcome.adapter_path.stat().st_size > 0
        assert outcome.checkpoint_path.exists()
        # losses are real and finite; validation ran
        assert outcome.final_val_loss < float("inf") and outcome.final_val_loss > 0
        assert any("train_loss" in p for p in outcome.loss_history)
        assert outcome.iterations_completed == spec.hyperparameters.iters
        # lineage metadata
        meta = json.loads((spec.adapter_dir / METADATA_FILE).read_text())
        assert meta["status"] == "complete" and meta["backend"] == "mlx"
        assert meta["base_model"] == STUDENT and meta["base_revision"] == STUDENT_REVISION
        assert meta["backend_version"] == mlx_backend.version
        assert meta["resumed"] is False

        # resume: weights reloaded from the adapter, optimizer fresh
        resumed_spec = TrainingSpec(
            **{**spec.__dict__, "adapter_dir": tmp_path / "resumed", "resume_from": spec.adapter_dir}
        )
        resumed = mlx_backend.resume(resumed_spec)
        assert resumed.resumed is True and resumed.optimizer_state_restored is False
        rmeta = json.loads((resumed_spec.adapter_dir / METADATA_FILE).read_text())
        assert rmeta["resumed"] is True and rmeta["base_revision"] == STUDENT_REVISION

        # merge: fused copy from the pinned snapshot, source adapter preserved
        merged = tmp_path / "merged"
        mlx_backend.merge(resumed_spec, merged)
        assert (merged / "config.json").exists() and (merged / "generation_config.json").exists()
        assert (resumed_spec.adapter_dir / ADAPTER_FILE).exists()
        cfg = json.loads((merged / "config.json").read_text())
        assert cfg["model_type"] == "qwen3" and cfg["tie_word_embeddings"] is True
        safetensors = sorted(merged.glob("*.safetensors"))
        assert safetensors, "merged copy has no weights"
        total = sum(p.stat().st_size for p in safetensors)
        assert total > 1_000_000_000, f"merged weights look truncated: {total} bytes"
    finally:
        # keep the test output small: drop weights, keep lineage for the log
        for p in tmp_path.rglob("*.safetensors"):
            p.unlink()


@requires_integration
def test_run_training_validates_real_evidence(tmp_path, mlx_backend):
    """The dispatcher's evidence validation accepts a real outcome."""
    spec = _spec(tmp_path, tmp_path / "adapters")
    outcome = run_training(spec, "mlx")
    assert outcome.backend == "mlx" and outcome.final_val_loss < float("inf")
    for p in tmp_path.rglob("*.safetensors"):
        p.unlink()


# -- missing dependencies ---------------------------------------------------------------------


def test_unavailable_backend_never_falls_back_to_another(monkeypatch, tmp_path):
    """With availability forced off, ``run_training`` raises before touching the
    trainer and never silently picks a different backend."""
    from training.backends import UnknownTrainingBackendError

    def refuse(self):
        raise TrainingBackendUnavailableError("forced off")

    monkeypatch.setattr(MlxTrainingBackend, "check_available", refuse)
    spec = _spec(tmp_path, tmp_path / "adapters")
    with pytest.raises(TrainingBackendUnavailableError, match="forced off"):
        run_training(spec, "mlx")
    assert not spec.adapter_dir.exists()
    with pytest.raises(UnknownTrainingBackendError, match="Unknown training backend 'mlx-lm'"):
        run_training(spec, "mlx-lm")
