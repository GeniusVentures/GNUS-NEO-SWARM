"""ConfigLoader — centralized YAML config loading, validation, and per-specialist override resolution.

Loads the two-layer pipeline configuration (endpoints + models) from config/pipeline.yaml,
validates the schema, and deep-merges per-specialist overrides from config/specialists/<niche>.yaml.

Usage:
    loader = ConfigLoader(Path("."))
    code_config = loader.get_effective_config("code")
"""

from __future__ import annotations

import copy
import ipaddress
import math
from pathlib import Path
from typing import Any, Dict, List, Optional
from urllib.parse import urlsplit

import yaml


class ConfigValidationError(Exception):
    """Raised when pipeline or specialist config fails schema validation.

    The error message includes the YAML key path (e.g., "endpoints.litellm.url")
    to help diagnose the exact location of the invalid field.
    """

    def __init__(self, key_path: str, message: str) -> None:
        self.key_path = key_path
        self.message = message
        super().__init__(f"{key_path}: {message}")


# Allowed values for endpoints.<name>.apiType
_VALID_API_TYPES = frozenset({"openai", "anthropic"})
_VALID_TRAINING_OBJECTIVES = frozenset({"response_distillation"})
_MAX_BUDGET_CAP_USD = 10.0

#: Top-level keys a run profile replaces instead of merging: the teacher roster
#: and the benchmark table that must only reference roster members.
_REPLACED_KEYS = frozenset({"models", "teacher_benchmark"})


def is_loopback_host(host: str) -> bool:
    """Return whether *host* is an IP loopback address or the localhost name."""
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return host == "localhost"


def _merge_overlay(base: dict, overlay: dict) -> dict:
    """Deep-merge *overlay* into *base* in place and return *base*.

    Dicts merge recursively; lists and scalars replace. Top-level keys listed in
    ``_REPLACED_KEYS`` replace as a whole so a run profile can shrink a set
    (its teacher roster) instead of only adding to it.
    """
    for key, overlay_value in overlay.items():
        if key in _REPLACED_KEYS or not isinstance(overlay_value, dict) or not overlay_value:
            base[key] = overlay_value
        elif isinstance(base.get(key), dict):
            _merge_overlay(base[key], overlay_value)
        else:
            base[key] = overlay_value
    return base


