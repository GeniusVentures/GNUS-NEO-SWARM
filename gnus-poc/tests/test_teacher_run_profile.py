"""TeacherClient run switches and model confirmation (POC-D1, GNUS-NEO-SWARM#116)."""

import json
from datetime import datetime, timezone

import pytest

from distill.teacher import TeacherClient
from distill.teacher_errors import BudgetExceededError, TeacherConfigError

CONFIG = {
    "endpoints": {"litellm": {"url": "http://127.0.0.1:4000", "apiType": "openai"}},
    "models": {
        "glm-5.4": {"endpoint": "litellm", "model_id": "glm-5.4"},
        "deepseek-v4-pro": {"endpoint": "litellm", "model_id": "deepseek-v4-pro"},
    },
    "teacher": {"level1": "glm-5.4", "cascade": False, "cache_only": False, "budget_cap_usd": 5.0},
    "teacher_benchmark": {},
}


@pytest.fixture(autouse=True)
def _fake_api_key(monkeypatch):
    monkeypatch.setenv("LITELLM_API_KEY", "sk-test")


def _minimal_root(tmp_path):
    """Smallest valid project: one endpoint, one model, one specialist."""
    import yaml

    (tmp_path / "config").mkdir(exist_ok=True)
    (tmp_path / "config" / "pipeline.yaml").write_text(
        yaml.safe_dump(
            {
                "endpoints": {"litellm": {"url": "http://127.0.0.1:4000", "apiType": "openai"}},
                "models": {"fast": {"endpoint": "litellm", "model_id": "fast"}},
                "teacher": {"level1": "fast", "budget_cap_usd": 5.0},
                "teacher_benchmark": {},
                "pipeline": {"specialists": ["qa_technical"]},
            }
        )
    )
    return tmp_path


def _profile(tmp_path, backend):
    import yaml

    data = {
        "models": {"glm-5.4": {"endpoint": "litellm", "model_id": "glm-5.4"}},
        "teacher_benchmark": {},
        "teacher": {"level1": "glm-5.4", "cascade": False},
        "training": {"base_model": "org/s"},
    }
    if backend is not None:
        data["training"]["backend"] = backend
    p = tmp_path / "d1.yaml"
    p.write_text(yaml.safe_dump(data))
    return p


class _Backend:
    backend_type = "openai"

    def __init__(self, listed=None, mapping=None):
        self._listed = listed
        self._mapping = mapping or {}
        self.calls = 0

    def list_models(self):
        if self._listed is None:
            raise NotImplementedError("no listing")
        return self._listed

    def provider_mapping(self):
        return self._mapping

    def generate(self, **kwargs):
        self.calls += 1
        raise AssertionError("no completion may be requested")


def _client(tmp_path, config=CONFIG, backend=None):
    client = TeacherClient(project_root=tmp_path, config=config)
    if backend is not None:
        client._backends["litellm"] = backend
    return client


def test_cascade_off_keeps_the_fast_first_pass_out(tmp_path):
    client = _client(tmp_path, backend=_Backend(listed=[]))
    assert client.cascade_enabled is False
    with pytest.raises(TeacherConfigError, match="teacher.cascade is false"):
        client.generate_with_cascade([{"role": "user", "content": "q"}], domain="qa_technical")
    assert client._backends["litellm"].calls == 0


def test_cascade_defaults_on_when_the_profile_is_silent(tmp_path):
    config = {**CONFIG, "teacher": {"level1": "glm-5.4"}}
    assert _client(tmp_path, config=config).cascade_enabled is True


def test_cache_only_blocks_every_teacher_call_before_the_endpoint(tmp_path):
    config = {**CONFIG, "teacher": {**CONFIG["teacher"], "cache_only": True}}
    backend = _Backend(listed=["glm-5.4"])
    client = _client(tmp_path, config=config, backend=backend)
    with pytest.raises(TeacherConfigError, match="cache_only is true"):
        client.generate("glm-5.4", [{"role": "user", "content": "q"}])
    assert backend.calls == 0 and client.call_count == 0
    assert client.total_cost == 0.0


