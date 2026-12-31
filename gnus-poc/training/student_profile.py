"""Compact student identity and SGFP4 package size estimate (POC-D1, #116).

The plan asks for the full package size — embeddings, output head and any
unquantized tensors included — *before* training starts. This module derives
that from the Hugging Face Hub's safetensors parameter count plus the model's
``config.json``. It never downloads weights.
"""

from __future__ import annotations

import json
import urllib.request
from dataclasses import asdict, dataclass
from typing import Callable, Dict

HUGGINGFACE_API = "https://huggingface.co/api/models"
HUGGINGFACE_RAW = "https://huggingface.co"

#: Milestone limits are stated in MB; the plan counts 10^6-byte megabytes.
BYTES_PER_MEGABYTE = 1_000_000
#: Adaptive SGFP4 v2 macroblocks typically land at 2.7–3.3 bits per weight
#: (pipeline.yaml, Phase 3). 4.0 bpw is the fixed-mode ceiling.
TYPICAL_BPW = (2.7, 3.3)
CEILING_BPW = 4.0
BF16_BYTES_PER_PARAMETER = 2

_HEX_DIGITS = frozenset("0123456789abcdef")


def is_commit_hash(revision: str) -> bool:
    """``True`` when *revision* is a full 40-hex-digit Git commit hash.

    The one home of the pinning rule: the student profile lookup, the
    ``TrainingSpec`` and every backend refuse anything else (a branch name
    moves; a delivery run must be reproducible).
    """
    return isinstance(revision, str) and len(revision) == 40 and set(revision.lower()) <= _HEX_DIGITS


@dataclass(frozen=True)
class StudentProfile:
    """What the run pins about the student, without the weights.

    Attributes:
        repo_id: Hugging Face repo id of the student.
        revision: Commit hash the run pins.
        parameters: Total parameters reported in the safetensors index.
        embedding_parameters: Token-embedding parameters (plus the output
            head when it is not tied to the embeddings).
        bf16_bytes: Size of the bf16 weights on disk.
        tie_word_embeddings: Whether the output head shares the embedding.
        model_type: Architecture identifier from ``config.json``.
    """

    repo_id: str
    revision: str
    parameters: int
    embedding_parameters: int
    bf16_bytes: int
    tie_word_embeddings: bool
    model_type: str

    def to_dict(self) -> Dict:
        return asdict(self)


def _get_json(url: str) -> dict:
    with urllib.request.urlopen(url, timeout=30) as response:
        return json.loads(response.read().decode("utf-8"))


def fetch_student_profile(
    repo_id: str,
    revision: str,
    get_json: Callable[[str], dict] = _get_json,
) -> StudentProfile:
    """Resolve the pinned student's parameter counts from the Hub.

    Args:
        repo_id: Hugging Face repo id.
        revision: Commit hash. A branch name is refused: a run must pin.
        get_json: HTTP accessor, injectable for tests.

    Raises:
        ValueError: If the revision is not a commit hash, the Hub reports no
            safetensors parameter count, or the config lacks the shape keys.
        KeyError/URLError: Propagated from the Hub lookup.
    """
    if not is_commit_hash(revision):
        raise ValueError(f"student revision {revision!r} is not a commit hash; pin the student to one")
    info = get_json(f"{HUGGINGFACE_API}/{repo_id}/revision/{revision}")
    parameters = (info.get("safetensors") or {}).get("total")
    if not parameters:
        raise ValueError(f"the Hub reports no safetensors parameter count for {repo_id}@{revision}")
    config = get_json(f"{HUGGINGFACE_RAW}/{repo_id}/raw/{revision}/config.json")
    try:
        hidden = int(config["hidden_size"])
        vocab = int(config["vocab_size"])
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError(f"{repo_id}@{revision} config.json lacks integer hidden_size/vocab_size: {exc}") from exc
    tied = bool(config.get("tie_word_embeddings", False))
    embedding = vocab * hidden * (1 if tied else 2)
    return StudentProfile(
        repo_id=repo_id,
        revision=revision,
        parameters=int(parameters),
        embedding_parameters=embedding,
        bf16_bytes=int((info.get("safetensors") or {}).get("totalFileSize") or 0),
        tie_word_embeddings=tied,
        model_type=str(config.get("model_type", "unknown")),
    )


def package_fit(estimate: Dict[str, Dict[str, float]], max_package_mb: float) -> Dict[str, bool]:
    """Decide whether an estimated package meets the size limit.

    ``size_ok``: the package fits even at the encoding ceiling with every
    matrix quantized. ``requires_quantized_embeddings``: it fits only if the
    embeddings are quantized too (keeping them bf16 would exceed the limit).
    """
    fits_all = estimate["all_matrices_quantized"]["ceiling_mb"] <= max_package_mb
    fits_bf16_embeddings = estimate["embeddings_unquantized"]["ceiling_mb"] <= max_package_mb
    return {
        "size_ok": fits_all,
        "requires_quantized_embeddings": fits_all and not fits_bf16_embeddings,
    }


def _megabytes(bpw: float, parameters: int) -> float:
    return round(parameters * bpw / 8 / BYTES_PER_MEGABYTE, 1)


def estimate_package_mb(profile: StudentProfile) -> Dict[str, Dict[str, float]]:
    """Estimate complete-package size in MB under two encoding scenarios.

    ``all_matrices_quantized``: every weight tensor goes through SGFP4.
    ``embeddings_unquantized``: embeddings (and an untied head) stay bf16 and
    only the remaining matrices are quantized. Norms, biases, tokenizer and
    headers are small relative to the weights and are not modelled here.
    """
    matrix_parameters = profile.parameters - profile.embedding_parameters
    embedding_bf16_mb = round(profile.embedding_parameters * BF16_BYTES_PER_PARAMETER / BYTES_PER_MEGABYTE, 1)
    scenarios = {}
    for name, quantized_parameters, unquantized_mb in (
        ("all_matrices_quantized", profile.parameters, 0.0),
        ("embeddings_unquantized", matrix_parameters, embedding_bf16_mb),
    ):
        scenarios[name] = {
            "typical_min_mb": round(_megabytes(TYPICAL_BPW[0], quantized_parameters) + unquantized_mb, 1),
            "typical_max_mb": round(_megabytes(TYPICAL_BPW[1], quantized_parameters) + unquantized_mb, 1),
            "ceiling_mb": round(_megabytes(CEILING_BPW, quantized_parameters) + unquantized_mb, 1),
        }
    return scenarios
