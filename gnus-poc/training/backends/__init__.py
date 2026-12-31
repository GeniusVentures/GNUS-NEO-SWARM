"""Training backend registry and dispatch (POC-D1, GNUS-NEO-SWARM#116).

``training.backend`` in the effective config names the trainer. The name is
resolved here and only the matching module is imported. ``mlx`` is the one
production backend. Tests register a throw-away adapter with
``register_training_backend`` and must remove it with
``unregister_training_backend`` so it never reaches a production run.
"""

from __future__ import annotations

import importlib
from typing import Dict, Tuple, Union

from training.backends.base import (
    TrainingBackend,
    TrainingBackendError,
    TrainingBackendUnavailableError,
    TrainingOutcome,
    TrainingSpec,
    UnknownTrainingBackendError,
)

__all__ = [
    "TrainingBackend",
    "TrainingBackendError",
    "TrainingBackendUnavailableError",
    "TrainingOutcome",
    "TrainingSpec",
    "UnknownTrainingBackendError",
    "known_backend_names",
    "prepare_backend",
    "register_training_backend",
    "resolve_training_backend",
    "run_training",
    "unregister_training_backend",
]

#: registry name -> TrainingBackend subclass, either the class itself or a
#: "module:attribute" string that is imported only when the backend is selected.
_BACKENDS: Dict[str, Union[str, type]] = {
    "mlx": "training.backends.mlx:MlxTrainingBackend",
}
#: Names that ship with the pipeline; tests may add and remove their own only.
_BUILTIN_BACKENDS = frozenset(_BACKENDS)


def known_backend_names() -> Tuple[str, ...]:
    """Return every backend name ``training.backend`` may use right now."""
    return tuple(sorted(_BACKENDS))


def register_training_backend(name: str, target: Union[str, type]) -> None:
    """Make *name* resolvable to a TrainingBackend subclass.

    Args:
        name: Value for ``training.backend``.
        target: Either the class (kept as-is, so a test's local adapter works)
            or a ``"module:attribute"`` string imported lazily.
    Raises:
        ValueError: If *name* is already registered.
    """
    if name in _BACKENDS:
        raise ValueError(f"training backend '{name}' is already registered")
    _BACKENDS[name] = target


def unregister_training_backend(name: str) -> None:
    """Remove a backend added by :func:`register_training_backend`."""
    if name in _BUILTIN_BACKENDS:
        raise ValueError(f"training backend '{name}' is built in and cannot be removed")
    _BACKENDS.pop(name, None)


def resolve_training_backend(name: str) -> TrainingBackend:
    """Import and instantiate the backend called *name*.

    Raises:
        UnknownTrainingBackendError: If *name* is not a registered backend.
        TrainingBackendUnavailableError: If the backend module cannot be
            imported or instantiated.
    """
    if not isinstance(name, str) or not name.strip():
        raise UnknownTrainingBackendError(f"training.backend must be a non-empty string, got {name!r}")
    target = _BACKENDS.get(name)
    if target is None:
        raise UnknownTrainingBackendError(
            f"Unknown training backend '{name}'. Known backends: {', '.join(known_backend_names())}"
        )
    if isinstance(target, str):
        module_name, _, attribute = target.partition(":")
        try:
            backend_cls = getattr(importlib.import_module(module_name), attribute)
        except Exception as exc:  # ImportError or any constructor failure
            raise TrainingBackendUnavailableError(
                f"Training backend '{name}' could not be loaded from '{target}': {exc}"
            ) from exc
    else:
        backend_cls = target
    try:
        return backend_cls()
    except TrainingBackendUnavailableError:
        raise
    except Exception as exc:
        raise TrainingBackendUnavailableError(f"Training backend '{name}' could not be instantiated: {exc}") from exc


def prepare_backend(name: str) -> TrainingBackend:
    """Resolve *name* and confirm it can run here, before any paid work.

    Raises:
        UnknownTrainingBackendError: If *name* is not registered.
        TrainingBackendUnavailableError: If the backend cannot run.
    """
    backend = resolve_training_backend(name)
    backend.check_available()
    return backend


def run_training(spec: TrainingSpec, backend_name: str) -> TrainingOutcome:
    """Train (or resume) *spec* on the named backend and validate the evidence.

    Raises:
        TrainingBackendError: If the backend is unknown or unavailable, or the
            reported outcome is not usable as training evidence.
    """
    backend = prepare_backend(backend_name)
    if spec.resume_from is None:
        outcome = backend.train(spec)
    else:
        outcome = backend.resume(spec)
    outcome.validate()
    return outcome
