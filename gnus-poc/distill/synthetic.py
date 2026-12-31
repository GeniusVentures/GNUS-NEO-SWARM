"""Synthetic data generation using multi-backend cascade-capable teacher models."""

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Optional

from config.loader import ConfigLoader, ConfigValidationError
from distill.cascade import _DOMAIN_MAP
from distill.teacher import TeacherClient
from distill.teacher_errors import SyntheticDataError
from training.backends import TrainingBackendError, prepare_backend

__all__ = ["SyntheticDataGenerator", "resolve_run", "specialist_prompt", "synthetic_output_path",
           "TrainingBackendError", "ConfigValidationError"]


QUALITY_MIN_CHARS = 200

REFUSAL_PATTERNS = [
    r"\bI cannot\b",
    r"\bI['\u2019]m unable\b",
    r"\bas an AI\b",
    r"\bI don['\u2019]t have\b",
    r"\bI do not have\b",
    r"\bI am not able\b",
    r"\bI['\u2019]m not able\b",
    r"\bsorry.*cannot\b",
    r"\bcan['\u2019]t (?:help|assist|do that|generate|create|provide)\b",
]

_refusal_re = re.compile("|".join(REFUSAL_PATTERNS), re.IGNORECASE)


class SyntheticDataGenerator:
    def __init__(
        self,
        teacher_client: TeacherClient,
        project_root: Optional[Path] = None,
        use_cascade: bool = True,
        domain: str = "encyclopedic",
    ):
        self._client = teacher_client
        self._use_cascade = use_cascade
        self._default_domain = domain
        if project_root is None:
            project_root = Path(__file__).resolve().parent.parent
        self._project_root = project_root

    def generate_for_niche(
        self,
        niche_name: str,
        system_prompt: str,
        user_prompts: list,
        num_samples: int = 500,
        keywords: Optional[list] = None,
    ) -> list:
        if not user_prompts:
            return []

        domain = _DOMAIN_MAP.get(niche_name, self._default_domain)

        results = []
        seen_hashes: set = set()
        repeats = (num_samples // len(user_prompts)) + 1
        for i, user_prompt in enumerate(user_prompts * repeats):
            if len(results) >= num_samples:
                break

            messages = [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ]

            try:
                if self._use_cascade:
                    response = self._client.generate_with_cascade(messages, domain=domain)
                else:
                    response = self._client.generate(model_name=None, messages=messages)
                content = response.choices[0].message.content

                if not self._passes_quality(content, keywords):
                    continue

                # Dedup: skip if normalized text hash already seen
                norm_text = self._normalize_for_dedup(content)
                text_hash = hash(norm_text)
                if text_hash in seen_hashes:
                    continue
                seen_hashes.add(text_hash)

                results.append({
                    "text": content,
                    "source": "synthetic_deepseek_v4_pro",
                    "niche": niche_name,
                    "prompt": user_prompt,
                })
            except Exception as e:
                raise SyntheticDataError(
                    f"Failed to generate sample {i} for niche '{niche_name}': {e}"
                ) from e

        return results

    def _passes_quality(self, text: str, keywords: Optional[list] = None) -> bool:
        # Rule 2: empty / whitespace-only response discard
        if not text or not text.strip():
            return False

        if len(text) < QUALITY_MIN_CHARS:
            return False

        if _refusal_re.search(text):
            return False

        if keywords:
            text_lower = text.lower()
            if not any(kw.lower() in text_lower for kw in keywords):
                return False

        return True

    @staticmethod
    def _normalize_for_dedup(text: str) -> str:
        """Normalize text for dedup hashing: lowercase, collapse whitespace, strip.

        Returns the normalized string suitable for hashing and comparison.
        """
        import re as _re
        normalized = text.lower()
        normalized = _re.sub(r"\s+", " ", normalized)
        return normalized.strip()

    def save_to_jsonl(self, samples: list, output_path: Path):
        output_path.parent.mkdir(parents=True, exist_ok=True)
        with output_path.open("w") as f:
            for sample in samples:
                f.write(json.dumps(sample) + "\n")


def resolve_run(project_root: Path, niche: str, run_profile: Optional[Path] = None) -> dict:
    """Resolve the effective settings for *niche* and gate them before any paid call.

    The one entry point every generating stage shares (CLI today; the runner's
    synthetic stage once it passes ``--profile``). Order matters: config
    errors, then the trainer, then the teacher roster — nothing here contacts
    a provider, and nothing paid may run until all three pass.

    Raises:
        ConfigValidationError: Bad or missing settings.
        TrainingBackendError: Unknown or unavailable ``training.backend``.
    """
    cfg = ConfigLoader(project_root, run_profile=run_profile).get_effective_config(niche)
    backend_name = cfg.get("training", {}).get("backend")
    if backend_name is None:
        raise ConfigValidationError(
            "training.backend", "not set; the run cannot pick a trainer before generating"
        )
    prepare_backend(backend_name)
    return cfg


def specialist_prompt(cfg: dict, niche: str) -> str:
    """Return the specialist's system prompt from the effective config.

    ``ConfigLoader`` surfaces ``specialist.system_prompt`` under the
    ``specialist`` key; a bare top-level ``system_prompt`` never existed.
    """
    return cfg.get("specialist", {}).get("system_prompt") or f"You are a {niche} specialist."


def synthetic_output_path(project_root: Path, cfg: dict, niche: str) -> Path:
    """Where this run's synthetic samples go: under the profile's artifact root
    when it sets one, so a run never overwrites another run's output."""
    artifacts_dir = cfg.get("paths", {}).get("artifacts_dir", "artifacts")
    return project_root / artifacts_dir / "synthetic" / f"{niche}.jsonl"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Generate synthetic data for a specialist niche")
    parser.add_argument("--niche", required=True, help="Specialist niche name")
    parser.add_argument(
        "--profile",
        default=None,
        help="Run profile layered over pipeline.yaml (e.g. config/runs/poc_d1.yaml)",
    )
    args = parser.parse_args()

    project_root = Path(__file__).resolve().parent.parent
    run_profile = Path(args.profile) if args.profile else None
    cfg = resolve_run(project_root, args.niche, run_profile)
    system_prompt = specialist_prompt(cfg, args.niche)
    user_prompts = cfg.get("specialist", {}).get(
        "synthetic_prompts", [f"Explain {args.niche} concepts in detail."]
    )
    client = TeacherClient(project_root, config=cfg)
    generator = SyntheticDataGenerator(client, project_root, use_cascade=client.cascade_enabled)
    samples = generator.generate_for_niche(args.niche, system_prompt, user_prompts)
    generator.save_to_jsonl(samples, synthetic_output_path(project_root, cfg, args.niche))