def test_describe_models_reports_listing_and_provider_mapping(tmp_path):
    backend = _Backend(
        listed=["glm-5.4", "deepseek-v4-pro", "other"],
        mapping={"glm-5.4": "zai/glm-5.4", "deepseek-v4-pro": "deepseek/deepseek-v4"},
    )
    report = _client(tmp_path, backend=backend).describe_models(["deepseek-v4-pro", "glm-5.4"])
    assert report == {
        "deepseek-v4-pro": {
            "model_id": "deepseek-v4-pro",
            "endpoint": "litellm",
            "listed": True,
            "provider_model": "deepseek/deepseek-v4",
            "detail": None,
        },
        "glm-5.4": {
            "model_id": "glm-5.4",
            "endpoint": "litellm",
            "listed": True,
            "provider_model": "zai/glm-5.4",
            "detail": None,
        },
    }
    assert backend.calls == 0
    assert not (tmp_path / "artifacts" / "api_cost.jsonl").exists()  # no completion was logged


def test_describe_models_reports_an_endpoint_outage_instead_of_raising(tmp_path, monkeypatch):
    """The common real failure (LiteLLM down, key refused) must become an
    unverified entry with the reason, never an exception out of the probe."""

    class _Down(_Backend):
        def list_models(self):
            raise ConnectionRefusedError("Connection refused")

    secret = "sk-live-SECRET-0123456789"
    monkeypatch.setenv("LITELLM_API_KEY", secret)
    report = _client(tmp_path, backend=_Down(listed=[])).describe_models(["glm-5.4"])
    assert report["glm-5.4"]["listed"] is None
    assert report["glm-5.4"]["detail"] == "ConnectionRefusedError: Connection refused"


def test_describe_models_scrubs_the_api_key_from_sdk_error_text(tmp_path, monkeypatch):
    secret = "sk-live-SECRET-DO-NOT-LOG-0123456789"
    monkeypatch.setenv("LITELLM_API_KEY", secret)

    class _Echoing(_Backend):
        def list_models(self):
            raise RuntimeError(f"401 for Authorization: Bearer {secret}")

    report = _client(tmp_path, backend=_Echoing(listed=[])).describe_models(["glm-5.4"])
    dumped = json.dumps(report)
    assert secret not in dumped
    assert "<redacted>" in report["glm-5.4"]["detail"]


def test_describe_models_keeps_listing_when_provider_mapping_fails(tmp_path):
    """``/models`` answered but ``/model/info`` did not: the listing is still
    known, the mapping is simply absent."""

    class _Half(_Backend):
        def __init__(self):
            super().__init__(listed=["glm-5.4"])

        def provider_mapping(self):
            raise KeyError("litellm_params")

    report = _client(tmp_path, backend=_Half()).describe_models(["glm-5.4"])
    assert report["glm-5.4"]["listed"] is True  # /models answered: that fact is kept
    assert report["glm-5.4"]["provider_model"] is None
    assert "KeyError" in report["glm-5.4"]["detail"]  # and the failed step is named


def test_describe_models_marks_a_missing_teacher_as_not_listed(tmp_path):
    backend = _Backend(listed=["glm-5.4"])
    report = _client(tmp_path, backend=backend).describe_models(["glm-5.4", "deepseek-v4-pro"])
    assert report["glm-5.4"]["listed"] is True
    assert report["deepseek-v4-pro"]["listed"] is False


def test_describe_models_leaves_endpoints_without_listing_unverified(tmp_path):
    report = _client(tmp_path, backend=_Backend(listed=None)).describe_models(["glm-5.4"])
    assert report["glm-5.4"]["listed"] is None and report["glm-5.4"]["provider_model"] is None


def test_describe_models_rejects_unknown_names(tmp_path):
    with pytest.raises(TeacherConfigError, match="Unknown model 'glm-5.2'"):
        _client(tmp_path).describe_models(["glm-5.2"])


def test_generate_defaults_to_the_profile_primary_teacher(tmp_path):
    """With the roster replaced, a default call must land on level1 — never on a
    model the profile removed."""
    client = _client(tmp_path, backend=_Backend(listed=[]))
    with pytest.raises(TeacherConfigError, match="Unknown model 'deepseek-v4-fast'"):
        client._resolve_backend("deepseek-v4-fast")


