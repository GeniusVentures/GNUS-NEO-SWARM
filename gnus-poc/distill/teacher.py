"""Multi-backend teacher API client with cost controls, retry, and circuit breaker.

Dispatches teacher calls to the correct backend (OpenAI or Anthropic) based on the
model's configured endpoint ``apiType``.  All backends produce a uniform response
wrapper so callers receive the same interface regardless of backend.
"""

import json
import os
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

import yaml

from distill.backends.openai_backend import OpenAIBackend
from distill.backends.anthropic_backend import AnthropicBackend
from distill.cascade import TeacherCascade
from distill.teacher_errors import (
    BackendNotFoundError,
    BudgetExceededError,
    CircuitBreakerOpenError,
    TeacherConfigError,
)

HTTP_NON_RETRYABLE = {400, 401, 402, 403, 404, 405, 422}
HTTP_RATE_LIMIT = 429

NON_RETRYABLE_EXCEPTIONS = (
    BudgetExceededError,
    CircuitBreakerOpenError,
    TeacherConfigError,
    BackendNotFoundError,
)

_SUPPORTED_API_TYPES = ("openai", "anthropic")

#: Shared cumulative-spend ledger. One file for every run and profile; the
#: teacher client is its only reader and writer.
BUDGET_STATE_FILE = "artifacts/.budget_state.json"
DEFAULT_BUDGET_CAP_USD = 5.0


def read_budget_state(project_root: Path) -> dict:
    """Read the shared spend ledger. Fails closed.

    The only reader of ``artifacts/.budget_state.json``. A missing file is a
    fresh ledger; a corrupt one is an error, never a reset to zero — silently
    forgetting recorded spend would re-open the cap this ledger exists to hold.
    The cumulative value is a flat-formula estimate; its key is persisted in
    the version-1 schema for compatibility with existing ledgers.

    Returns:
        ``{"cumulative_cost_usd": float, "version": int}``.
    """
    path = Path(project_root) / BUDGET_STATE_FILE
    if not path.exists():
        return {"cumulative_cost_usd": 0.0, "version": 1}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        spent = float(data["cumulative_cost_usd"])
        version = int(data.get("version", 1))
    except (json.JSONDecodeError, ValueError, TypeError, KeyError, OSError) as exc:
        raise TeacherConfigError(
            f"Shared budget ledger {path} is unreadable ({exc}). Repair or remove "
            f"it deliberately; spend will not be assumed to be zero."
        ) from exc
    if spent < 0:
        raise TeacherConfigError(f"Shared budget ledger {path} has negative spend {spent}")
    return {"cumulative_cost_usd": spent, "version": version}


def _scrub(text: str, secrets) -> str:
    """Remove every secret value from *text* so it can be recorded or shown."""
    for secret in secrets:
        if secret:
            text = text.replace(secret, "<redacted>")
    return text


def _token_counts(uniform) -> tuple:
    """Return ``(prompt_tokens, completion_tokens)`` from a backend's uniform dict.

    The provider bills a call whether or not it reports usage, so a missing or
    malformed count is a failure of that provider route, never a zero — and
    never a reason to retry (which would bill again). Raises ``TeacherConfigError``
    when either count is absent, negative or not an integer.
    """
    prompt = (uniform or {}).get("prompt_tokens") if isinstance(uniform, dict) else None
    completion = (uniform or {}).get("completion_tokens") if isinstance(uniform, dict) else None
    for name, value in (("prompt_tokens", prompt), ("completion_tokens", completion)):
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            raise TeacherConfigError(f"{name} is {value!r}")
    return prompt, completion


def _backend_class_for(api_type: str):
    """Resolve apiType string to backend class."""
    if api_type == "openai":
        return OpenAIBackend
    if api_type == "anthropic":
        return AnthropicBackend
    return None


class _ResponseWrapper:
    """Lightweight adapter that makes a uniform backend dict look like an
    OpenAI ``chat.completions.create`` response for backward compatibility."""

    def __init__(self, uniform: dict):
        class _Choice:
            def __init__(self, msg_content):
                self.message = _Choice._Message(msg_content)

            class _Message:
                def __init__(self, content):  # noqa: N805
                    self.content = content

        class _Usage:
            def __init__(self, prompt_tokens, completion_tokens):
                self.prompt_tokens = prompt_tokens
                self.completion_tokens = completion_tokens

        self.choices = [_Choice(uniform["content"])]
        self.usage = _Usage(uniform["prompt_tokens"], uniform["completion_tokens"])
        self._raw_response = uniform["raw_response"]