class ConfigLoader:
    """Loads, validates, and resolves the layered pipeline configuration.

    Layers, lowest priority first: ``config/pipeline.yaml`` defaults, the
    per-specialist overrides in ``config/specialists/<niche>.yaml``, and an
    optional run profile (``run_profile``) that changes one experiment without
    touching the shared defaults. Validation runs immediately on the defaults
    and again on every effective config — a ConfigValidationError is raised for
    any schema violation.
    """

    def __init__(self, project_root: Path, run_profile: Optional[Path] = None) -> None:
        self._project_root = project_root
        self._global_config: Dict[str, Any] = self._load_global_config()
        self._specialist_configs: Dict[str, Dict[str, Any]] = self._load_specialist_configs()
        self._run_profile: Dict[str, Any] = self._load_run_profile(run_profile)
        self._validate(self._global_config)

    # -- public API ----------------------------------------------------------------

    def get_effective_config(self, niche: str) -> Dict[str, Any]:
        """Return the effective config for *niche*, with all layers applied.

        The effective config starts as a deep copy of the global config. If a
        specialist config exists for ``niche``, its values are deep-merged.
        The run profile, when one was given, is deep-merged last: dict values
        merge recursively, lists and scalars replace the lower layer.

        Raises ConfigValidationError if *niche* is not in ``pipeline.specialists``
        (as the run profile may have narrowed it) or the merged result fails
        schema validation.
        """
        specialists_list = self._global_config.get("pipeline", {}).get("specialists", [])
        narrowed = (self._run_profile.get("pipeline") or {}).get("specialists")
        if narrowed is not None:
            specialists_list = narrowed
        if niche not in specialists_list:
            raise ConfigValidationError(
                f"pipeline.specialists",
                f"unknown niche '{niche}'; valid options: {', '.join(specialists_list)}",
            )

        effective = copy.deepcopy(self._global_config)

        spec_path = self._specialist_configs.get(niche)
        if spec_path is not None:
            specialist_data = self._load_yaml(spec_path)
            self._apply_specialist_overrides(effective, specialist_data)

        _merge_overlay(effective, copy.deepcopy(self._run_profile))
        self._validate(effective)
        return effective

    # -- private: loading -----------------------------------------------------------

    def _load_global_config(self) -> Dict[str, Any]:
        pipeline_path = self._project_root / "config" / "pipeline.yaml"
        if not pipeline_path.exists():
            raise ConfigValidationError(
                "pipeline.yaml",
                f"configuration file not found at {pipeline_path}",
            )
        return self._load_yaml(pipeline_path)

    def _load_specialist_configs(self) -> Dict[str, Path]:
        specialists_dir = self._project_root / "config" / "specialists"
        if not specialists_dir.is_dir():
            return {}

        configs: Dict[str, Path] = {}
        for yaml_file in sorted(specialists_dir.glob("*.yaml")):
            data = self._load_yaml(yaml_file)
            name = data.get("specialist", {}).get("name")
            if name is None:
                continue
            configs[name] = yaml_file
        return configs

    @staticmethod
    def _load_yaml(path: Path) -> Dict[str, Any]:
        with open(path, "r") as fh:
            return yaml.safe_load(fh) or {}

    def _load_run_profile(self, run_profile: Optional[Path]) -> Dict[str, Any]:
        if run_profile is None:
            return {}
        if not Path(run_profile).exists():
            raise ConfigValidationError(
                "run_profile",
                f"run profile not found at {run_profile}",
            )
        return self._load_yaml(Path(run_profile))

    # -- private: validation --------------------------------------------------------

    def _validate(self, cfg: Dict[str, Any]) -> None:
        self._validate_endpoints(cfg)
        self._validate_models(cfg)
        self._validate_teacher(cfg)
        self._validate_teacher_benchmark(cfg)
        self._validate_pipeline_specialists(cfg)
        self._validate_fp4_export(cfg)
        self._validate_training_convergence(cfg)
        self._validate_training_backend(cfg)
        self._validate_eval_gates(cfg)
        self._validate_router_config(cfg)

    def _validate_training_backend(self, cfg: Dict[str, Any]) -> None:
        training = cfg.get("training")
        if not isinstance(training, dict):
            return

        backend = training.get("backend")
        if backend is not None and (not isinstance(backend, str) or not backend.strip()):
            raise ConfigValidationError(
                "training.backend", f"must be a non-empty string, got {backend!r}"
            )

        base_model = training.get("base_model")
        if base_model is not None and (not isinstance(base_model, str) or not base_model.strip()):
            raise ConfigValidationError(
                "training.base_model", f"must be a non-empty string, got {base_model!r}"
            )

        base_revision = training.get("base_revision")
        if base_revision is not None and (not isinstance(base_revision, str) or not base_revision.strip()):
            raise ConfigValidationError(
                "training.base_revision", f"must be a non-empty string, got {base_revision!r}"
            )

        objective = training.get("objective")
        if objective is not None and objective not in _VALID_TRAINING_OBJECTIVES:
            raise ConfigValidationError(
                "training.objective",
                f"must be one of {sorted(_VALID_TRAINING_OBJECTIVES)}, got '{objective}'",
            )

        max_mb = training.get("max_package_mb")
        if max_mb is not None and (not isinstance(max_mb, (int, float)) or max_mb <= 0):
            raise ConfigValidationError("training.max_package_mb", "must be a number > 0")

    def _validate_endpoints(self, cfg: Dict[str, Any]) -> None:
        endpoints = cfg.get("endpoints")
        if not isinstance(endpoints, dict) or len(endpoints) == 0:
            raise ConfigValidationError("endpoints", "must be a non-empty dictionary")

        for ep_name, ep_data in endpoints.items():
            prefix = f"endpoints.{ep_name}"
            if not isinstance(ep_data, dict):
                raise ConfigValidationError(prefix, "must be a dictionary")
            if "url" not in ep_data or not isinstance(ep_data["url"], str):
                raise ConfigValidationError(f"{prefix}.url", "missing required field 'url' (string)")
            try:
                parsed_url = urlsplit(ep_data["url"])
                hostname = parsed_url.hostname
            except ValueError as exc:
                raise ConfigValidationError(f"{prefix}.url", "must be a well-formed URL") from exc
            if not (
                (parsed_url.scheme == "https" and hostname)
                or (parsed_url.scheme == "http" and hostname and is_loopback_host(hostname))
            ):
                raise ConfigValidationError(
                    f"{prefix}.url",
                    "must be https, or http only for a loopback host; "
                    f"got scheme {parsed_url.scheme!r} host {hostname!r}",
                )
            if "apiType" not in ep_data:
                raise ConfigValidationError(f"{prefix}.apiType", "missing required field 'apiType'")
            if ep_data["apiType"] not in _VALID_API_TYPES:
                raise ConfigValidationError(
                    f"{prefix}.apiType",
                    f"must be one of {sorted(_VALID_API_TYPES)}, got '{ep_data['apiType']}'",
                )

    def _validate_models(self, cfg: Dict[str, Any]) -> None:
        models = cfg.get("models")
        if not isinstance(models, dict) or len(models) == 0:
            raise ConfigValidationError("models", "must be a non-empty dictionary")

        endpoints = set(cfg.get("endpoints", {}).keys())

        for model_name, model_data in models.items():
            prefix = f"models.{model_name}"
            if not isinstance(model_data, dict):
                raise ConfigValidationError(prefix, "must be a dictionary")
            if "endpoint" not in model_data:
                raise ConfigValidationError(f"{prefix}.endpoint", "missing required field 'endpoint'")
            endpoint_ref = model_data["endpoint"]
            if endpoint_ref not in endpoints:
                raise ConfigValidationError(
                    f"{prefix}.endpoint",
                    f"references unknown endpoint '{endpoint_ref}'; "
                    f"available endpoints: {', '.join(sorted(endpoints))}",
                )

    def _validate_teacher(self, cfg: Dict[str, Any]) -> None:
        teacher = cfg.get("teacher")
        if not isinstance(teacher, dict):
            raise ConfigValidationError("teacher", "must be a dictionary")

        if "level1" not in teacher:
            raise ConfigValidationError("teacher.level1", "missing required field 'level1'")

        level1_model = teacher["level1"]
        models = cfg.get("models", {})
        if level1_model not in models:
            raise ConfigValidationError(
                "teacher.level1",
                f"references unknown model '{level1_model}'; "
                f"available models: {', '.join(sorted(models.keys()))}",
            )

        for flag in ("cascade", "cache_only"):
            if flag in teacher and not isinstance(teacher[flag], bool):
                raise ConfigValidationError(f"teacher.{flag}", "must be a boolean")

        if "budget_cap_usd" in teacher:
            value = teacher["budget_cap_usd"]
            valid = (
                isinstance(value, (int, float))
                and not isinstance(value, bool)
                and math.isfinite(value)
                and 0 < value <= _MAX_BUDGET_CAP_USD
            )
            if not valid:
                raise ConfigValidationError(
                    "teacher.budget_cap_usd",
                    f"must be a finite number in (0, {_MAX_BUDGET_CAP_USD:g}], got {value!r}",
                )

    def _validate_teacher_benchmark(self, cfg: Dict[str, Any]) -> None:
        benchmark = cfg.get("teacher_benchmark")
        if not isinstance(benchmark, dict):
            raise ConfigValidationError("teacher_benchmark", "must be a dictionary")

        models = set(cfg.get("models", {}).keys())

        for domain, domain_scores in benchmark.items():
            prefix = f"teacher_benchmark.{domain}"
            if not isinstance(domain_scores, dict):
                raise ConfigValidationError(prefix, "must be a dictionary of model_name -> score")
            for model_name, score in domain_scores.items():
                if model_name not in models:
                    raise ConfigValidationError(
                        f"{prefix}.{model_name}",
                        f"references unknown model '{model_name}'; "
                        f"available models: {', '.join(sorted(models))}",
                    )
                if not isinstance(score, (int, float)):
                    raise ConfigValidationError(
                        f"{prefix}.{model_name}",
                        f"score must be a number, got {type(score).__name__}",
                    )

    def _validate_training_convergence(self, cfg: Dict[str, Any]) -> None:
        training = cfg.get("training")
        if not isinstance(training, dict):
            return

        target = training.get("distill_loss_target")
        if target is not None:
            if not isinstance(target, (int, float)) or target <= 0:
                raise ConfigValidationError(
                    "training.distill_loss_target", "must be a number > 0"
                )

        warning = training.get("distill_loss_warning")
        if warning is not None and target is not None:
            if not isinstance(warning, (int, float)) or warning < target:
                raise ConfigValidationError(
                    "training.distill_loss_warning",
                    f"must be >= distill_loss_target ({target})",
                )

        hard_stop = training.get("distill_loss_hard_stop")
        if hard_stop is not None and warning is not None:
            if not isinstance(hard_stop, (int, float)) or hard_stop <= warning:
                raise ConfigValidationError(
                    "training.distill_loss_hard_stop",
                    f"must be > distill_loss_warning ({warning})",
                )

        patience = training.get("patience")
        if patience is not None:
            if not isinstance(patience, int) or patience <= 0:
                raise ConfigValidationError(
                    "training.patience", "must be an integer > 0"
                )

        min_delta = training.get("min_delta")
        if min_delta is not None:
            if not isinstance(min_delta, (int, float)) or min_delta <= 0:
                raise ConfigValidationError(
                    "training.min_delta", "must be a number > 0"
                )

        val_loss = training.get("val_loss_threshold")
        if val_loss is not None:
            if not isinstance(val_loss, (int, float)) or val_loss <= 0:
                raise ConfigValidationError(
                    "training.val_loss_threshold", "must be a number > 0"
                )

    def _validate_eval_gates(self, cfg: Dict[str, Any]) -> None:
        evaluation = cfg.get("evaluation")
        if not isinstance(evaluation, dict):
            return

        gates = evaluation.get("eval_gates")
        if gates is None:
            return
        if not isinstance(gates, dict):
            raise ConfigValidationError("evaluation.eval_gates", "must be a dictionary")

        for gate_name, gate_config in gates.items():
            prefix = f"evaluation.eval_gates.{gate_name}"
            if not isinstance(gate_config, dict):
                raise ConfigValidationError(prefix, "must be a dictionary")
            has_max = "max" in gate_config
            has_min = "min" in gate_config
            if not has_max and not has_min:
                raise ConfigValidationError(prefix, "must have 'max' or 'min'")
            if has_max and not isinstance(gate_config["max"], (int, float)):
                raise ConfigValidationError(f"{prefix}.max", "must be a number")
            if has_min and not isinstance(gate_config["min"], (int, float)):
                raise ConfigValidationError(f"{prefix}.min", "must be a number")
            cfb = gate_config.get("consecutive_failures_to_block")
            if cfb is not None:
                if not isinstance(cfb, int) or cfb <= 0:
                    raise ConfigValidationError(
                        f"{prefix}.consecutive_failures_to_block", "must be an integer > 0"
                    )

        outlier = evaluation.get("outlier_trigger")
        if outlier is not None and isinstance(outlier, dict):
            drop_pct = outlier.get("metric_drop_percent")
            if drop_pct is not None:
                if not isinstance(drop_pct, (int, float)) or drop_pct < 0 or drop_pct > 100:
                    raise ConfigValidationError(
                        "evaluation.outlier_trigger.metric_drop_percent",
                        "must be a number between 0 and 100",
                    )

    def _validate_router_config(self, cfg: Dict[str, Any]) -> None:
        router = cfg.get("router")
        if not isinstance(router, dict):
            return

        ct = router.get("confidence_threshold")
        if ct is not None:
            if not isinstance(ct, (int, float)) or ct < 0 or ct > 1:
                raise ConfigValidationError(
                    "router.confidence_threshold", "must be a number between 0 and 1"
                )

        default_spec = router.get("default_specialist")
        if default_spec is not None:
            specialists = cfg.get("pipeline", {}).get("specialists", [])
            if default_spec not in specialists:
                raise ConfigValidationError(
                    "router.default_specialist",
                    f"'{default_spec}' not in pipeline.specialists: {', '.join(specialists)}",
                )

        fce = router.get("fallback_chain_enabled")
        if fce is not None and not isinstance(fce, bool):
            raise ConfigValidationError(
                "router.fallback_chain_enabled", "must be a boolean"
            )

    def _validate_pipeline_specialists(self, cfg: Dict[str, Any]) -> None:
        pipeline = cfg.get("pipeline")
        if not isinstance(pipeline, dict):
            raise ConfigValidationError("pipeline", "must be a dictionary")

        specialists = pipeline.get("specialists")
        if not isinstance(specialists, list) or len(specialists) == 0:
            raise ConfigValidationError(
                "pipeline.specialists",
                "must be a non-empty list of strings",
            )
        for i, spec in enumerate(specialists):
            if not isinstance(spec, str):
                raise ConfigValidationError(
                    f"pipeline.specialists[{i}]",
                    "must be a string",
                )

    def _validate_fp4_export(self, cfg: Dict[str, Any]) -> None:
        """Validate the fp4_export configuration block.

        Per D-08: fp4_export is optional (Phase 1/2 may run without quantization).
        When present, validates error_thresholds per block size, ternary_delta range,
        min_block_size power-of-2, laplacian_levels, and log_mode_enabled type.
        """
        fp4_export = cfg.get("fp4_export")

        # fp4_export block is optional — absent means quantization not configured
        if fp4_export is None:
            import logging
            logging.getLogger(__name__).warning(
                "fp4_export block not found in pipeline.yaml; "
                "quantization configuration not validated"
            )
            return

        if not isinstance(fp4_export, dict):
            raise ConfigValidationError("fp4_export", "must be a dictionary")

        # --- error_thresholds -------------------------------------------------
        error_thresholds = fp4_export.get("error_thresholds")
        prefix_et = "fp4_export.error_thresholds"

        if error_thresholds is not None:
            if not isinstance(error_thresholds, dict):
                raise ConfigValidationError(prefix_et, "must be a dictionary")

            required_block_sizes = [64, 32, 16, 8, 4]
            for size in required_block_sizes:
                # Allow both integer and string keys (YAML parses keys as int or str)
                if size not in error_thresholds and str(size) not in error_thresholds:
                    raise ConfigValidationError(
                        prefix_et,
                        f"missing required block size: {size}",
                    )

                entry = error_thresholds.get(size, error_thresholds.get(str(size)))
                if not isinstance(entry, dict):
                    raise ConfigValidationError(
                        f"{prefix_et}.{size}",
                        f"must be a dictionary with max_mse and max_relative",
                    )

                for field_name in ("max_mse", "max_relative"):
                    field_path = f"{prefix_et}.{size}.{field_name}"
                    value = entry.get(field_name)
                    if value is None:
                        raise ConfigValidationError(field_path, f"missing required field '{field_name}'")
                    if not isinstance(value, (int, float)):
                        raise ConfigValidationError(
                            field_path,
                            f"must be a number, got {type(value).__name__}",
                        )
                    if value <= 0.0:
                        raise ConfigValidationError(
                            field_path,
                            f"must be positive (> 0), got {value}",
                        )

        # --- ternary_delta ----------------------------------------------------
        ternary_delta = fp4_export.get("ternary_delta")
        if ternary_delta is not None:
            if not isinstance(ternary_delta, (int, float)):
                raise ConfigValidationError(
                    "fp4_export.ternary_delta",
                    f"must be a number, got {type(ternary_delta).__name__}",
                )
            if ternary_delta < 0.0 or ternary_delta > 1.0:
                raise ConfigValidationError(
                    "fp4_export.ternary_delta",
                    f"must be in range [0.0, 1.0], got {ternary_delta}",
                )

        # --- min_block_size ---------------------------------------------------
        min_block_size = fp4_export.get("min_block_size")
        if min_block_size is not None:
            if not isinstance(min_block_size, int):
                raise ConfigValidationError(
                    "fp4_export.min_block_size",
                    f"must be an integer, got {type(min_block_size).__name__}",
                )
            if min_block_size not in (4, 8, 16, 32, 64):
                raise ConfigValidationError(
                    "fp4_export.min_block_size",
                    f"must be a power of 2 in {{4, 8, 16, 32, 64}}, got {min_block_size}",
                )

        # --- laplacian_levels -------------------------------------------------
        laplacian_levels = fp4_export.get("laplacian_levels")
        if laplacian_levels is not None:
            if not isinstance(laplacian_levels, int):
                raise ConfigValidationError(
                    "fp4_export.laplacian_levels",
                    f"must be an integer, got {type(laplacian_levels).__name__}",
                )
            if laplacian_levels < 1:
                raise ConfigValidationError(
                    "fp4_export.laplacian_levels",
                    f"must be >= 1, got {laplacian_levels}",
                )

        # --- log_mode_enabled -------------------------------------------------
        log_mode_enabled = fp4_export.get("log_mode_enabled")
        if log_mode_enabled is not None and not isinstance(log_mode_enabled, bool):
            raise ConfigValidationError(
                "fp4_export.log_mode_enabled",
                f"must be a boolean, got {type(log_mode_enabled).__name__}",
            )

    # -- private: override resolution ------------------------------------------------

    def _apply_specialist_overrides(
        self,
        effective: Dict[str, Any],
        specialist_data: Dict[str, Any],
    ) -> None:
        """Deep-merge specialist overrides into *effective* config in-place."""
        spec_block = specialist_data.get("specialist", {})
        if not isinstance(spec_block, dict):
            return

        # base_model override: specialist.base_model -> training.base_model
        if "base_model" in spec_block:
            effective.setdefault("training", {})["base_model"] = spec_block["base_model"]

        # training.* overrides
        spec_training = spec_block.get("training", {})
        if isinstance(spec_training, dict):
            for key, value in spec_training.items():
                effective.setdefault("training", {})[key] = value

        # Phase 2: distill_loss_target and val_loss_threshold surfaced from specialist level
        for phase2_key in ("distill_loss_target", "val_loss_threshold"):
            if phase2_key in spec_block:
                effective.setdefault("training", {})[phase2_key] = spec_block[phase2_key]

        # Phase 2: per-specialist eval_gates deep-merged into evaluation.eval_gates
        spec_gates = spec_block.get("eval_gates")
        if isinstance(spec_gates, dict):
            effective_gates = effective.setdefault("evaluation", {}).setdefault("eval_gates", {})
            for gate_name, gate_config in spec_gates.items():
                effective_gates[gate_name] = gate_config

        # system_prompt and synthetic_prompts — surfaced as top-level specialist keys
        if "system_prompt" in spec_block:
            effective.setdefault("specialist", {})["system_prompt"] = spec_block["system_prompt"]

        if "synthetic_prompts" in spec_block:
            effective.setdefault("specialist", {})["synthetic_prompts"] = spec_block["synthetic_prompts"]

        if "niche_sources" in spec_block:
            effective.setdefault("specialist", {})["niche_sources"] = spec_block["niche_sources"]


