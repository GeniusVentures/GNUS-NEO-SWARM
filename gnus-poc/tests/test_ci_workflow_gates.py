"""CI guards for gated GNUS-POC integration tests."""

from pathlib import Path

import pytest
import yaml


def _workflow():
    path = Path(__file__).resolve().parents[2] / ".github" / "workflows" / "python-tests.yml"
    if not path.exists():
        pytest.fail(f"workflow not found at {path}")
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def test_default_pytest_command_never_selects_integration_tests():
    workflow = _workflow()
    default_step = next(step for step in workflow["jobs"]["pytest"]["steps"] if step.get("name") == "Run Python tests")

    assert "not integration" in default_step["run"]
    assert "GNUS_POC_MLX_INTEGRATION" not in default_step["run"]
    assert "GNUS_POC_MLX_INTEGRATION" not in (default_step.get("env") or {})


def test_mlx_integration_step_runs_only_on_an_explicit_manual_dispatch():
    workflow = _workflow()
    steps = workflow["jobs"]["pytest"]["steps"]
    default_step = next(step for step in steps if step.get("name") == "Run Python tests")
    integration_steps = [step for step in steps if "GNUS_POC_MLX_INTEGRATION" in (step.get("env") or {})]

    assert len(integration_steps) == 1
    integration_step = integration_steps[0]
    assert integration_step is not default_step
    assert "github.event_name == 'workflow_dispatch'" in integration_step["if"]
    assert "inputs.mlx_integration" in integration_step["if"]
    assert integration_step["env"]["GNUS_POC_MLX_INTEGRATION"] == "1"

    triggers = workflow.get("on", workflow.get(True, {}))
    inputs = triggers["workflow_dispatch"]["inputs"]
    assert inputs["mlx_integration"]["type"] == "boolean"
    assert inputs["mlx_integration"]["default"] is False
