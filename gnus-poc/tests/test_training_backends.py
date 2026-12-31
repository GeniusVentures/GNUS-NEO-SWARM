"""TrainingBackend contract and dispatch (POC-D1, GNUS-NEO-SWARM#116)."""

import json
import subprocess
import sys
import types
from pathlib import Path

import pytest

from training.backends import (
    TrainingBackend,
    TrainingBackendError,
    TrainingBackendUnavailableError,
    TrainingOutcome,
    TrainingSpec,
    UnknownTrainingBackendError,
    known_backend_names,
    prepare_backend,
    register_training_backend,
    resolve_training_backend,
    run_training,
    unregister_training_backend,
)
from training.backends.mlx import METADATA_FILE, MlxTrainingBackend, _LossRecorder
from training.config import TrainingConfig

PROJECT_ROOT = Path(__file__).resolve().parent.parent


class _RecordingBackend(TrainingBackend):
    """Throw-away adapter that proves dispatch and failure handling."""

    def __init__(self, available: bool = True, fail_validate: bool = False):
        self.available = available
        self.fail_validate = fail_validate
        self.calls = []

    @property
    def name(self) -> str:
        return "recording"

    @property
    def version(self) -> str:
        return "0.test"

    def check_available(self) -> None:
        self.calls.append("check_available")
        if not self.available:
            raise TrainingBackendUnavailableError("recording backend switched off")

    def _write(self, spec: TrainingSpec) -> TrainingOutcome:
        spec.adapter_dir.mkdir(parents=True, exist_ok=True)
        (spec.adapter_dir / "adapters.safetensors").write_bytes(b"adapter")
        points = [] if self.fail_validate else [{"iteration": 1, "train_loss": 2.0, "val_loss": 2.5}]
        return TrainingOutcome(
            niche=spec.niche,
            backend=self.name,
            adapter_path=spec.adapter_dir / "adapters.safetensors",
            checkpoint_path=spec.adapter_dir / "adapters.safetensors",
            loss_history=points,
            final_val_loss=2.5,
            iterations_completed=1,
        )

    def train(self, spec: TrainingSpec) -> TrainingOutcome:
        self.calls.append("train")
        return self._write(spec)

    def resume(self, spec: TrainingSpec) -> TrainingOutcome:
        self.calls.append("resume")
        return self._write(spec)

    def merge(self, spec: TrainingSpec, merged_dir: Path) -> Path:
        self.calls.append("merge")
        merged_dir.mkdir(parents=True, exist_ok=True)
        return merged_dir


@pytest.fixture
def recording():
    register_training_backend("recording", _RecordingBackend)
    yield _RecordingBackend
    unregister_training_backend("recording")


def _spec(tmp_path, resume_from=None):
    data = tmp_path / "data"
    data.mkdir(parents=True)
    (data / "train.jsonl").write_text('{"text": "a"}\n')
    (data / "valid.jsonl").write_text('{"text": "b"}\n')
    return TrainingSpec(
        niche="qa_technical",
        base_model="org/student",
        base_revision="0" * 40,
        data_dir=data,
        adapter_dir=tmp_path / "adapters",
        hyperparameters=TrainingConfig(iters=7, lora_rank=4),
        resume_from=resume_from,
    )


# -- registry -------------------------------------------------------------------


def test_mlx_is_the_only_production_backend():
    assert known_backend_names() == ("mlx",)


def test_unknown_backend_is_rejected_with_the_known_names():
    with pytest.raises(UnknownTrainingBackendError, match="Unknown training backend 'mlx-lm'.*mlx"):
        prepare_backend("mlx-lm")


@pytest.mark.parametrize("bad", [None, "", "   ", 3])
def test_blank_backend_name_is_rejected_as_unknown(bad):
    with pytest.raises(UnknownTrainingBackendError, match="non-empty string"):
        resolve_training_backend(bad)


def test_registering_twice_is_refused(recording):
    with pytest.raises(ValueError, match="already registered"):
        register_training_backend("recording", _RecordingBackend)


def test_builtin_backend_cannot_be_unregistered():
    with pytest.raises(ValueError, match="built in"):
        unregister_training_backend("mlx")
    assert "mlx" in known_backend_names()


def test_unavailable_constructor_is_reported_not_raised_raw(recording):
    register_training_backend("broken", "tests.test_training_backends:DoesNotExist")
    try:
        with pytest.raises(TrainingBackendUnavailableError, match="broken"):
            resolve_training_backend("broken")
    finally:
        unregister_training_backend("broken")


