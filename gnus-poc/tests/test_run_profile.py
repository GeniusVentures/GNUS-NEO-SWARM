"""Run profiles: pipeline defaults -> specialist -> run overrides (POC-D1, #116)."""

import json
from pathlib import Path

import pytest
import yaml

from config.loader import ConfigLoader, ConfigValidationError, is_loopback_host
from training.backends import (
    TrainingBackend,
    register_training_backend,
    unregister_training_backend,
)
from training.preflight import run_preflight
from training.student_profile import StudentProfile, estimate_package_mb, fetch_student_profile

PROJECT_ROOT = Path(__file__).resolve().parent.parent
D1_PROFILE = PROJECT_ROOT / "config" / "runs" / "poc_d1.yaml"


def _write(path: Path, data: dict) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(data))
    return path


@pytest.fixture
def root(tmp_path):
    """Minimal valid defaults with one specialist; nothing else is needed."""
    _write(
        tmp_path / "config" / "pipeline.yaml",
        {
            "endpoints": {"litellm": {"url": "http://127.0.0.1:4000", "apiType": "openai"}},
            "models": {
                "fast": {"endpoint": "litellm", "model_id": "fast"},
                "old-pro": {"endpoint": "litellm", "model_id": "old-pro"},
            },
            "teacher": {"level1": "fast", "budget_cap_usd": 5.0},
            "teacher_benchmark": {"qa_technical": {"old-pro": 0.8}},
            "pipeline": {"specialists": ["qa_technical", "medical"]},
            "training": {"base_model": "org/30b", "iterations": 1000},
        },
    )
    _write(
        tmp_path / "config" / "specialists" / "qa_technical.yaml",
        {
            "specialist": {"name": "qa_technical", "base_model": "org/coder-30b", "training": {"lora_rank": 32}},
        },
    )
    return tmp_path


# -- layering -------------------------------------------------------------------


def test_without_a_profile_behaviour_is_unchanged(root):
    cfg = ConfigLoader(root).get_effective_config("qa_technical")
    assert set(cfg["models"]) == {"fast", "old-pro"}
    assert cfg["teacher"]["level1"] == "fast"
    assert cfg["training"]["base_model"] == "org/coder-30b"  # specialist override wins
    assert cfg["training"]["lora_rank"] == 32


def test_profile_merges_dicts_and_replaces_lists(root, tmp_path):
    profile = _write(
        tmp_path / "p.yaml",
        {
            "teacher": {"cascade": False},
            "training": {"base_model": "org/small", "backend": "mlx"},
            "pipeline": {"specialists": ["qa_technical"]},
        },
    )
    cfg = ConfigLoader(root, run_profile=profile).get_effective_config("qa_technical")
    assert cfg["teacher"] == {"level1": "fast", "budget_cap_usd": 5.0, "cascade": False}
    assert cfg["training"]["base_model"] == "org/small"  # run overrides beat specialist
    assert cfg["training"]["lora_rank"] == 32  # specialist hyperparameters survive
    assert cfg["training"]["backend"] == "mlx"
    assert cfg["pipeline"]["specialists"] == ["qa_technical"]
    with pytest.raises(ConfigValidationError, match="unknown niche 'medical'"):
        ConfigLoader(root, run_profile=profile).get_effective_config("medical")


def test_profile_replaces_the_teacher_roster_as_a_whole(root, tmp_path):
    profile = _write(
        tmp_path / "p.yaml",
        {
            "models": {"glm-5.4": {"endpoint": "litellm", "model_id": "glm-5.4"}},
            "teacher_benchmark": {},
            "teacher": {"level1": "glm-5.4", "cascade": False},
        },
    )
    cfg = ConfigLoader(root, run_profile=profile).get_effective_config("qa_technical")
    assert set(cfg["models"]) == {"glm-5.4"}  # old-pro and fast are gone, not merged in
    assert cfg["teacher_benchmark"] == {}
    assert cfg["teacher"]["level1"] == "glm-5.4"
    # the shared defaults on disk were not touched
    assert set(yaml.safe_load((root / "config" / "pipeline.yaml").read_text())["models"]) == {"fast", "old-pro"}


