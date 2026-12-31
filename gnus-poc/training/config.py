"""TrainingConfig — single source of truth for all LoRA hyperparameters."""

from dataclasses import dataclass
from typing import Optional


@dataclass
class TrainingConfig:
    fine_tune_type: str = "lora"
    optimizer: str = "adamw"
    batch_size: int = 4
    iters: int = 1000
    val_batches: int = 25
    learning_rate: float = 1e-5
    steps_per_report: int = 50
    steps_per_eval: int = 200
    save_every: int = 200
    num_layers: int = 16
    grad_checkpoint: bool = True
    grad_accumulation_steps: int = 1
    mask_prompt: bool = False
    report_to: Optional[str] = None
    project_name: Optional[str] = None
    seed: int = 42
    lora_rank: int = 16
    lora_dropout: float = 0.05
    lora_scale: float = 20.0
    use_qlora: bool = True

    def to_lora_params(self) -> dict:
        return {
            "rank": self.lora_rank,
            "dropout": self.lora_dropout,
            "scale": self.lora_scale,
        }

    def to_args_dict(self) -> dict:
        return {
            "fine_tune_type": self.fine_tune_type,
            "optimizer": self.optimizer,
            "batch_size": self.batch_size,
            "iters": self.iters,
            "val_batches": self.val_batches,
            "learning_rate": self.learning_rate,
            "steps_per_report": self.steps_per_report,
            "steps_per_eval": self.steps_per_eval,
            "save_every": self.save_every,
            "num_layers": self.num_layers,
            "grad_checkpoint": self.grad_checkpoint,
            "grad_accumulation_steps": self.grad_accumulation_steps,
            "mask_prompt": self.mask_prompt,
            "report_to": self.report_to,
            "project_name": self.project_name,
            "seed": self.seed,
            "lora_parameters": self.to_lora_params(),
        }

    @classmethod
    def from_effective(cls, effective: dict) -> "TrainingConfig":
        """Build from the ``training`` block of an effective (run-profile
        resolved) config — the one producer of training hyperparameters.

        ``ConfigLoader.get_effective_config`` has already applied the
        specialist and run-profile layers and validated the result, so this
        only maps keys; ``pipeline.yaml`` says ``iterations`` where the
        trainer says ``iters``.
        """
        t = effective.get("training", {})
        return cls(
            batch_size=t.get("batch_size", 4),
            iters=t.get("iterations", t.get("iters", 1000)),
            val_batches=t.get("val_batches", 25),
            learning_rate=t.get("learning_rate", 1e-5),
            steps_per_report=t.get("steps_per_report", 50),
            steps_per_eval=t.get("steps_per_eval", 200),
            save_every=t.get("save_every", 200),
            num_layers=t.get("num_layers", 16),
            grad_checkpoint=t.get("grad_checkpoint", True),
            grad_accumulation_steps=t.get("grad_accumulation_steps", 1),
            mask_prompt=t.get("mask_prompt", False),
            seed=t.get("seed", 42),
            lora_rank=t.get("lora_rank", 16),
            lora_dropout=t.get("lora_dropout", 0.05),
            lora_scale=t.get("lora_scale", 20.0),
            use_qlora=t.get("use_qlora", True),
            fine_tune_type=t.get("fine_tune_type", "lora"),
            optimizer=t.get("optimizer", "adamw"),
        )