class TeacherClient:
    """Multi-backend teacher API client.

    Builds a backend registry from ``config/pipeline.yaml`` endpoints and
    dispatches each ``generate()`` call to the correct backend based on the
    model's endpoint ``apiType``.

    Backends are constructed lazily on first use so that test code can inject
    mock backends via ``client._backends`` without triggering real SDK imports.
    """

    def __init__(
        self,
        config_path: Optional[Path] = None,
        project_root: Optional[Path] = None,
        config: Optional[dict] = None,
    ):
        if project_root is None:
            project_root = Path(__file__).resolve().parent.parent
        self._project_root = project_root

        if config is not None:
            # An already-resolved (run-profile merged) config; skip file loading.
            self._config = config
        else:
            if config_path is None:
                config_path = project_root / "config" / "pipeline.yaml"
            self._config = self._load_config(config_path)

        # --- Endpoints & models (new two-layer config) ---
        endpoints_cfg = self._config.get("endpoints", {})
        models_cfg = self._config.get("models", {})
        teacher_cfg = self._config.get("teacher", {})

        if not endpoints_cfg:
            raise TeacherConfigError("No 'endpoints' block found in pipeline.yaml")
        if not models_cfg:
            raise TeacherConfigError("No 'models' block found in pipeline.yaml")

        self._models = models_cfg

        # --- Teacher settings ---
        self._default_max_tokens = int(teacher_cfg.get("max_tokens", 4096))
        self._default_temperature = float(teacher_cfg.get("temperature", 0.7))
        self._max_retries = int(teacher_cfg.get("max_retries", 3))
        self._backoff_base = float(teacher_cfg.get("backoff_base_seconds", 2.0))
        self._budget_cap = float(teacher_cfg.get("budget_cap_usd", 5.0))
        self._max_consecutive_failures = int(teacher_cfg.get("circuit_breaker_failure_threshold", 5))
        self._circuit_recovery_timeout = float(teacher_cfg.get("circuit_breaker_recovery_timeout", 60))
        # Run-profile switches (POC-D1): a run may drop the Fast-first cascade and
        # pin itself to cached teacher output only.
        self._cascade_enabled = bool(teacher_cfg.get("cascade", True))
        self._cache_only = bool(teacher_cfg.get("cache_only", False))

        # --- Backend registry (lazy) ---
        # Store endpoint configs so backends can be constructed on first use.
        # Keys: endpoint name.  Values: (endpoint_config, api_key).
        self._endpoint_registry = {}
        for endpoint_name, ep_cfg in endpoints_cfg.items():
            api_type = ep_cfg.get("apiType", "").lower()
            if api_type not in _SUPPORTED_API_TYPES:
                raise TeacherConfigError(
                    f"Unknown apiType '{ep_cfg.get('apiType')}' for endpoint "
                    f"'{endpoint_name}'. Supported: {list(_SUPPORTED_API_TYPES)}"
                )
            api_key = self._resolve_api_key(endpoint_name, api_type)
            self._endpoint_registry[endpoint_name] = (ep_cfg, api_key)

        # Secret values, for scrubbing anything derived from an SDK exception.
        self._api_keys = {key for _cfg, key in self._endpoint_registry.values()}

        # Lazily-created backend instances.  Tests may replace entries with mocks.
        self._backends = {}

        # --- Teacher cascade orchestrator ---
        teacher_benchmark = self._config.get("teacher_benchmark", {})
        level1_model = teacher_cfg.get("level1", list(self._models.keys())[0] if self._models else "deepseek-v4-fast")
        confidence_threshold = float(teacher_cfg.get("confidence_threshold", 0.7))
        self._cascade = TeacherCascade(
            teacher_client=self,
            benchmark_table=teacher_benchmark,
            level1_model=level1_model,
            confidence_threshold=confidence_threshold,
        )

        # --- Runtime state ---
        self._total_cost = 0.0
        self._budget_version = 1
        self._call_count = 0
        self._consecutive_failures = 0
        self._circuit_open = False
        self._circuit_opened_at = None
        self._circuit_half_open = False

        self._cost_log_path = project_root / "artifacts" / "api_cost.jsonl"
        self._error_log_path = project_root / "artifacts" / "api_errors.jsonl"
        self._cost_log_path.parent.mkdir(parents=True, exist_ok=True)

        self._budget_state_path = project_root / BUDGET_STATE_FILE
        self._load_budget_state()

    # ------------------------------------------------------------------
    # API key resolution
    # ------------------------------------------------------------------

    @staticmethod
    def _resolve_api_key(endpoint_name: str, api_type: str) -> str:
        """Resolve the API key for an endpoint.

        Priority:
        1. ``{ENDPOINT_NAME_UPPER}_API_KEY`` env var
        2. ``{API_TYPE_UPPER}_API_KEY`` env var (e.g. ``ANTHROPIC_API_KEY``)

        Raises:
            TeacherConfigError: If no API key is found.
        """
        candidates = [
            f"{endpoint_name.upper()}_API_KEY",
            f"{api_type.upper()}_API_KEY",
        ]
        for var_name in candidates:
            key = os.getenv(var_name)
            if key:
                return key
        raise TeacherConfigError(
            f"No API key found for endpoint '{endpoint_name}' ({api_type}). "
            f"Set one of: {', '.join(candidates)} in gnus-poc/.env or environment."
        )

    # ------------------------------------------------------------------
    # Config loading
    # ------------------------------------------------------------------

    def _load_config(self, config_path):
        with config_path.open() as f:
            return yaml.safe_load(f)

    # ------------------------------------------------------------------
    # Backend dispatch
    # ------------------------------------------------------------------

    def _get_or_create_backend(self, endpoint_name: str):
        """Return (possibly creating) the backend instance for an endpoint.

        Backends are created lazily so that tests may inject mocks into
        ``self._backends`` before any real SDK client is constructed.
        """
        if endpoint_name not in self._backends:
            ep_cfg, api_key = self._endpoint_registry[endpoint_name]
            api_type = ep_cfg.get("apiType", "").lower()
            backend_cls = _backend_class_for(api_type)
            # api_type is already validated in __init__, so backend_cls is not None
            self._backends[endpoint_name] = backend_cls(
                endpoint_config=ep_cfg,
                model_id="",  # placeholder — real model_id is set per-call
                api_key=api_key,
            )
        return self._backends[endpoint_name]

    def _resolve_backend(self, model_name: str):
        """Look up the backend instance for a model name.

        Args:
            model_name: Key in the ``models`` config block (e.g. ``"deepseek-v4-fast"``).

        Returns:
            A ``TeacherBackend`` instance.

        Raises:
            TeacherConfigError: If the model or its endpoint is unknown.
        """
        model_cfg = self._models.get(model_name)
        if model_cfg is None:
            raise TeacherConfigError(f"Unknown model '{model_name}'. Available: {list(self._models.keys())}")
        endpoint_name = model_cfg.get("endpoint")
        if endpoint_name is None:
            raise TeacherConfigError(f"Model '{model_name}' has no 'endpoint' configured.")
        if endpoint_name not in self._endpoint_registry:
            raise TeacherConfigError(f"Endpoint '{endpoint_name}' not found for model '{model_name}'.")
        return self._get_or_create_backend(endpoint_name)

    # ------------------------------------------------------------------
    # Cost estimation (delegates to backends)
    # ------------------------------------------------------------------

    def _estimate_cost(self, prompt_tokens: int, completion_tokens: int) -> float:
        # Use the default formula from TeacherBackend
        from distill.backends.base import TeacherBackend

        return TeacherBackend.estimate_cost(prompt_tokens, completion_tokens)

    # ------------------------------------------------------------------
    # Logging
    # ------------------------------------------------------------------

    def _log_cost(self, model_name: str, prompt_tokens: int, completion_tokens: int, cost: float):
        record = {
            "timestamp": datetime.now().isoformat(),
            "model": model_name,
            "prompt_tokens": prompt_tokens,
            "completion_tokens": completion_tokens,
            "cost_usd_estimated": round(cost, 6),
            "cumulative_cost_usd_estimated": round(self._total_cost, 6),
            "call_number": self._call_count,
        }
        with self._cost_log_path.open("a") as f:
            f.write(json.dumps(record) + "\n")

    def _log_error(self, error_type: str, status_code: Optional[int], detail: str):
        record = {
            "timestamp": datetime.now().isoformat(),
            "error_type": error_type,
            "status_code": status_code,
            "detail": detail,
        }
        with self._error_log_path.open("a") as f:
            f.write(json.dumps(record) + "\n")

    # ------------------------------------------------------------------
    # Budget state persistence (disk)
    # ------------------------------------------------------------------

    def _load_budget_state(self):
        """Load cumulative spend from the shared ledger (see :func:`read_budget_state`).

        If the file does not exist the budget starts at ``0.0``. A corrupt file
        raises ``TeacherConfigError``: spend is never assumed to be zero.
        The budget state file can be edited manually — it is a soft
        cost-control limit, not a security boundary (see T-04-01).
        """
        state = read_budget_state(self._project_root)
        self._total_cost = state["cumulative_cost_usd"]
        self._budget_version = state["version"]
        if self._budget_state_path.exists():
            print(f"Budget state loaded: ${self._total_cost:.4f} (estimated) of ${self._budget_cap:.2f}")

    def _save_budget_state(self):
        """Persist current cumulative spend to ``artifacts/.budget_state.json``.

        Called after every successful API call that adds cost.  Creates
        parent directories if they do not exist.
        """
        self._budget_state_path.parent.mkdir(parents=True, exist_ok=True)
        data = {
            "cumulative_cost_usd": round(self._total_cost, 6),
            "budget_cap_usd": self._budget_cap,
            "last_updated": datetime.now(timezone.utc).isoformat(),
            "version": self._budget_version,
        }
        self._budget_state_path.write_text(json.dumps(data, indent=2) + "\n")

    def reset_budget(self):
        """Reset cumulative spend to zero and persist the change.

        Used by the pipeline runner when the ``--reset-budget`` CLI flag
        is passed.
        """
        self._total_cost = 0.0
        self._save_budget_state()
        print("Budget reset — cumulative spend set to $0.00")

    # ------------------------------------------------------------------
    # Circuit breaker & budget (runtime gates)
    # ------------------------------------------------------------------

    def _check_circuit(self):
        """Gate API calls through a half-open circuit breaker.

        **Closed:**  calls proceed normally.
        **Open:**    calls are blocked for ``recovery_timeout`` seconds.
                     After the timeout elapses the circuit transitions to
                     *half-open* — the next call is allowed as a probe.
        **Half-open:** a single probe call is permitted.  If it succeeds
                     the circuit closes.  If it fails the circuit re-opens
                     with a fresh recovery timer.

        Raises:
            CircuitBreakerOpenError: When the circuit is open and the
                recovery timeout has not elapsed.
        """
        if not self._circuit_open:
            return  # circuit closed — allow calls

        if self._circuit_opened_at is None:
            return  # safety: should not happen

        elapsed = (datetime.now(timezone.utc) - self._circuit_opened_at).total_seconds()
        if elapsed >= self._circuit_recovery_timeout:
            self._circuit_half_open = True
            return  # allow one probe request

        remaining = self._circuit_recovery_timeout - elapsed
        raise CircuitBreakerOpenError(f"Circuit breaker open. {remaining:.0f}s remaining until half-open probe.")

    def _check_budget(self):
        """Raise ``BudgetExceededError`` when cumulative spend hits the cap.

        Budget enforcement reads the persisted total from disk on startup
        (see ``_load_budget_state``), so the cap applies across runs.
        """
        if self.budget_exhausted():
            raise BudgetExceededError(
                f"Budget cap exceeded: ${self._total_cost:.4f} (estimated) >= ${self._budget_cap:.2f}"
            )

    def budget_exhausted(self) -> bool:
        """``True`` once recorded cumulative spend has reached the cap.

        The one home of the cap rule; preflight and every caller read this
        rather than restating the comparison.
        """
        return self._total_cost >= self._budget_cap

    # ------------------------------------------------------------------
    # Retry classification
    # ------------------------------------------------------------------

    def _is_retryable(self, exception: Exception) -> bool:
        status_code = getattr(exception, "status_code", None)
        if status_code is not None:
            if status_code in HTTP_NON_RETRYABLE:
                return False
            if status_code == HTTP_RATE_LIMIT:
                return True
        return True

    # ------------------------------------------------------------------
    # Core API call
    # ------------------------------------------------------------------

    def _call_api(self, model_name: str, messages, **kwargs):
        """Execute an API call through the correct backend with retry + circuit breaker.

        Circuit breaker state machine:

        * **Closed** → calls proceed; after ``failure_threshold`` consecutive
          failures the circuit **opens** with a timestamp.
        * **Open** → calls are blocked for ``recovery_timeout`` seconds.
        * **Half-open** → one probe call is allowed.  Success **closes** the
          circuit.  Failure **re-opens** it with a fresh recovery timer.

        Args:
            model_name: Key from the ``models`` config block.
            messages: List of message dicts (OpenAI format).
            **kwargs: Passed to ``backend.generate()`` (max_tokens, temperature, etc.).

        Returns:
            ``_ResponseWrapper`` with ``.choices[0].message.content`` and ``.usage``.
        """
        if self._cache_only:
            # Replay kill switch: refuse before any gate that could mask it.
            raise TeacherConfigError(
                "teacher.cache_only is true for this run: teacher calls are disabled "
                "(replay from the approved cache; a cache miss must fail, not call out)"
            )
        self._check_circuit()
        self._check_budget()

        backend = self._resolve_backend(model_name)

        # Set the actual model identifier for this call (validated by _resolve_backend)
        model_cfg = self._models[model_name]
        backend._model_id = model_cfg.get("model_id", model_name)

        # Apply defaults for max_tokens and temperature if not explicitly passed
        max_tokens = kwargs.pop("max_tokens", self._default_max_tokens)
        temperature = kwargs.pop("temperature", self._default_temperature)

        last_exception = RuntimeError("max_retries set to 0")
        for attempt in range(self._max_retries):
            try:
                uniform = backend.generate(
                    messages=messages,
                    max_tokens=max_tokens,
                    temperature=temperature,
                    **kwargs,
                )
                # The provider has billed this call by now. A response without
                # usable token counts must not be retried (that would bill again
                # while recording nothing) and must not be treated as free:
                # charge the worst case, then refuse.
                try:
                    prompt_tokens, completion_tokens = _token_counts(uniform)
                except TeacherConfigError as exc:
                    self._charge(model_name, 0, max_tokens)
                    raise TeacherConfigError(
                        f"Teacher '{model_name}' returned no usable token usage "
                        f"({exc}); charged the maximum estimate and not retrying."
                    ) from exc
                # Success — close the circuit if it was half-open
                if self._circuit_half_open:
                    self._circuit_open = False
                    self._circuit_half_open = False
                    self._circuit_opened_at = None
                    print("Circuit breaker closed — half-open probe succeeded")
                self._charge(model_name, prompt_tokens, completion_tokens)
                return _ResponseWrapper(uniform)
            except NON_RETRYABLE_EXCEPTIONS:
                raise
            except Exception as e:
                last_exception = e
                if not self._is_retryable(e):
                    raise
                self._consecutive_failures += 1
                self._log_error(type(e).__name__, getattr(e, "status_code", None), _scrub(str(e), self._api_keys))

                if self._consecutive_failures >= self._max_consecutive_failures:
                    if self._circuit_half_open:
                        # Half-open probe failed — re-open with fresh timer
                        self._circuit_half_open = False
                        self._circuit_opened_at = datetime.now(timezone.utc)
                        raise CircuitBreakerOpenError("Half-open probe failed. Circuit re-opened.") from e
                    if not self._circuit_open:
                        # Open the circuit for the first time
                        self._circuit_open = True
                        self._circuit_opened_at = datetime.now(timezone.utc)
                        self._circuit_half_open = False
                        raise CircuitBreakerOpenError(
                            f"Circuit breaker opened after {self._consecutive_failures} consecutive failures."
                        ) from e

                if attempt < self._max_retries - 1:
                    delay = self._backoff_base * (2**attempt)
                    time.sleep(delay)

        raise last_exception

    # ------------------------------------------------------------------
    # Accounting (the one place spend is added to the ledger)
    # ------------------------------------------------------------------

    def _charge(self, model_name: str, prompt_tokens: int, completion_tokens: int) -> None:
        """Add one billed call to the ledger and persist it immediately."""
        cost = self._estimate_cost(prompt_tokens, completion_tokens)
        self._total_cost += cost
        self._log_cost(model_name, prompt_tokens, completion_tokens, cost)
        self._save_budget_state()

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def generate(self, model_name: Optional[str] = None, messages=None, **kwargs):
        """Generate a completion through the appropriate backend.

        Args:
            model_name: Model key from the ``models`` config block.  If ``None``,
                defaults to ``teacher.level1`` from pipeline.yaml.
            messages: List of message dicts (OpenAI format).
            **kwargs: Extra parameters forwarded to the backend.

        Returns:
            ``_ResponseWrapper`` with ``.choices[0].message.content`` and ``.usage``.
        """
        if model_name is None:
            model_name = self._config["teacher"].get("level1", list(self._models.keys())[0])
        if messages is None:
            raise TeacherConfigError("messages parameter is required")

        # Accounting happens inside _call_api at the moment each attempt
        # returns, so a billed call is never lost between success and ledger.
        response = self._call_api(model_name, messages, **kwargs)
        self._consecutive_failures = 0
        self._call_count += 1
        return response

    def generate_with_logprobs(self, model_name: Optional[str] = None, messages=None, **kwargs):
        """Generate with log-probabilities (OpenAI-compatible endpoints only).

        Args:
            model_name: Model key (defaults to ``teacher.level1``).
            messages: List of message dicts.
            **kwargs: Extra parameters.

        Returns:
            ``_ResponseWrapper`` with logprobs data.
        """
        kwargs["logprobs"] = True
        kwargs["top_logprobs"] = kwargs.get("top_logprobs", 20)
        return self.generate(model_name, messages, **kwargs)

    def generate_with_cascade(self, messages, domain="encyclopedic", **kwargs):
        """Generate a completion using the multi-teacher cascade.

        Routes through ``TeacherCascade.execute()``: Level 1 always runs;
        Level 2 is invoked only when Level 1 confidence is below threshold
        and the best Level 2 teacher is selected from the benchmark table.

        Args:
            messages: List of message dicts (OpenAI format).
            domain: Specialist niche name (e.g. ``"code"``, ``"medical"``).
                Defaults to ``"encyclopedic"``.
            **kwargs: Extra parameters forwarded to each teacher call.

        Returns:
            ``_ResponseWrapper`` with ``.choices[0].message.content`` set to
            the cascade's final content.  The raw response payload is the
            cascade result dict (for logging / inspection).

        Raises:
            TeacherConfigError: If ``teacher.cascade`` is false for this run
                (POC-D1 drops the mandatory Fast-first level).
        """
        if not self._cascade_enabled:
            raise TeacherConfigError(
                "teacher.cascade is false for this run; call generate(model_name=...) "
                "with one of: " + ", ".join(sorted(self._models))
            )
        result = self._cascade.execute(messages, domain, **kwargs)
        uniform = {
            "content": result.final_content,
            "prompt_tokens": 0,
            "completion_tokens": 0,
            "raw_response": result.to_dict(),
        }
        return _ResponseWrapper(uniform)

    # ------------------------------------------------------------------
    # Model confirmation (free probes — never a completion)
    # ------------------------------------------------------------------

    def describe_models(self, model_names) -> dict:
        """Confirm configured teachers against their endpoints before paid work.

        Asks each endpoint which models it lists and which provider model sits
        behind each alias (LiteLLM ``/model/info``). No completion is requested
        and no budget is consumed.

        Args:
            model_names: Keys from the ``models`` config block.

        Returns:
            ``{model_name: {"model_id", "endpoint", "listed", "provider_model"}}``
            where ``listed`` is ``True``/``False`` when the endpoint answered and
            ``None`` when it cannot list models (unverified).

        Raises:
            TeacherConfigError: If a name is not in the ``models`` block.
        """
        report = {}
        for model_name in model_names:
            model_cfg = self._models.get(model_name)
            if model_cfg is None:
                raise TeacherConfigError(f"Unknown model '{model_name}'. Available: {list(self._models.keys())}")
            endpoint_name = model_cfg.get("endpoint")
            model_id = model_cfg.get("model_id", model_name)
            entry = {
                "model_id": model_id,
                "endpoint": endpoint_name,
                "listed": None,
                "provider_model": None,
                "detail": None,
            }
            try:
                backend = self._resolve_backend(model_name)
                entry["listed"] = model_id in backend.list_models()
                entry["provider_model"] = backend.provider_mapping().get(model_id)
            except NotImplementedError:
                pass  # endpoint cannot list models: stays unverified
            except Exception as exc:
                # Endpoint down, key refused, or a /model/info payload we do not
                # understand. Report it; a failed probe is never a confirmation.
                # A listing already obtained from /models is a fact and is kept;
                # only the step that failed is marked unknown. Just the exception
                # class and message are kept — never the request (which carries
                # the key) — and the message is scrubbed in case an SDK echoes it.
                entry["detail"] = _scrub(f"{type(exc).__name__}: {exc}", self._api_keys)
            report[model_name] = entry
        return report

    # ------------------------------------------------------------------
    # Properties
    # ------------------------------------------------------------------

    @property
    def cascade_enabled(self):
        return self._cascade_enabled

    @property
    def cache_only(self):
        return self._cache_only

    @property
    def total_cost(self):
        return self._total_cost

    @property
    def budget_cap(self):
        return self._budget_cap

    @property
    def circuit_open(self):
        return self._circuit_open

    @property
    def call_count(self):
        return self._call_count