def test_effective_settings_are_validated(root, tmp_path):
    profile = _write(
        tmp_path / "p.yaml",
        {
            "models": {"glm-5.4": {"endpoint": "litellm", "model_id": "glm-5.4"}},
            "teacher_benchmark": {},
            "teacher": {"level1": "fast"},  # fast is no longer in the roster
        },
    )
    with pytest.raises(ConfigValidationError, match="teacher.level1.*unknown model 'fast'"):
        ConfigLoader(root, run_profile=profile).get_effective_config("qa_technical")


def test_missing_profile_is_a_config_error(root, tmp_path):
    with pytest.raises(ConfigValidationError, match="run profile not found"):
        ConfigLoader(root, run_profile=tmp_path / "nope.yaml")


@pytest.mark.parametrize(
    "training,message",
    [
        ({"backend": ""}, "training.backend: must be a non-empty string"),
        ({"backend": 3}, "training.backend: must be a non-empty string, got 3"),
        ({"base_model": " "}, "training.base_model: must be a non-empty string"),
        ({"base_revision": ""}, "training.base_revision: must be a non-empty string"),
        ({"objective": "logit_kd"}, "training.objective: must be one of \\['response_distillation'\\]"),
        ({"max_package_mb": 0}, "training.max_package_mb: must be a number > 0"),
    ],
)
def test_training_contract_fields_are_validated(root, training, message):
    ConfigLoader(root)  # defaults stay valid without them
    cfg = ConfigLoader(root).get_effective_config("qa_technical")
    cfg["training"].update(training)
    with pytest.raises(ConfigValidationError, match=message):
        ConfigLoader._validate(ConfigLoader(root), cfg)


@pytest.mark.parametrize("teacher", [{"cascade": "no"}, {"cache_only": 1}])
def test_teacher_run_switches_must_be_booleans(root, teacher):
    loader = ConfigLoader(root)
    cfg = loader.get_effective_config("qa_technical")
    cfg["teacher"].update(teacher)
    with pytest.raises(ConfigValidationError, match=f"teacher.{next(iter(teacher))}: must be a boolean"):
        loader._validate(cfg)


@pytest.mark.parametrize(
    "host,expected",
    [
        ("127.0.0.1", True),
        ("127.5.4.3", True),
        ("::1", True),
        ("localhost", True),
        ("192.168.1.10", False),
        ("example.com", False),
        ("localhost.example.com", False),
        ("", False),
    ],
)
def test_is_loopback_host_classifies_addresses_and_localhost(host, expected):
    assert is_loopback_host(host) is expected


@pytest.mark.parametrize(
    ("url", "accepted"),
    [
        ("http://127.0.0.1:4000", True),
        ("http://localhost:4000", True),
        ("http://[::1]:4000", True),
        ("https://api.example.com/v1", True),
        ("http://teach.example.com/v1", False),
        ("http://192.168.1.10:4000", False),
        ("ftp://127.0.0.1/x", False),
        ("https://", False),
        ("teach.example.com", False),
        ("http://[::1", False),
    ],
)
def test_endpoint_url_must_be_https_or_loopback_http(root, url, accepted):
    loader = ConfigLoader(root)
    cfg = loader.get_effective_config("qa_technical")
    cfg["endpoints"]["litellm"]["url"] = url
    if accepted:
        loader._validate(cfg)
        return
    with pytest.raises(ConfigValidationError, match=r"endpoints\.litellm\.url:"):
        loader._validate(cfg)


def test_config_loader_rejects_remote_http_in_default_endpoints(root):
    path = root / "config" / "pipeline.yaml"
    config = yaml.safe_load(path.read_text())
    config["endpoints"]["litellm"]["url"] = "http://teach.example.com/v1"
    _write(path, config)

    with pytest.raises(ConfigValidationError, match=r"endpoints\.litellm\.url:"):
        ConfigLoader(root)


