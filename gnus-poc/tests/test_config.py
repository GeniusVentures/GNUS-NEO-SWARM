"""Tests for TrainingConfig dataclass."""

import yaml

from training.config import TrainingConfig


class TestTrainingConfig:
    def test_defaults(self):
        cfg = TrainingConfig()
        assert cfg.batch_size == 4
        assert cfg.iters == 1000
        assert cfg.lora_rank == 16
        assert cfg.use_qlora is True

    def test_to_lora_params(self):
        cfg = TrainingConfig(lora_rank=8, lora_dropout=0.1, lora_scale=10.0)
        params = cfg.to_lora_params()
        assert params == {"rank": 8, "dropout": 0.1, "scale": 10.0}

    def test_to_args_dict(self):
        cfg = TrainingConfig()
        args = cfg.to_args_dict()
        assert args["batch_size"] == 4
        assert args["iters"] == 1000
        assert args["lora_parameters"]["rank"] == 16

    def test_from_effective_maps_pipeline_iterations_to_iters(self):
        cfg = TrainingConfig.from_effective(
            {
                "training": {
                    "batch_size": 2,
                    "iterations": 500,
                    "lora_rank": 8,
                    "use_qlora": False,
                }
            }
        )
        assert cfg.batch_size == 2
        assert cfg.iters == 500
        assert cfg.lora_rank == 8
        assert cfg.use_qlora is False

    def test_from_effective_reads_the_already_layered_config(self, tmp_path):
        """The loader owns specialist + run-profile layering; the producer only maps keys."""
        from config.loader import ConfigLoader

        (tmp_path / "config").mkdir()
        (tmp_path / "config" / "pipeline.yaml").write_text(
            yaml.dump(
                {
                    "endpoints": {"e": {"url": "http://127.0.0.1:4000", "apiType": "openai"}},
                    "models": {"m": {"endpoint": "e"}},
                    "teacher": {"level1": "m"},
                    "teacher_benchmark": {},
                    "pipeline": {"specialists": ["code"]},
                    "training": {"batch_size": 4, "lora_rank": 16},
                }
            )
        )
        (tmp_path / "config" / "specialists").mkdir()
        (tmp_path / "config" / "specialists" / "code.yaml").write_text(
            yaml.dump(
                {
                    "specialist": {"name": "code", "training": {"lora_rank": 32}},
                }
            )
        )
        profile = tmp_path / "p.yaml"
        profile.write_text(yaml.dump({"training": {"iterations": 2000}}))
        effective = ConfigLoader(tmp_path, run_profile=profile).get_effective_config("code")
        cfg = TrainingConfig.from_effective(effective)
        assert cfg.batch_size == 4
        assert cfg.lora_rank == 32  # specialist layer
        assert cfg.iters == 2000  # run-profile layer, via the `iterations` key

    def test_from_effective_defaults_when_training_block_absent(self):
        assert TrainingConfig.from_effective({}) == TrainingConfig()