# -- self-test (run: python config/loader.py) -------------------------------------

if __name__ == "__main__":
    import sys

    project_root = Path(__file__).resolve().parent.parent
    passed = 0
    failed = 0

    def check(name: str, condition: bool, detail: str = "") -> None:
        global passed, failed
        if condition:
            passed += 1
            print(f"  PASS  {name}")
        else:
            failed += 1
            print(f"  FAIL  {name}{' — ' + detail if detail else ''}")

    # Test 1: Basic loading
    try:
        loader = ConfigLoader(project_root)
        check("ConfigLoader(project_root) loads without error", True)
    except Exception as exc:
        check("ConfigLoader(project_root) loads without error", False, str(exc))
        sys.exit(1)

    # Test 2: endpoints and models present
    check("endpoints in global config", "endpoints" in loader._global_config)
    check("models in global config", "models" in loader._global_config)
    check("teacher_benchmark in global config", "teacher_benchmark" in loader._global_config)

    # Test 3: code specialist override (base_model differs from global)
    eff_code = loader.get_effective_config("code")
    check(
        "code specialist uses Qwen3-Coder base_model",
        eff_code["training"]["base_model"] == "mlx-community/Qwen3-Coder-30B-A3B-Instruct-bf16",
        eff_code["training"]["base_model"],
    )

    # Test 4: medical uses global default (no override)
    eff_med = loader.get_effective_config("medical")
    check(
        "medical uses global default base_model",
        eff_med["training"]["base_model"] == "mlx-community/Qwen3-30B-A3B-Instruct-2507-bf16",
        eff_med["training"]["base_model"],
    )

    # Test 5: unknown niche raises ConfigValidationError
    try:
        loader.get_effective_config("nonexistent")
        check("unknown niche raises ConfigValidationError", False, "no exception raised")
    except ConfigValidationError as exc:
        check("unknown niche raises ConfigValidationError", "nonexistent" in str(exc), str(exc))

    # Test 6: system_prompt surfaced
    check(
        "code specialist system_prompt surfaced",
        "You are a programming" in eff_code.get("specialist", {}).get("system_prompt", ""),
    )

    # Test 7: synthetic_prompts surfaced
    check(
        "code specialist synthetic_prompts surfaced",
        isinstance(eff_code.get("specialist", {}).get("synthetic_prompts"), list),
    )

    # Test 8: global keys preserved in effective config
    check("effective config preserves endpoints", "endpoints" in eff_code)
    check("effective config preserves paths", "paths" in eff_code)
    check("effective config preserves evaluation", "evaluation" in eff_code)

    # Test 9: fp4_export validation — no error on valid config
    try:
        fp4_export = loader._global_config.get("fp4_export", {})
        loader._validate_fp4_export(loader._global_config)
        check("fp4_export validation passes on valid config", True)
    except ConfigValidationError as exc:
        check("fp4_export validation passes on valid config", False, str(exc))

    # Test 10: fp4_export with missing block size raises error
    saved_fp4 = loader._global_config.get("fp4_export")
    if saved_fp4 and "error_thresholds" in saved_fp4:
        saved_et = dict(saved_fp4["error_thresholds"])
        # Simulate: remove block size 4
        bad_et = {k: v for k, v in saved_et.items() if k != 4 and k != "4"}
        loader._global_config["fp4_export"]["error_thresholds"] = bad_et
        try:
            loader._validate_fp4_export(loader._global_config)
            check("missing block size 4 raises ConfigValidationError", False, "no exception raised")
        except ConfigValidationError as exc:
            check("missing block size 4 raises ConfigValidationError", "missing required block size: 4" in str(exc), str(exc))
        # Restore
        loader._global_config["fp4_export"]["error_thresholds"] = saved_et

    # Test 11: negative max_mse raises ConfigValidationError
    if saved_fp4 and "error_thresholds" in saved_fp4:
        saved_et = dict(saved_fp4["error_thresholds"])
        bad_et = dict(saved_et)
        saved_64 = dict(saved_et.get(64, saved_et.get("64", {})))
        bad_et[64] = dict(saved_64)
        bad_et[64]["max_mse"] = -1.0
        loader._global_config["fp4_export"]["error_thresholds"] = bad_et
        try:
            loader._validate_fp4_export(loader._global_config)
            check("negative max_mse raises ConfigValidationError", False, "no exception raised")
        except ConfigValidationError as exc:
            check("negative max_mse raises ConfigValidationError",
                  "positive" in str(exc) and "-1" in str(exc), str(exc))
        # Restore
        loader._global_config["fp4_export"]["error_thresholds"] = saved_et

    # Test 12: ternary_delta out of range raises ConfigValidationError
    if saved_fp4:
        saved_delta = saved_fp4.get("ternary_delta")
        loader._global_config["fp4_export"]["ternary_delta"] = 1.5
        try:
            loader._validate_fp4_export(loader._global_config)
            check("ternary_delta=1.5 raises ConfigValidationError", False, "no exception raised")
        except ConfigValidationError as exc:
            check("ternary_delta=1.5 raises ConfigValidationError",
                  "1.5" in str(exc), str(exc))
        loader._global_config["fp4_export"]["ternary_delta"] = saved_delta

    # Test 13: min_block_size=3 raises ConfigValidationError
    if saved_fp4:
        saved_mbs = saved_fp4.get("min_block_size")
        loader._global_config["fp4_export"]["min_block_size"] = 3
        try:
            loader._validate_fp4_export(loader._global_config)
            check("min_block_size=3 raises ConfigValidationError", False, "no exception raised")
        except ConfigValidationError as exc:
            check("min_block_size=3 raises ConfigValidationError",
                  "power of 2" in str(exc) and "3" in str(exc), str(exc))
        loader._global_config["fp4_export"]["min_block_size"] = saved_mbs

    # Test 14: absent fp4_export block does not raise error
    saved_fp4_block = loader._global_config.pop("fp4_export", None)
    try:
        loader._validate_fp4_export(loader._global_config)
        check("absent fp4_export block succeeds (warning only)", True)
    except ConfigValidationError as exc:
        check("absent fp4_export block succeeds (warning only)", False, str(exc))
    if saved_fp4_block is not None:
        loader._global_config["fp4_export"] = saved_fp4_block

    print(f"\n  {passed} passed, {failed} failed")
    sys.exit(0 if failed == 0 else 1)