@pytest.mark.parametrize(
    "value",
    [float("inf"), float("-inf"), float("nan"), 0, -1, 10.01, "5", True, None],
)
def test_budget_cap_must_be_a_finite_number_above_zero_and_at_most_ten(root, value):
    loader = ConfigLoader(root)
    cfg = loader.get_effective_config("qa_technical")
    cfg["teacher"]["budget_cap_usd"] = value

    with pytest.raises(ConfigValidationError) as exc_info:
        loader._validate(cfg)
    assert "teacher.budget_cap_usd: must be a finite number in (0, 10]" in str(exc_info.value)


@pytest.mark.parametrize("value", [0.001, 5, 10])
def test_budget_cap_accepts_finite_values_in_range(root, value):
    loader = ConfigLoader(root)
    cfg = loader.get_effective_config("qa_technical")
    cfg["teacher"]["budget_cap_usd"] = value
    loader._validate(cfg)


# -- the committed D1 profile ---------------------------------------------------


@pytest.mark.parametrize("niche", ["qa_technical", "code", "encyclopedic", "patents"])
def test_poc_d1_profile_resolves_for_all_four_specialists(niche):
    cfg = ConfigLoader(PROJECT_ROOT, run_profile=D1_PROFILE).get_effective_config(niche)
    assert set(cfg["models"]) == {"glm-5.4", "deepseek-v4-pro"}
    assert cfg["models"]["glm-5.4"]["model_id"] == "glm-5.4"
    assert cfg["models"]["deepseek-v4-pro"]["model_id"] == "deepseek-v4-pro"
    assert cfg["teacher"]["level1"] == "glm-5.4"
    assert cfg["teacher"]["cascade"] is False
    assert cfg["teacher"]["cache_only"] is False
    assert cfg["teacher"]["budget_cap_usd"] == 5.0
    assert cfg["training"]["backend"] == "mlx"
    assert cfg["training"]["base_model"] == "mlx-community/Qwen3-0.6B-bf16"
    assert len(cfg["training"]["base_revision"]) == 40
    assert cfg["training"]["objective"] == "response_distillation"
    assert cfg["router"]["default_specialist"] == "encyclopedic"  # untouched default still valid
    assert cfg["fp4_export"]["min_block_size"] == 4  # untouched default still present


def test_poc_d1_profile_leaves_the_defaults_alone():
    cfg = ConfigLoader(PROJECT_ROOT).get_effective_config("qa_technical")
    assert "glm-5.4" not in cfg["models"] and cfg["teacher"].get("cascade", True) is True
    assert "backend" not in cfg["training"]


# -- student size estimate ------------------------------------------------------

PROFILE = StudentProfile(
    "org/s",
    "0" * 40,
    parameters=1_000_000_000,
    embedding_parameters=260_000_000,
    bf16_bytes=2_000_000_000,
    tie_word_embeddings=True,
    model_type="qwen3",
)


def test_package_estimate_covers_both_encoding_scenarios():
    est = estimate_package_mb(PROFILE)
    assert est["all_matrices_quantized"]["typical_min_mb"] == 337.5  # 1e9 * 2.7 / 8 / 1e6
    assert est["all_matrices_quantized"]["ceiling_mb"] == 500.0
    # embeddings (260 params) stay bf16: 520 MB, plus 740 params quantized
    assert est["embeddings_unquantized"]["ceiling_mb"] == 890.0
    assert est["embeddings_unquantized"]["typical_min_mb"] == 769.8


def test_fetch_student_profile_uses_the_pinned_revision_and_refuses_branch_names():
    calls = []

    def get_json(url):
        calls.append(url)
        if "/api/models/" in url:
            return {"safetensors": {"total": 1000, "totalFileSize": 2000}}
        return {"hidden_size": 10, "vocab_size": 26, "tie_word_embeddings": True, "model_type": "qwen3"}

    profile = fetch_student_profile("org/s", "0" * 40, get_json=get_json)
    assert profile.parameters == 1000 and profile.embedding_parameters == 260
    assert calls[0].endswith("/api/models/org/s/revision/" + "0" * 40)
    assert calls[1].endswith("/org/s/raw/" + "0" * 40 + "/config.json")
    with pytest.raises(ValueError, match="not a commit hash"):
        fetch_student_profile("org/s", "main", get_json=get_json)


