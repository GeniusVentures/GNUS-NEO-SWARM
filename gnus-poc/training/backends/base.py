"""TrainingBackend contract — the boundary between the hardware-independent
pipeline and one concrete LoRA trainer (POC-D1, GNUS-NEO-SWARM#116).

Python owns orchestration, data, evaluation and export. A backend owns only
what depends on the training hardware: model loading, LoRA updates,
checkpoint save and resume, and merging the adapter into a copy of the pinned
student. Backends are chosen by name through ``training.backend`` and imported
lazily by ``training/backends/__init__.py`` so that no trainer package is
imported unless it was selected.

Domain code takes and returns plain values: a backend never reads YAML, the
environment or CLI arguments itself.
"""

from __future__ import annotations

import math
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional

from training.config import TrainingConfig
from training.student_profile import is_commit_hash


class TrainingBackendError(Exception):
    """A training backend could not carry out a request."""


class UnknownTrainingBackendError(TrainingBackendError):
    """``training.backend`` names a trainer that is not registered."""


class TrainingBackendUnavailableError(TrainingBackendError):
    """The selected trainer is registered but cannot run here (missing package,
    wrong hardware). Never falls back to another backend."""


@dataclass(frozen=True)
class TrainingSpec:
    """Immutable inputs of one specialist training run.

    Attributes:
        niche: Specialist niche the adapter belongs to.
        base_model: Student model reference (HF repo id or local path).
        base_revision: Commit hash of the student. Required: a run is only
            reproducible against an immutable revision, so a branch name or
            ``None`` is refused at construction.
        data_dir: Directory holding the frozen ``train.jsonl``/``valid.jsonl``.
        adapter_dir: Output directory for resumable checkpoints and the adapter.
        hyperparameters: LoRA hyperparameters from the effective config.
        resume_from: Existing adapter directory to continue, or ``None`` for a
            fresh run with fresh adapter and optimizer state.
    """

    niche: str
    base_model: str
    base_revision: str
    data_dir: Path
    adapter_dir: Path
    hyperparameters: TrainingConfig
    resume_from: Optional[Path] = None

    def __post_init__(self) -> None:
        if not self.base_model or not self.base_model.strip():
            raise TrainingBackendError("TrainingSpec.base_model must be a non-empty model reference")
        if not is_commit_hash(self.base_revision):
            raise TrainingBackendError(
                f"TrainingSpec.base_revision {self.base_revision!r} is not a commit hash; "
                f"pin {self.base_model} to one before training"
            )


@dataclass(frozen=True)
class TrainingOutcome:
    """Measured result of one training or resume call.

    Attributes:
        niche: Specialist niche.
        backend: Name of the backend that produced the adapter.
        adapter_path: Final adapter weights file.
        checkpoint_path: Last periodic checkpoint written, or the adapter
            file when no periodic checkpoint exists.
        loss_history: Reported points, each with ``iteration`` plus
            ``train_loss`` and/or ``val_loss``.
        final_val_loss: Last validation loss.
        iterations_completed: Optimizer steps completed in this call.
        resumed: ``True`` when the call continued from ``resume_from``.
        optimizer_state_restored: ``False`` when the trainer resumed weights
            only (the optimizer started fresh).
    """

    niche: str
    backend: str
    adapter_path: Path
    checkpoint_path: Path
    loss_history: List[Dict[str, float]] = field(default_factory=list)
    final_val_loss: float = math.inf
    iterations_completed: int = 0
    resumed: bool = False
    optimizer_state_restored: bool = False

    def validate(self) -> None:
        """Reject an outcome that cannot serve as training evidence.

        A run that reported no validation loss is not evidence: Architecture
        §5 — a missing measurement cannot pass.

        Raises:
            TrainingBackendError: If no adapter was written, no training loss
                or no validation loss was reported, or any reported loss is
                not a finite number.
        """
        if not self.adapter_path.exists():
            raise TrainingBackendError(
                f"backend '{self.backend}' reported success but wrote no adapter at {self.adapter_path}"
            )
        if not self.loss_history:
            raise TrainingBackendError(f"backend '{self.backend}' reported no loss values for '{self.niche}'")
        if not math.isfinite(self.final_val_loss):
            raise TrainingBackendError(
                f"backend '{self.backend}' reported no validation loss for '{self.niche}'; "
                f"training evidence needs at least one finite val_loss"
            )
        for point in self.loss_history:
            for key in ("train_loss", "val_loss"):
                if key in point and not math.isfinite(float(point[key])):
                    raise TrainingBackendError(
                        f"backend '{self.backend}' reported non-finite {key} at iteration {point.get('iteration')}"
                    )


class TrainingBackend(ABC):
    """Hardware-specific LoRA trainer selected through ``training.backend``.

    Implementations import their trainer package lazily and raise
    ``TrainingBackendUnavailableError`` from :meth:`check_available` when it
    cannot run. They never substitute another trainer.
    """

    @property
    @abstractmethod
    def name(self) -> str:
        """Registry name used in ``training.backend``."""

    @property
    def version(self) -> str:
        """Version of the underlying trainer package, for the manifest."""
        return "unknown"

    @abstractmethod
    def check_available(self) -> None:
        """Fail fast when this backend cannot run on the current machine.

        Raises:
            TrainingBackendUnavailableError: With the concrete reason.
        """

    @abstractmethod
    def train(self, spec: TrainingSpec) -> TrainingOutcome:
        """Train a fresh LoRA adapter for ``spec`` and return the evidence.

        The adapter and periodic checkpoints go to ``spec.adapter_dir``.
        """

    @abstractmethod
    def resume(self, spec: TrainingSpec) -> TrainingOutcome:
        """Continue ``spec.resume_from`` and return the evidence.

        Raises:
            TrainingBackendError: If ``spec.resume_from`` is missing or is not
                compatible with the spec (different student or backend).
        """

    @abstractmethod
    def merge(self, spec: TrainingSpec, merged_dir: Path) -> Path:
        """Merge the trained adapter into a copy of the student.

        The source adapter and checkpoints are preserved; the merged model
        (weights, tokenizer and config) is written to ``merged_dir``.

        Returns:
            ``merged_dir``.
        """
