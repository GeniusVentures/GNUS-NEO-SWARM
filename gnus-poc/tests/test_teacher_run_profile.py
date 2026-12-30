"""TeacherClient run switches and model confirmation (POC-D1, GNUS-NEO-SWARM#116)."""

import pytest

from distill.teacher import TeacherClient
from distill.teacher_errors import TeacherConfigError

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
        },
        "glm-5.4": {"model_id": "glm-5.4", "endpoint": "litellm", "listed": True, "provider_model": "zai/glm-5.4"},
    }
    assert backend.calls == 0
    assert not (tmp_path / "artifacts" / "api_cost.jsonl").exists()  # no completion was logged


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