# -- preflight ------------------------------------------------------------------


class _Ready(TrainingBackend):
    @property
    def name(self):
        return "ready"

    def check_available(self):
        pass

    def train(self, spec):
        raise AssertionError("preflight must not train")

    def resume(self, spec):
        raise AssertionError("preflight must not train")

    def merge(self, spec, merged_dir):
        raise AssertionError("preflight must not merge")


@pytest.fixture
def ready_backend():
    register_training_backend("ready", _Ready)
    yield
    unregister_training_backend("ready")


def _d1_like(root, tmp_path, **training):
    return _write(
        tmp_path / "d1.yaml",
        {
            "models": {"glm-5.4": {"endpoint": "litellm", "model_id": "glm-5.4"}},
            "teacher_benchmark": {},
            "teacher": {"level1": "glm-5.4", "cascade": False},
            "training": {
                "backend": "ready",
                "base_model": "org/small",
                "base_revision": "0" * 40,
                "max_package_mb": 300,
                **training,
            },
        },
    )


def _small_student(repo, revision):
    return StudentProfile(repo, revision, 596_049_920, 155_582_464, 1_192_134_983, True, "qwen3")


def test_preflight_offline_reports_everything_but_is_not_ready(root, tmp_path, ready_backend):
    record = run_preflight(
        root, "qa_technical", _d1_like(root, tmp_path), verify_endpoint=False, fetch_profile=_small_student
    )
    assert record["backend"]["available"] is True
    assert record["teachers"]["endpoint_check"] == "skipped (--offline)"
    assert record["teachers"]["models"]["glm-5.4"]["listed"] is None
    est = record["student"]["estimate_mb"]["all_matrices_quantized"]
    assert est == {"typical_min_mb": 201.2, "typical_max_mb": 245.9, "ceiling_mb": 298.0}
    assert record["student"]["size_ok"] is True
    assert record["student"]["requires_quantized_embeddings"] is True
    assert record["errors"] == ["teachers: unverified (--offline); run again with the endpoint reachable"]
    assert record["ready"] is False
    assert "api_key" not in json.dumps(record)


def test_preflight_fails_when_the_unavailable_backend_is_selected(root, tmp_path, monkeypatch):
    """Platform-independent: force the real ``mlx`` backend to report itself
    unavailable, so the test means the same thing on WSL and on Apple Silicon."""
    from training.backends.mlx import MlxTrainingBackend, TrainingBackendUnavailableError

    def refuse(self):
        raise TrainingBackendUnavailableError("training backend 'mlx' forced unavailable for test")

    monkeypatch.setattr(MlxTrainingBackend, "check_available", refuse)
    record = run_preflight(
        root,
        "qa_technical",
        _d1_like(root, tmp_path, backend="mlx"),
        verify_endpoint=False,
        fetch_profile=_small_student,
    )
    assert record["backend"]["available"] is False
    assert record["backend"]["detail"] == "training backend 'mlx' forced unavailable for test"
    assert any(e.startswith("backend: training backend 'mlx'") for e in record["errors"])


def test_preflight_fails_when_the_student_cannot_fit(root, tmp_path, ready_backend):
    record = run_preflight(
        root,
        "qa_technical",
        _d1_like(root, tmp_path, max_package_mb=200),
        verify_endpoint=False,
        fetch_profile=_small_student,
    )
    assert record["student"]["size_ok"] is False
    assert any("even fully quantized" in e for e in record["errors"])


def test_preflight_fails_when_student_is_not_pinned(root, tmp_path, ready_backend):
    profile = _d1_like(root, tmp_path)
    data = yaml.safe_load(profile.read_text())
    del data["training"]["base_revision"]
    profile.write_text(yaml.safe_dump(data))
    record = run_preflight(root, "qa_technical", profile, verify_endpoint=False, fetch_profile=_small_student)
    assert any("not pinned" in e for e in record["errors"])


