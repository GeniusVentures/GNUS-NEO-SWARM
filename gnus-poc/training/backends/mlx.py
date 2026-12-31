"""MLX LoRA trainer on Apple Silicon — the first production TrainingBackend.

Written against the mlx-lm 0.32.2 source (``mlx_lm/lora.py``,
``mlx_lm/tuner/trainer.py``, ``mlx_lm/fuse.py``, ``mlx_lm/utils.py``):

* ``lora.train_model(args, model, train_set, valid_set, training_callback)``
  takes a ``TrainingCallback`` whose ``on_train_loss_report`` and
  ``on_val_loss_report`` receive ``{"iteration", "train_loss" | "val_loss", ...}``.
* ``args.resume_adapter_file`` reloads adapter weights only; the optimizer
  starts fresh, so :attr:`TrainingOutcome.optimizer_state_restored` is
  ``False`` for every resumed run.
* ``utils.load(..., return_config=True)`` plus ``update_modules`` of each
  LoRA layer's ``fuse()`` reproduces ``python -m mlx_lm fuse``.
* ``utils.load(..., revision=...)`` pins the student to a commit hash.

Nothing in this module imports ``mlx`` at import time; the trainer package is
loaded only when the backend is selected and its availability is confirmed.
The training path itself is first exercised on Apple Silicon in
GNUS-NEO-SWARM#118 (POC-D1-03).
"""

from __future__ import annotations

import importlib
import json
import platform
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional

from training.backends.base import (
    TrainingBackend,
    TrainingBackendError,
    TrainingBackendUnavailableError,
    TrainingOutcome,
    TrainingSpec,
)

#: Name of the file mlx-lm writes for the final adapter and the lineage record
#: written next to it. The checkpoint validator reads ``status`` from the latter.
ADAPTER_FILE = "adapters.safetensors"
METADATA_FILE = "training_metadata.json"

#: Oldest mlx-lm this backend's calls are known against (``return_config``,
#: ``resume_adapter_file``, callback payload keys, ``utils.save`` signature).
MIN_MLX_LM_VERSION = (0, 32, 0)


def _parse_version(text: str) -> tuple:
    """Leading numeric components of a version string: ``"0.32.0rc1"`` → ``(0, 32, 0)``,
    ``"1.0"`` → ``(1, 0)``. A pre-release suffix never raises the version."""
    parts = []
    for piece in text.split("."):
        if not piece or not piece[0].isdigit():
            break
        digits = piece[: next((i for i, ch in enumerate(piece) if not ch.isdigit()), len(piece))]
        parts.append(int(digits))
    return tuple(parts)


class _LossRecorder:
    """TrainingCallback that keeps every reported loss point."""

    def __init__(self) -> None:
        self.points: List[Dict[str, float]] = []

    def on_train_loss_report(self, info: dict) -> None:
        self._record(info, "train_loss")

    def on_val_loss_report(self, info: dict) -> None:
        self._record(info, "val_loss")

    def _record(self, info: dict, key: str) -> None:
        point = {"iteration": int(info.get("iteration", -1)), key: float(info[key])}
        if "peak_memory" in info:
            point["peak_memory_gb"] = float(info["peak_memory"])
        self.points.append(point)