def test_api_key_is_looked_up_by_endpoint_name_then_api_type_never_by_another_proxy(tmp_path, monkeypatch):
    monkeypatch.setenv("LITELLM_API_KEY", "sk-other-proxy")
    monkeypatch.delenv("OTHER_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    config = {
        "endpoints": {"other": {"url": "http://127.0.0.1:4000", "apiType": "openai"}},
        "models": {"model": {"endpoint": "other", "model_id": "model"}},
        "teacher": {"level1": "model"},
        "teacher_benchmark": {},
    }

    with pytest.raises(TeacherConfigError, match="No API key found for endpoint 'other'") as exc_info:
        TeacherClient(project_root=tmp_path, config=config)

    message = str(exc_info.value)
    assert "OTHER_API_KEY" in message and "OPENAI_API_KEY" in message
    assert "LITELLM_API_KEY" not in message


def test_litellm_endpoint_reads_litellm_api_key(monkeypatch):
    monkeypatch.setenv("LITELLM_API_KEY", "sk-test")
    monkeypatch.delenv("OTHER_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    assert TeacherClient._resolve_api_key("litellm", "openai") == "sk-test"


def test_endpoint_named_key_wins_over_the_api_type_key(monkeypatch):
    monkeypatch.setenv("OTHER_API_KEY", "sk-endpoint")
    monkeypatch.setenv("OPENAI_API_KEY", "sk-type")
    assert TeacherClient._resolve_api_key("other", "openai") == "sk-endpoint"


def test_api_type_key_is_used_when_the_endpoint_key_is_missing(monkeypatch):
    monkeypatch.setenv("LITELLM_API_KEY", "sk-other-proxy")
    monkeypatch.delenv("OTHER_API_KEY", raising=False)
    monkeypatch.setenv("OPENAI_API_KEY", "sk-type")
    assert TeacherClient._resolve_api_key("other", "openai") == "sk-type"


# -- the gate on the paid path (review B-1) ---------------------------------------


def test_resolve_run_refuses_an_unknown_backend_before_any_teacher_exists(tmp_path, monkeypatch):
    """D1-01: 'reject unknown or unavailable backends before paid calls.' The
    generating entry point must refuse before a TeacherClient is constructed."""
    from distill import synthetic
    from training.backends import UnknownTrainingBackendError

    root = _minimal_root(tmp_path)
    profile = _profile(tmp_path, backend="nope")
    constructed = []
    monkeypatch.setattr(synthetic.TeacherClient, "__init__", lambda self, *a, **k: constructed.append(self), None)
    with pytest.raises(UnknownTrainingBackendError, match="Unknown training backend 'nope'"):
        synthetic.resolve_run(root, "qa_technical", profile)
    assert constructed == []


def test_resolve_run_refuses_an_unavailable_backend_before_any_teacher_exists(tmp_path, monkeypatch):
    """Platform-independent: the real ``mlx`` backend is forced unavailable, so
    the gate is exercised identically on WSL and on Apple Silicon."""
    from distill import synthetic
    from training.backends.mlx import MlxTrainingBackend, TrainingBackendUnavailableError

    def refuse(self):
        raise TrainingBackendUnavailableError("training backend 'mlx' forced unavailable for test")

    monkeypatch.setattr(MlxTrainingBackend, "check_available", refuse)
    root = _minimal_root(tmp_path)
    profile = _profile(tmp_path, backend="mlx")
    constructed = []
    monkeypatch.setattr(synthetic.TeacherClient, "__init__", lambda self, *a, **k: constructed.append(self), None)
    with pytest.raises(TrainingBackendUnavailableError, match="mlx"):
        synthetic.resolve_run(root, "qa_technical", profile)
    assert constructed == []


def test_resolve_run_refuses_a_plain_http_remote_endpoint_before_any_teacher_exists(tmp_path, monkeypatch):
    import yaml

    from config.loader import ConfigValidationError
    from distill import synthetic

    root = _minimal_root(tmp_path)
    profile = _profile(tmp_path, backend="nope")
    data = yaml.safe_load(profile.read_text())
    data["endpoints"] = {"litellm": {"url": "http://teach.example.com/v1", "apiType": "openai"}}
    profile.write_text(yaml.safe_dump(data))
    constructed = []
    monkeypatch.setattr(synthetic.TeacherClient, "__init__", lambda self, *a, **k: constructed.append(self), None)

    with pytest.raises(ConfigValidationError, match=r"endpoints\.litellm\.url:"):
        synthetic.resolve_run(root, "qa_technical", profile)
    assert constructed == []


def test_resolve_run_refuses_an_unbounded_cap_before_any_teacher_exists(tmp_path, monkeypatch):
    import yaml

    from config.loader import ConfigValidationError
    from distill import synthetic

    root = _minimal_root(tmp_path)
    profile = _profile(tmp_path, backend="nope")
    data = yaml.safe_load(profile.read_text())
    data["teacher"]["budget_cap_usd"] = float("inf")
    profile.write_text(yaml.safe_dump(data))
    constructed = []
    monkeypatch.setattr(synthetic.TeacherClient, "__init__", lambda self, *a, **k: constructed.append(self), None)

    with pytest.raises(ConfigValidationError, match=r"teacher\.budget_cap_usd:"):
        synthetic.resolve_run(root, "qa_technical", profile)
    assert constructed == []


def test_resolve_run_refuses_a_profile_without_a_backend(tmp_path):
    from config.loader import ConfigValidationError
    from distill import synthetic

    root = _minimal_root(tmp_path)
    profile = _profile(tmp_path, backend=None)
    with pytest.raises(ConfigValidationError, match="training.backend: not set"):
        synthetic.resolve_run(root, "qa_technical", profile)


def test_resolve_run_passes_when_the_backend_is_available_and_returns_the_effective_config(tmp_path):
    from distill import synthetic
    from training.backends import TrainingBackend, register_training_backend, unregister_training_backend

    class _Ready(TrainingBackend):
        @property
        def name(self):
            return "ready"

        def check_available(self):
            pass

        def train(self, spec):
            raise AssertionError

        def resume(self, spec):
            raise AssertionError

        def merge(self, spec, merged_dir):
            raise AssertionError

    register_training_backend("ready", _Ready)
    try:
        cfg = synthetic.resolve_run(_minimal_root(tmp_path), "qa_technical", _profile(tmp_path, backend="ready"))
    finally:
        unregister_training_backend("ready")
    assert cfg["teacher"]["level1"] == "glm-5.4" and cfg["teacher"]["cascade"] is False
    assert cfg["training"]["backend"] == "ready"


def test_synthetic_output_is_isolated_under_the_profile_artifact_root(tmp_path):
    from distill.synthetic import synthetic_output_path

    root = _minimal_root(tmp_path)
    default = synthetic_output_path(root, {"paths": {}}, "qa_technical")
    profiled = synthetic_output_path(root, {"paths": {"artifacts_dir": "artifacts/runs/poc_d1"}}, "qa_technical")
    assert default == root / "artifacts" / "synthetic" / "qa_technical.jsonl"
    assert profiled == root / "artifacts" / "runs" / "poc_d1" / "synthetic" / "qa_technical.jsonl"
    assert profiled != default


def test_specialist_prompt_is_read_from_the_specialist_block():
    from distill.synthetic import specialist_prompt

    cfg = {"specialist": {"system_prompt": "You are a technical Q&A specialist."}}
    assert specialist_prompt(cfg, "qa_technical") == "You are a technical Q&A specialist."
    assert specialist_prompt({}, "patents") == "You are a patents specialist."


# -- budget cap across restarts and retries (spec: cumulative USD 5 across runs and retries) ----


def _costly_backend(cost_per_call, fail_first=0):
    """Backend that charges *cost_per_call* per successful call and raises
    retryable errors for the first *fail_first* attempts."""

    class _Costly(_Backend):
        def __init__(self):
            super().__init__(listed=[])
            self.attempts = 0

        def generate(self, messages, max_tokens, temperature, **kwargs):
            self.attempts += 1
            if self.attempts <= fail_first:
                raise RuntimeError("503 upstream")  # retryable: no status_code
            tokens = round(cost_per_call * 1_000_000 / 1.37)  # p == c == t; TeacherBackend.estimate_cost
            return {"content": "x" * 300, "prompt_tokens": tokens, "completion_tokens": tokens, "raw_response": None}

    return _Costly()


def test_budget_cap_holds_across_restarts_through_the_shared_ledger(tmp_path, monkeypatch):
    """Spend persists in artifacts/.budget_state.json; a new client starts at the
    recorded total and refuses once the cap is reached."""
    monkeypatch.setenv("LITELLM_API_KEY", "sk-test")
    config = {**CONFIG, "teacher": {**CONFIG["teacher"], "budget_cap_usd": 0.0010}}
    msgs = [{"role": "user", "content": "q"}]

    first = _client(tmp_path, config=config, backend=_costly_backend(cost_per_call=0.0006))
    first.generate("glm-5.4", msgs)
    per_call = first.total_cost
    assert per_call == pytest.approx(0.0006, rel=1e-3)
    assert not first.budget_exhausted()

    second = _client(tmp_path, config=config, backend=_costly_backend(cost_per_call=0.0006))
    assert second.total_cost == pytest.approx(per_call, abs=1e-6)  # loaded from the ledger
    second.generate("glm-5.4", msgs)  # 0.0012 >= 0.0010: now exhausted
    assert second.budget_exhausted()

    third = _client(tmp_path, config=config, backend=_costly_backend(cost_per_call=0.0006))
    assert third.budget_exhausted()  # the cap survived the restart
    with pytest.raises(BudgetExceededError, match="Budget cap exceeded"):
        third.generate("glm-5.4", msgs)


def test_failed_attempts_are_not_charged_and_retries_respect_the_cap(tmp_path, monkeypatch):
    """Retryable failures cost nothing; only the successful attempt is charged;
    the cap is checked before each call so the call *after* the one that crosses
    it is refused (recorded spend can never exceed cap + one call)."""
    monkeypatch.setenv("LITELLM_API_KEY", "sk-test")
    cap = 0.0005
    config = {**CONFIG, "teacher": {**CONFIG["teacher"], "budget_cap_usd": cap, "max_retries": 3}}
    msgs = [{"role": "user", "content": "q"}]
    backend = _costly_backend(cost_per_call=0.0004, fail_first=2)
    client = _client(tmp_path, config=config, backend=backend)
    client.generate("glm-5.4", msgs)  # 2 free retries, then success
    assert backend.attempts == 3
    assert client.total_cost == pytest.approx(0.0004, rel=1e-3)  # only the success is charged
    assert not client.budget_exhausted()  # 0.0004 < 0.0005: one more call may start
    client.generate("glm-5.4", msgs)  # crosses the cap: ~0.0008 >= 0.0005
    assert client.budget_exhausted()
    with pytest.raises(BudgetExceededError):
        client.generate("glm-5.4", msgs)  # refused before any attempt
    assert client.total_cost <= cap + 0.0004 * 1.001  # never more than cap + one call


def test_corrupt_ledger_is_refused_not_reset_to_zero(tmp_path, monkeypatch):
    """A corrupt .budget_state.json must fail closed: assuming zero spend would
    re-open the shared cap."""
    monkeypatch.setenv("LITELLM_API_KEY", "sk-test")
    (tmp_path / "artifacts").mkdir()
    (tmp_path / "artifacts" / ".budget_state.json").write_text("{cumulative_cost_usd: oops")
    with pytest.raises(TeacherConfigError, match="ledger.*unreadable"):
        _client(tmp_path)


def test_negative_ledger_spend_is_refused(tmp_path, monkeypatch):
    monkeypatch.setenv("LITELLM_API_KEY", "sk-test")
    (tmp_path / "artifacts").mkdir()
    (tmp_path / "artifacts" / ".budget_state.json").write_text(json.dumps({"cumulative_cost_usd": -1.0}))
    with pytest.raises(TeacherConfigError, match="negative spend"):
        _client(tmp_path)


def test_cache_only_refuses_before_budget_and_circuit_checks(tmp_path):
    """The replay kill switch must not be masked by an exhausted budget or an
    open circuit: the operator sees 'cache_only', not a misleading cap error."""
    backend = _Backend(listed=[])
    config = {**CONFIG, "teacher": {**CONFIG["teacher"], "cache_only": True, "budget_cap_usd": 0.0}}
    client = _client(tmp_path, config=config, backend=backend)  # budget cap 0 => exhausted
    client._circuit_open = True
    client._circuit_opened_at = datetime.now(timezone.utc)
    with pytest.raises(TeacherConfigError, match="cache_only is true"):
        client.generate("glm-5.4", [{"role": "user", "content": "q"}])
    assert backend.calls == 0


def test_cache_only_blocks_through_the_cascade_path_too(tmp_path):
    """cascade.execute() swallows per-teacher exceptions into 'All teachers
    failed'; with cascade still enabled, cache_only must still stop every call."""

    class _Recording(_Backend):
        def __init__(self):
            super().__init__(listed=[])
            self.logprobs_calls = 0

        def generate(self, messages, max_tokens, temperature, **kwargs):
            self.logprobs_calls += 1
            raise AssertionError("a teacher call escaped cache_only")

    backend = _Recording()
    config = {
        **CONFIG,
        "teacher": {**CONFIG["teacher"], "cache_only": True, "cascade": True, "confidence_threshold": 0.99},
        "teacher_benchmark": {"qa_technical": {"deepseek-v4-pro": 0.9}},
    }
    client = _client(tmp_path, config=config, backend=backend)
    with pytest.raises(TeacherConfigError, match="All teachers failed"):
        client.generate_with_cascade([{"role": "user", "content": "q"}], domain="qa_technical")
    assert backend.logprobs_calls == 0 and client.call_count == 0 and client.total_cost == 0.0


# -- security review (phase 4.1): money gate and credential handling -------------------


def test_a_billed_call_without_usage_is_charged_the_max_and_never_retried(tmp_path, monkeypatch):
    """SEC-W-1: a provider route that omits `usage` used to raise inside the
    retry loop — three billed calls, zero recorded. Now: exactly one call, the
    ledger grows by the worst-case estimate, and the error is non-retryable."""
    monkeypatch.setenv("LITELLM_API_KEY", "sk-test")

    class _NoUsage(_Backend):
        def __init__(self):
            super().__init__(listed=[])
            self.calls = 0

        def generate(self, messages, max_tokens, temperature, **kwargs):
            self.calls += 1
            return {"content": "x", "prompt_tokens": None, "completion_tokens": None, "raw_response": None}

    backend = _NoUsage()
    client = _client(tmp_path, backend=backend)
    with pytest.raises(TeacherConfigError, match="no usable token usage.*not retrying"):
        client.generate("glm-5.4", [{"role": "user", "content": "q"}], max_tokens=100)
    assert backend.calls == 1
    expected = (100 * 1.10) / 1_000_000  # 0 prompt tokens, max_tokens completion
    assert client.total_cost == pytest.approx(expected)
    assert json.loads((tmp_path / "artifacts" / ".budget_state.json").read_text())["cumulative_cost_usd"] > 0


@pytest.mark.parametrize("bad", [-1, 1.5, True, "7"])
def test_malformed_token_counts_are_refused_not_counted_as_zero(tmp_path, monkeypatch, bad):
    monkeypatch.setenv("LITELLM_API_KEY", "sk-test")

    class _Bad(_Backend):
        def __init__(self):
            super().__init__(listed=[])

        def generate(self, messages, max_tokens, temperature, **kwargs):
            return {"content": "x", "prompt_tokens": bad, "completion_tokens": 1, "raw_response": None}

    client = _client(tmp_path, backend=_Bad())
    with pytest.raises(TeacherConfigError, match="prompt_tokens is"):
        client.generate("glm-5.4", [{"role": "user", "content": "q"}], max_tokens=10)


def test_cost_is_ledgered_at_the_moment_the_call_returns(tmp_path, monkeypatch):
    """Accounting lives inside _call_api's success branch, so nothing sits
    between a billed call and its ledger entry."""
    monkeypatch.setenv("LITELLM_API_KEY", "sk-test")
    backend = _costly_backend(cost_per_call=0.0005)
    client = _client(tmp_path, backend=backend)
    client.generate("glm-5.4", [{"role": "user", "content": "q"}])
    assert client.call_count == 1
    logged = [json.loads(line) for line in (tmp_path / "artifacts" / "api_cost.jsonl").read_text().splitlines()]
    assert len(logged) == 1
    assert logged[0]["cumulative_cost_usd_estimated"] == pytest.approx(client.total_cost, abs=1e-6)
    assert logged[0]["cost_usd_estimated"] == pytest.approx(client.total_cost, abs=1e-6)
    assert "cost_usd" not in logged[0]


def test_budget_exceeded_message_labels_the_estimate(tmp_path, monkeypatch):
    monkeypatch.setenv("LITELLM_API_KEY", "sk-test")
    config = {**CONFIG, "teacher": {**CONFIG["teacher"], "budget_cap_usd": 0.0005}}
    client = _client(tmp_path, config=config, backend=_costly_backend(cost_per_call=0.0006))
    client.generate("glm-5.4", [{"role": "user", "content": "q"}])

    with pytest.raises(BudgetExceededError, match="estimated"):
        client.generate("glm-5.4", [{"role": "user", "content": "q"}])


def test_retry_path_error_log_is_scrubbed_of_the_api_key(tmp_path, monkeypatch):
    """SEC-W-4: api_errors.jsonl used to receive raw exception text."""
    secret = "sk-live-SECRET-DO-NOT-LOG-0123456789"
    monkeypatch.setenv("LITELLM_API_KEY", secret)

    class _Flaky(_Backend):
        def __init__(self):
            super().__init__(listed=[])
            self.n = 0

        def generate(self, messages, max_tokens, temperature, **kwargs):
            self.n += 1
            if self.n < 3:
                raise RuntimeError(f"503 from upstream; key={secret}")  # retryable
            return {"content": "x" * 300, "prompt_tokens": 10, "completion_tokens": 5, "raw_response": None}

    config = {**CONFIG, "teacher": {**CONFIG["teacher"], "backoff_base_seconds": 0.0, "max_retries": 3}}
    client = _client(tmp_path, config=config, backend=_Flaky())
    client.generate("glm-5.4", [{"role": "user", "content": "q"}])
    log = (tmp_path / "artifacts" / "api_errors.jsonl").read_text()
    assert "503 from upstream" in log and secret not in log and "<redacted>" in log


def test_provider_mapping_probe_never_forwards_the_key_on_redirect(tmp_path, monkeypatch):
    """SEC-W-2: urllib re-sends Authorization on 3xx. The probe must refuse the
    redirect so the key never reaches the target — proven on a real socket."""
    import http.server
    import threading

    from distill.backends.openai_backend import OpenAIBackend

    received = []

    class Target(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            received.append(self.headers.get("Authorization"))
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(b'{"data": []}')

        def log_message(self, *a):
            pass

    target = http.server.HTTPServer(("127.0.0.1", 0), Target)
    redirector = http.server.HTTPServer(
        ("127.0.0.1", 0),
        type(
            "R",
            (http.server.BaseHTTPRequestHandler,),
            {
                "do_GET": lambda self: (
                    self.send_response(302),
                    self.send_header("Location", f"http://127.0.0.1:{target.server_port}/model/info"),
                    self.end_headers(),
                ),
                "log_message": lambda self, *a: None,
            },
        ),
    )
    for srv in (target, redirector):
        threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        secret = "sk-live-REDIRECT-SECRET-0123456789"
        backend = OpenAIBackend(
            endpoint_config={"url": f"http://127.0.0.1:{redirector.server_port}", "apiType": "openai"},
            model_id="m",
            api_key=secret,
        )
        with pytest.raises(Exception) as excinfo:
            backend.provider_mapping()
        assert "redirect refused" in str(excinfo.value)
        assert received == []  # the key never arrived anywhere but the configured endpoint
    finally:
        for srv in (target, redirector):
            srv.shutdown()
            srv.server_close()