def test_preflight_rejects_teachers_the_endpoint_does_not_list(root, tmp_path, ready_backend, monkeypatch):
    from distill import teacher as teacher_module

    seen = []

    def describe_models(self, names):
        seen.append(names)
        return {
            "glm-5.4": {
                "model_id": "glm-5.4",
                "endpoint": "litellm",
                "listed": False,
                "provider_model": None,
                "detail": None,
            }
        }

    monkeypatch.setattr(teacher_module.TeacherClient, "describe_models", describe_models)
    monkeypatch.setattr(teacher_module.TeacherClient, "__init__", lambda self, *a, **k: None)
    monkeypatch.setattr(teacher_module.TeacherClient, "cascade_enabled", property(lambda self: False), raising=False)
    monkeypatch.setattr(teacher_module.TeacherClient, "cache_only", property(lambda self: False), raising=False)
    monkeypatch.setattr(teacher_module.TeacherClient, "budget_cap", property(lambda self: 5.0), raising=False)
    monkeypatch.setattr(teacher_module.TeacherClient, "total_cost", property(lambda self: 0.0), raising=False)
    monkeypatch.setattr(teacher_module.TeacherClient, "budget_exhausted", lambda self: False, raising=False)
    record = run_preflight(root, "qa_technical", _d1_like(root, tmp_path), fetch_profile=_small_student)
    assert seen == [["glm-5.4"]]
    assert record["teachers"]["endpoint_check"] == "done"
    assert any("does not list model 'glm-5.4'" in e for e in record["errors"])


def test_preflight_is_ready_when_every_check_passes(root, tmp_path, ready_backend, monkeypatch):
    from distill import teacher as teacher_module

    monkeypatch.setattr(teacher_module.TeacherClient, "__init__", lambda self, *a, **k: None)
    monkeypatch.setattr(teacher_module.TeacherClient, "cascade_enabled", property(lambda self: False), raising=False)
    monkeypatch.setattr(teacher_module.TeacherClient, "cache_only", property(lambda self: False), raising=False)
    monkeypatch.setattr(teacher_module.TeacherClient, "budget_cap", property(lambda self: 5.0), raising=False)
    monkeypatch.setattr(teacher_module.TeacherClient, "total_cost", property(lambda self: 0.0), raising=False)
    monkeypatch.setattr(teacher_module.TeacherClient, "budget_exhausted", lambda self: False, raising=False)
    monkeypatch.setattr(
        teacher_module.TeacherClient,
        "describe_models",
        lambda self, names: {
            "glm-5.4": {
                "model_id": "glm-5.4",
                "endpoint": "litellm",
                "listed": True,
                "provider_model": "zai/glm-5.4",
                "detail": None,
            }
        },
    )
    record = run_preflight(root, "qa_technical", _d1_like(root, tmp_path), fetch_profile=_small_student)
    assert record["teachers"]["models"]["glm-5.4"]["provider_model"] == "zai/glm-5.4"
    assert record["teachers"]["spent_usd_estimated"] == 0.0
    assert record["teachers"]["cascade"] is False and record["teachers"]["budget_exhausted"] is False
    assert record["errors"] == [] and record["ready"] is True


def test_preflight_fails_when_the_shared_budget_is_already_spent(root, tmp_path, ready_backend):
    (root / "artifacts").mkdir()
    (root / "artifacts" / ".budget_state.json").write_text(json.dumps({"cumulative_cost_usd": 5.0}))
    record = run_preflight(
        root, "qa_technical", _d1_like(root, tmp_path), verify_endpoint=False, fetch_profile=_small_student
    )
    assert record["teachers"]["spent_usd_estimated"] == 5.0
    assert record["teachers"]["budget_exhausted"] is True
    assert any("already spent" in e and "estimated" in e for e in record["errors"])