class MlxTrainingBackend(TrainingBackend):
    """LoRA training with ``mlx-lm`` on an Apple Silicon Metal device."""

    @property
    def name(self) -> str:
        return "mlx"

    @property
    def version(self) -> str:
        from importlib.metadata import PackageNotFoundError, version as _version

        try:
            return _version("mlx-lm")
        except PackageNotFoundError:  # check_available reports the missing package
            return "unknown"

    # -- availability --------------------------------------------------------

    def check_available(self) -> None:
        if platform.system() != "Darwin" or platform.machine() != "arm64":
            raise TrainingBackendUnavailableError(
                f"training backend 'mlx' needs Apple Silicon; this machine is {platform.system()} {platform.machine()}"
            )
        try:
            mx = importlib.import_module("mlx.core")
        except ImportError as exc:
            raise TrainingBackendUnavailableError(
                f"training backend 'mlx' needs the 'mlx' and 'mlx-lm' packages (requirements.txt); import failed: {exc}"
            ) from exc
        if not mx.metal.is_available():
            raise TrainingBackendUnavailableError("training backend 'mlx' found no Metal device on this Mac")
        installed = self.version
        if installed == "unknown" or _parse_version(installed) < MIN_MLX_LM_VERSION:
            raise TrainingBackendUnavailableError(
                f"training backend 'mlx' needs mlx-lm >= {'.'.join(map(str, MIN_MLX_LM_VERSION))} "
                f"(requirements.txt allows older); found {installed}"
            )

    # -- contract ------------------------------------------------------------

    def train(self, spec: TrainingSpec) -> TrainingOutcome:
        return self._run(spec, resume_file=None)

    def resume(self, spec: TrainingSpec) -> TrainingOutcome:
        if spec.resume_from is None:
            raise TrainingBackendError("resume() needs spec.resume_from")
        self._check_lineage(spec)
        return self._run(spec, resume_file=str(spec.resume_from / ADAPTER_FILE))

    def merge(self, spec: TrainingSpec, merged_dir: Path) -> Path:
        """Merge the trained adapter into a copy of the pinned student.

        Every file in ``merged_dir`` comes from the pinned revision: weights
        are loaded with ``revision=spec.base_revision`` and the tokenizer,
        config and any ``*.py``/``generation_config.json`` are taken from that
        same snapshot — not from whatever the cache resolves for the repo's
        default branch. The tensor inventory #118 exports (names, shapes,
        dtypes, tied relationships) is derived from the safetensors headers
        and ``config.json`` in this directory.

        The source adapter and checkpoints are preserved.

        Returns:
            ``merged_dir``.
        """
        mlx_lm = self._import_trainer()
        mlx_utils = mlx_lm.utils
        adapter_dir = spec.resume_from if spec.resume_from is not None else spec.adapter_dir
        adapter_file = adapter_dir / ADAPTER_FILE
        if not adapter_file.exists():
            raise TrainingBackendError(f"No adapter to merge at {adapter_file}")

        model_path = self._model_path(spec)
        model, tokenizer, config = mlx_utils.load(
            model_path,
            adapter_path=str(adapter_dir),
            return_config=True,
            revision=spec.base_revision,
        )
        fused = [(n, m.fuse()) for n, m in model.named_modules() if hasattr(m, "fuse")]
        if not fused:
            raise TrainingBackendError(f"adapter at {adapter_dir} applied no LoRA layers to {spec.base_model}")
        model.update_modules(fused)
        merged_dir.mkdir(parents=True, exist_ok=True)
        mlx_utils.save(
            merged_dir,
            self._pinned_snapshot(model_path, spec.base_revision),
            model,
            tokenizer,
            config,
            donate_model=False,
        )
        return merged_dir

    # -- internals -----------------------------------------------------------

    def _import_trainer(self):
        try:
            return importlib.import_module("mlx_lm")
        except ImportError as exc:  # check_available normally catches this first
            raise TrainingBackendUnavailableError(f"mlx-lm is not installed: {exc}") from exc

    @staticmethod
    def _model_path(spec: TrainingSpec) -> str:
        return str(spec.base_model)

    @staticmethod
    def _pinned_snapshot(model_path: str, revision: str) -> Path:
        """Local directory of ``model_path`` at exactly ``revision``.

        ``utils.save`` resolves a repo id through ``snapshot_download`` with no
        revision, which returns the cached default branch. Resolving the
        snapshot here first keeps auxiliary files on the pinned commit.
        """
        from huggingface_hub import snapshot_download

        if Path(model_path).exists():
            return Path(model_path)  # local student: already immutable
        return Path(snapshot_download(model_path, revision=revision, local_files_only=True))

    def _check_lineage(self, spec: TrainingSpec) -> None:
        """Refuse to continue an adapter trained from a different student, revision or backend."""
        meta_path = spec.resume_from / METADATA_FILE
        if not meta_path.exists():
            raise TrainingBackendError(
                f"Cannot resume {spec.resume_from}: {METADATA_FILE} is missing, so its "
                f"lineage is unknown. Start a new run instead."
            )
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        mismatches = []
        for key in ("base_model", "base_revision"):
            if meta.get(key) != getattr(spec, key):
                mismatches.append(f"{key}: {meta.get(key)!r} != {getattr(spec, key)!r}")
        if meta.get("backend") != self.name:
            mismatches.append(f"backend: {meta.get('backend')!r} != {self.name!r}")
        if mismatches:
            raise TrainingBackendError(f"Cannot resume {spec.resume_from}: " + "; ".join(mismatches))

    def _build_args(self, spec: TrainingSpec, resume_file: Optional[str]):
        from types import SimpleNamespace

        from mlx_lm import lora as mlx_lora

        for split in ("train", "valid"):
            path = spec.data_dir / f"{split}.jsonl"
            if not path.exists():
                raise TrainingBackendError(
                    f"{path} is missing; the backend consumes frozen train.jsonl/valid.jsonl only"
                )
            if split == "valid" and not path.read_text(encoding="utf-8").strip():
                # mlx-lm silently trains without validation on an empty valid set;
                # the run would then have no validation evidence to report.
                raise TrainingBackendError(
                    f"{path} is empty; a frozen validation split is required (training evidence needs validation loss)"
                )

        args = dict(mlx_lora.CONFIG_DEFAULTS)
        args.update(spec.hyperparameters.to_args_dict())
        args.update(
            {
                "model": self._model_path(spec),
                "train": True,
                "test": False,
                "data": str(spec.data_dir),
                "adapter_path": str(spec.adapter_dir),
                "hf_dataset": False,
                "resume_adapter_file": resume_file,
            }
        )
        if args.get("project_name") is None:
            args["project_name"] = f"gnus_{spec.niche}"
        return SimpleNamespace(**args)

    def _run(self, spec: TrainingSpec, resume_file: Optional[str]) -> TrainingOutcome:
        mlx_lm = self._import_trainer()
        args = self._build_args(spec, resume_file)

        model, tokenizer = mlx_lm.utils.load(
            args.model,
            revision=spec.base_revision,
        )
        train_set, valid_set, _test_set = mlx_lm.tuner.datasets.load_dataset(args, tokenizer)

        recorder = _LossRecorder()
        started = datetime.now(timezone.utc)
        # ``lora.run`` seeds numpy before ``train_model`` seeds MLX; call the
        # former so the run matches a seeded CLI run exactly.
        import numpy as np

        np.random.seed(args.seed)
        mlx_lm.lora.train_model(args, model, train_set, valid_set, training_callback=recorder)
        duration_s = (datetime.now(timezone.utc) - started).total_seconds()

        adapter_path = spec.adapter_dir / ADAPTER_FILE
        checkpoints = sorted(spec.adapter_dir.glob("*_adapters.safetensors"))
        outcome = TrainingOutcome(
            niche=spec.niche,
            backend=self.name,
            adapter_path=adapter_path,
            checkpoint_path=checkpoints[-1] if checkpoints else adapter_path,
            loss_history=recorder.points,
            final_val_loss=_last(recorder.points, "val_loss"),
            iterations_completed=max((int(p["iteration"]) for p in recorder.points), default=0),
            resumed=resume_file is not None,
            optimizer_state_restored=False,
        )
        outcome.validate()
        self._write_metadata(spec, outcome, duration_s)
        return outcome

    def _write_metadata(self, spec: TrainingSpec, outcome: TrainingOutcome, duration_s: float) -> None:
        """Record lineage and evidence beside the adapter (no credentials, no paths
        outside the run directory)."""
        record = {
            "niche": spec.niche,
            "status": "complete",
            "backend": outcome.backend,
            "backend_version": self.version,
            "base_model": spec.base_model,
            "base_revision": spec.base_revision,
            "iters": spec.hyperparameters.iters,
            "iterations_completed": outcome.iterations_completed,
            "final_val_loss": outcome.final_val_loss,
            "resumed": outcome.resumed,
            "optimizer_state_restored": outcome.optimizer_state_restored,
            "training_duration_seconds": duration_s,
            "trained_at": datetime.now(timezone.utc).isoformat(),
            "platform": f"{platform.system()} {platform.machine()}",
        }
        spec.adapter_dir.mkdir(parents=True, exist_ok=True)
        (spec.adapter_dir / METADATA_FILE).write_text(json.dumps(record, indent=2) + "\n")


def _last(points: List[Dict[str, float]], key: str) -> float:
    values = [float(p[key]) for p in points if key in p]
    return values[-1] if values else float("inf")