# -- dispatch -------------------------------------------------------------------


def test_dispatch_loads_only_the_selected_backend(recording, tmp_path):
    outcome = run_training(_spec(tmp_path), "recording")
    assert outcome.backend == "recording"
    assert outcome.final_val_loss == 2.5


def test_mlx_module_is_not_imported_until_mlx_is_selected(tmp_path):
    """Run in a clean interpreter: this file itself imports the mlx module."""
    script = (
        "import sys\n"
        "from training.backends import resolve_training_backend, UnknownTrainingBackendError\n"
        "try:\n"
        "    resolve_training_backend('nope')\n"
        "except UnknownTrainingBackendError:\n"
        "    pass\n"
        "assert 'training.backends.mlx' not in sys.modules, 'mlx was imported eagerly'\n"
        "assert 'mlx_lm' not in sys.modules\n"
        "print('lazy-ok')\n"
    )
    result = subprocess.run(
        [sys.executable, "-c", script], cwd=PROJECT_ROOT, capture_output=True, text=True, check=False
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "lazy-ok"


def test_run_training_checks_availability_then_trains(recording, tmp_path):
    outcome = run_training(_spec(tmp_path), "recording")
    assert outcome.loss_history[0]["train_loss"] == 2.0


def test_unavailable_backend_stops_before_training(tmp_path):
    register_training_backend("offline", "tests.test_training_backends:_UnavailableBackend")
    try:
        spec = _spec(tmp_path)
        with pytest.raises(TrainingBackendUnavailableError, match="switched off"):
            run_training(spec, "offline")
        assert not spec.adapter_dir.exists()
    finally:
        unregister_training_backend("offline")


class _UnavailableBackend(_RecordingBackend):
    def __init__(self):
        super().__init__(available=False)

    @property
    def name(self) -> str:
        return "offline"


def test_resume_goes_to_resume_not_train(recording, tmp_path):
    prior = tmp_path / "prior"
    prior.mkdir()
    spec = _spec(tmp_path, resume_from=prior)
    backend = resolve_training_backend("recording")
    outcome = backend.resume(spec)
    assert backend.calls == ["resume"]
    assert outcome.resumed is False  # the contract records what the trainer actually did


# -- outcome validation ---------------------------------------------------------


def test_outcome_without_adapter_file_is_rejected(tmp_path):
    outcome = TrainingOutcome(
        "n", "b", tmp_path / "missing.safetensors", tmp_path / "x", [{"iteration": 1, "train_loss": 1.0}]
    )
    with pytest.raises(TrainingBackendError, match="wrote no adapter"):
        outcome.validate()


def test_outcome_without_losses_is_rejected(tmp_path):
    adapter = tmp_path / "adapters.safetensors"
    adapter.write_bytes(b"x")
    outcome = TrainingOutcome("n", "b", adapter, adapter, [])
    with pytest.raises(TrainingBackendError, match="reported no loss"):
        outcome.validate()


@pytest.mark.parametrize("bad", [float("nan"), float("inf")])
def test_outcome_with_non_finite_loss_is_rejected(tmp_path, bad):
    adapter = tmp_path / "adapters.safetensors"
    adapter.write_bytes(b"x")
    outcome = TrainingOutcome(
        "n", "b", adapter, adapter, [{"iteration": 3, "train_loss": 1.0, "val_loss": bad}], final_val_loss=bad
    )
    # a non-finite val_loss is "no validation loss": rejected before the per-point scan
    with pytest.raises(TrainingBackendError, match="no validation loss"):
        outcome.validate()
    # with a finite final value, the offending point itself is still named
    outcome = TrainingOutcome(
        "n",
        "b",
        adapter,
        adapter,
        [{"iteration": 3, "train_loss": 1.0, "val_loss": bad}, {"iteration": 4, "val_loss": 1.0}],
        final_val_loss=1.0,
    )
    with pytest.raises(TrainingBackendError, match="non-finite val_loss at iteration 3"):
        outcome.validate()


def test_outcome_without_any_validation_loss_is_rejected(tmp_path):
    """mlx-lm silently trains without validation on an empty valid set; that run
    is not evidence (Architecture §5: a missing measurement cannot pass)."""
    adapter = tmp_path / "adapters.safetensors"
    adapter.write_bytes(b"x")
    outcome = TrainingOutcome("n", "b", adapter, adapter, [{"iteration": 3, "train_loss": 1.0}])
    assert outcome.final_val_loss == float("inf")
    with pytest.raises(TrainingBackendError, match="no validation loss"):
        outcome.validate()


class _SilentBackend(_RecordingBackend):
    """Reports success but writes no loss values."""

    def __init__(self):
        super().__init__(fail_validate=True)

    @property
    def name(self) -> str:
        return "silent"


def test_run_training_rejects_backend_that_reports_no_evidence(tmp_path):
    register_training_backend("silent", _SilentBackend)
    try:
        with pytest.raises(TrainingBackendError, match="reported no loss"):
            run_training(_spec(tmp_path), "silent")
    finally:
        unregister_training_backend("silent")


# -- MLX backend (no mlx import on this path) ------------------------------------


@pytest.mark.parametrize("system,machine", [("Linux", "x86_64"), ("Darwin", "x86_64"), ("Windows", "AMD64")])
def test_mlx_refuses_non_apple_silicon(monkeypatch, system, machine):
    monkeypatch.setattr("training.backends.mlx.platform.system", lambda: system)
    monkeypatch.setattr("training.backends.mlx.platform.machine", lambda: machine)
    with pytest.raises(TrainingBackendUnavailableError, match="Apple Silicon"):
        MlxTrainingBackend().check_available()


def test_mlx_refuses_without_metal_device(monkeypatch):
    monkeypatch.setattr("training.backends.mlx.platform.system", lambda: "Darwin")
    monkeypatch.setattr("training.backends.mlx.platform.machine", lambda: "arm64")
    fake_core = types.SimpleNamespace(metal=types.SimpleNamespace(is_available=lambda: False))
    monkeypatch.setattr("training.backends.mlx.importlib.import_module", lambda _n: fake_core)
    with pytest.raises(TrainingBackendUnavailableError, match="no Metal device"):
        MlxTrainingBackend().check_available()


def test_loss_recorder_keeps_train_and_val_points_with_peak_memory():
    recorder = _LossRecorder()
    recorder.on_train_loss_report({"iteration": 50, "train_loss": 1.5, "peak_memory": 0.25})
    recorder.on_val_loss_report({"iteration": 49, "val_loss": 1.7, "val_time": 0.1})
    assert recorder.points == [
        {"iteration": 50, "train_loss": 1.5, "peak_memory_gb": 0.25},
        {"iteration": 49, "val_loss": 1.7},
    ]


def test_resume_without_lineage_record_is_refused(tmp_path):
    spec = _spec(tmp_path, resume_from=tmp_path / "prior")
    spec.resume_from.mkdir()
    (spec.resume_from / "adapters.safetensors").write_bytes(b"a")
    with pytest.raises(TrainingBackendError, match="lineage is unknown"):
        MlxTrainingBackend().resume(spec)


@pytest.mark.parametrize(
    "record,expected",
    [
        ({"backend": "mlx", "base_model": "org/other", "base_revision": "0" * 40}, "base_model"),
        ({"backend": "mlx", "base_model": "org/student", "base_revision": "1" * 40}, "base_revision"),
        ({"backend": "mlx", "base_model": "org/student"}, "base_revision"),  # pre-pinning run
        ({"backend": "other", "base_model": "org/student", "base_revision": "0" * 40}, "backend"),
        ({"backend": "mlx", "base_model": "org/student", "base_revision": "0" * 40}, None),
    ],
)
def test_resume_checks_student_revision_and_backend_lineage(tmp_path, record, expected, monkeypatch):
    spec = _spec(tmp_path, resume_from=tmp_path / "prior")
    spec.resume_from.mkdir()
    (spec.resume_from / "adapters.safetensors").write_bytes(b"a")
    (spec.resume_from / METADATA_FILE).write_text(json.dumps(record))
    backend = MlxTrainingBackend()
    if expected is None:
        # Lineage passes and the run proceeds. Pin the trainer import so this is
        # identical on WSL (mlx-lm absent) and on Apple Silicon (present): the
        # real library must never be loaded, and no Hub request may be made.
        def no_trainer():
            raise TrainingBackendUnavailableError("mlx-lm is not installed (forced for test)")

        monkeypatch.setattr(backend, "_import_trainer", no_trainer)
        with pytest.raises(TrainingBackendUnavailableError, match="mlx-lm is not installed"):
            backend.resume(spec)
    else:
        with pytest.raises(TrainingBackendError, match=expected):
            backend.resume(spec)


@pytest.mark.parametrize("revision", [None, "", "main", "0" * 39, "z" * 40])
def test_training_spec_refuses_an_unpinned_student(tmp_path, revision):
    """The pin rule has one home (``is_commit_hash``) and the spec enforces it."""
    with pytest.raises(TrainingBackendError, match="not a commit hash"):
        TrainingSpec(
            niche="n",
            base_model="org/student",
            base_revision=revision,
            data_dir=tmp_path,
            adapter_dir=tmp_path / "a",
            hyperparameters=TrainingConfig(),
        )


# -- MLX backend against a fake mlx_lm with the 0.32.2 API shape ------------------

_FAKE_CONFIG_DEFAULTS = {
    "model": "x",
    "seed": 0,
    "num_layers": 16,
    "resume_adapter_file": None,
    "lora_parameters": {"rank": 8},
    "adapter_path": "adapters",
}


class _FakeMlxLm:
    """Stands in for ``mlx_lm`` with the signatures the backend was written against."""

    def __init__(self):
        self.loads = []
        self.train_calls = []
        self.saved = []
        self.lora = types.SimpleNamespace(CONFIG_DEFAULTS=_FAKE_CONFIG_DEFAULTS, train_model=self._train)
        self.utils = types.SimpleNamespace(load=self._load, save=self._save)
        self.tuner = types.SimpleNamespace(datasets=types.SimpleNamespace(load_dataset=self._dataset))

    def _load(self, model, adapter_path=None, return_config=False, revision=None):
        self.loads.append((model, adapter_path, revision))
        model_obj = types.SimpleNamespace(
            layers=[object()] * 28,
            named_modules=lambda: [("layers.0.q", types.SimpleNamespace(fuse=lambda: "fused"))],
            update_modules=lambda modules: self.saved.append(("update", modules)),
        )
        if return_config:
            return model_obj, "tokenizer", {"model_type": "qwen3"}
        return model_obj, "tokenizer"

    def _dataset(self, args, tokenizer):
        return ["train"], ["valid"], ["test"]

    def _train(self, args, model, train_set, valid_set, training_callback=None):
        self.train_calls.append(args)
        training_callback.on_val_loss_report({"iteration": 0, "val_loss": 3.0, "val_time": 0.1})
        training_callback.on_train_loss_report({"iteration": args.iters, "train_loss": 1.0, "peak_memory": 0.1})
        adapter_dir = Path(args.adapter_path)
        adapter_dir.mkdir(parents=True, exist_ok=True)  # train_model creates it itself
        (adapter_dir / "0000007_adapters.safetensors").write_bytes(b"ckpt")
        (adapter_dir / "adapters.safetensors").write_bytes(b"adapter")

    def _save(self, dst, src, model, tokenizer, config, donate_model=False):
        self.saved.append(("save", str(src)))
        Path(dst).mkdir(parents=True, exist_ok=True)
        (Path(dst) / "config.json").write_text(json.dumps(config))


@pytest.fixture
def fake_mlx(monkeypatch):
    fake = _FakeMlxLm()
    monkeypatch.setitem(sys.modules, "mlx_lm", fake)
    monkeypatch.setattr("training.backends.mlx.MlxTrainingBackend.check_available", lambda self: None)
    # merge() resolves the pinned snapshot through huggingface_hub; stand it in.
    hub = types.ModuleType("huggingface_hub")
    hub.snapshot_download = lambda repo, revision=None, local_files_only=False: f"/cache/{repo}@{revision}"
    monkeypatch.setitem(sys.modules, "huggingface_hub", hub)
    return fake


def test_mlx_train_records_losses_and_lineage(fake_mlx, tmp_path):
    spec = _spec(tmp_path)
    outcome = MlxTrainingBackend().train(spec)
    args = fake_mlx.train_calls[0]
    assert args.iters == 7 and args.lora_parameters == {"rank": 4, "dropout": 0.05, "scale": 20.0}
    assert args.model == "org/student" and args.resume_adapter_file is None
    assert fake_mlx.loads == [("org/student", None, "0" * 40)]
    assert outcome.checkpoint_path.name == "0000007_adapters.safetensors"
    assert outcome.final_val_loss == 3.0 and outcome.iterations_completed == 7
    assert outcome.resumed is False and outcome.optimizer_state_restored is False
    meta = json.loads((spec.adapter_dir / METADATA_FILE).read_text())
    assert meta["status"] == "complete" and meta["backend"] == "mlx"
    assert meta["base_revision"] == "0" * 40


def test_mlx_resume_reloads_adapter_weights_only(fake_mlx, tmp_path):
    prior = tmp_path / "prior"
    prior.mkdir()
    (prior / "adapters.safetensors").write_bytes(b"a")
    (prior / METADATA_FILE).write_text(
        json.dumps({"backend": "mlx", "base_model": "org/student", "base_revision": "0" * 40})
    )
    spec = _spec(tmp_path / "resumed", resume_from=prior)
    outcome = MlxTrainingBackend().resume(spec)
    assert fake_mlx.train_calls[-1].resume_adapter_file == str(prior / "adapters.safetensors")
    assert outcome.resumed is True and outcome.optimizer_state_restored is False


def test_mlx_merge_fuses_adapter_into_a_copy_from_the_pinned_snapshot(fake_mlx, tmp_path):
    """``utils.save`` would re-resolve the repo to its default branch; the
    backend hands it the pinned snapshot so every package file is one revision."""
    spec = _spec(tmp_path)
    MlxTrainingBackend().train(spec)
    merged = MlxTrainingBackend().merge(spec, tmp_path / "merged")
    assert merged == tmp_path / "merged" and (merged / "config.json").exists()
    assert fake_mlx.loads[-1][1] == str(spec.adapter_dir)
    assert (spec.adapter_dir / "adapters.safetensors").exists()  # source preserved
    assert fake_mlx.saved[-1] == ("save", f"/cache/org/student@{'0' * 40}")
    assert any(kind == "update" for kind, _ in fake_mlx.saved)  # LoRA layers were fused


def test_mlx_train_refuses_missing_frozen_splits(fake_mlx, tmp_path):
    spec = _spec(tmp_path)
    (spec.data_dir / "valid.jsonl").unlink()
    with pytest.raises(TrainingBackendError, match="valid.jsonl"):
        MlxTrainingBackend().train(spec)


def test_mlx_train_refuses_an_empty_validation_split(fake_mlx, tmp_path):
    """mlx-lm trains without validation on an empty valid set; refuse instead of
    producing a run with no validation evidence."""
    spec = _spec(tmp_path)
    (spec.data_dir / "valid.jsonl").write_text("\n")
    with pytest.raises(TrainingBackendError, match="empty; a frozen validation split"):
        MlxTrainingBackend().train(spec)
    assert fake_mlx.train_calls == []


def test_mlx_train_seeds_numpy_like_lora_run(fake_mlx, tmp_path, monkeypatch):
    seeded = []
    real_np = types.SimpleNamespace(random=types.SimpleNamespace(seed=seeded.append))
    monkeypatch.setitem(sys.modules, "numpy", real_np)
    spec = _spec(tmp_path)
    MlxTrainingBackend().train(spec)
    assert seeded == [spec.hyperparameters.seed]


def test_mlx_refuses_mlx_lm_older_than_the_api_it_was_written_against(monkeypatch):
    monkeypatch.setattr("training.backends.mlx.platform.system", lambda: "Darwin")
    monkeypatch.setattr("training.backends.mlx.platform.machine", lambda: "arm64")
    fake_core = types.SimpleNamespace(metal=types.SimpleNamespace(is_available=lambda: True))
    monkeypatch.setattr("training.backends.mlx.importlib.import_module", lambda _n: fake_core)
    backend = MlxTrainingBackend()
    monkeypatch.setattr(MlxTrainingBackend, "version", property(lambda self: "0.31.9"))
    with pytest.raises(TrainingBackendUnavailableError, match="needs mlx-lm >= 0.32.0.*found 0.31.9"):
        backend.check_available()
    monkeypatch.setattr(MlxTrainingBackend, "version", property(lambda self: "0.32.2"))
    backend.check_available()  # passes at the written-against version


@pytest.mark.parametrize(
    "text,expected", [("0.32.2", (0, 32, 2)), ("1.0", (1, 0)), ("0.32.0rc1", (0, 32, 0)), ("x", ())]
)
def test_parse_version(text, expected):
    from training.backends.mlx import _parse_version

    assert _parse_version(text) == expected