def test_preflight_fails_closed_on_a_corrupt_ledger(root, tmp_path, ready_backend):
    """A corrupt ledger must never read as zero spend (that would re-open the cap)."""
    (root / "artifacts").mkdir()
    (root / "artifacts" / ".budget_state.json").write_text("{not json")
    record = run_preflight(
        root, "qa_technical", _d1_like(root, tmp_path), verify_endpoint=False, fetch_profile=_small_student
    )
    assert record["teachers"]["spent_usd_estimated"] is None
    assert any("ledger" in e and "unreadable" in e for e in record["errors"])
    assert record["ready"] is False


def test_preflight_offline_does_not_need_an_api_key(root, tmp_path, ready_backend, monkeypatch):
    monkeypatch.delenv("LITELLM_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    record = run_preflight(
        root, "qa_technical", _d1_like(root, tmp_path), verify_endpoint=False, fetch_profile=_small_student
    )
    assert record["teachers"]["spent_usd_estimated"] == 0.0
    assert record["errors"] == ["teachers: unverified (--offline); run again with the endpoint reachable"]


def test_preflight_turns_an_endpoint_outage_into_a_record_not_a_traceback(root, tmp_path, ready_backend, monkeypatch):
    """LiteLLM down / key refused is the common failure; it must come back as
    ready=false with the reason, not an exception."""
    from distill import teacher as teacher_module

    def describe_models(self, names):
        return {
            "glm-5.4": {
                "model_id": "glm-5.4",
                "endpoint": "litellm",
                "listed": None,
                "provider_model": None,
                "detail": "APIConnectionError: Connection error.",
            }
        }

    monkeypatch.setattr(teacher_module.TeacherClient, "__init__", lambda self, *a, **k: None)
    for name, value in (("cascade_enabled", False), ("cache_only", False), ("budget_cap", 5.0), ("total_cost", 0.0)):
        monkeypatch.setattr(teacher_module.TeacherClient, name, property(lambda self, v=value: v), raising=False)
    monkeypatch.setattr(teacher_module.TeacherClient, "budget_exhausted", lambda self: False, raising=False)
    monkeypatch.setattr(teacher_module.TeacherClient, "describe_models", describe_models)
    record = run_preflight(root, "qa_technical", _d1_like(root, tmp_path), fetch_profile=_small_student)
    assert record["ready"] is False
    assert record["teachers"]["models"]["glm-5.4"]["listed"] is None
    assert any("could not be verified" in e and "APIConnectionError" in e for e in record["errors"])


def test_preflight_record_never_contains_the_key_value(root, tmp_path, ready_backend, monkeypatch):
    """Real TeacherClient + a backend whose SDK error echoes the Authorization
    header: the record must carry the reason but never the secret."""
    from distill import teacher as teacher_module

    secret = "sk-live-SECRET-DO-NOT-LOG-0123456789"
    monkeypatch.setenv("LITELLM_API_KEY", secret)

    class _EchoingBackend:
        backend_type = "openai"

        def list_models(self):
            raise ConnectionRefusedError(f"refused; Authorization: Bearer {secret}")

    real_init = teacher_module.TeacherClient.__init__

    def init_with_fake_backend(self, *a, **k):
        real_init(self, *a, **k)
        self._backends["litellm"] = _EchoingBackend()

    monkeypatch.setattr(teacher_module.TeacherClient, "__init__", init_with_fake_backend)
    record = run_preflight(root, "qa_technical", _d1_like(root, tmp_path), fetch_profile=_small_student)
    assert record["ready"] is False
    assert secret not in json.dumps(record)
    detail = record["teachers"]["models"]["glm-5.4"]["detail"]
    assert "ConnectionRefusedError" in detail and "<redacted>" in detail


def test_unknown_backend_is_reported_as_unknown_not_unavailable(root, tmp_path):
    record = run_preflight(
        root,
        "qa_technical",
        _d1_like(root, tmp_path, backend="nope"),
        verify_endpoint=False,
        fetch_profile=_small_student,
    )
    assert "Unknown training backend 'nope'" in record["backend"]["detail"]
    assert record["backend"]["available"] is False
    assert record["ready"] is False
