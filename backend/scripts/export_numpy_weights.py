from __future__ import annotations

import json
from pathlib import Path

import torch


MODEL_DIR = Path(__file__).resolve().parents[1] / "model_artifacts"


def export_state_dict(source: Path, destination: Path) -> None:
    state = torch.load(source, map_location="cpu", weights_only=True)
    weights = {
        name: tensor.detach().cpu().to(torch.float32).tolist()
        for name, tensor in state.items()
        if tensor.is_floating_point()
    }
    destination.write_text(
        json.dumps({"format_version": 1, "state_dict": weights}, separators=(",", ":")),
        encoding="utf-8",
    )


def main() -> None:
    export_state_dict(
        MODEL_DIR / "model2" / "model2_dynamic_risk_nn.pth",
        MODEL_DIR / "model2" / "model2_dynamic_risk_nn_weights.json",
    )
    export_state_dict(
        MODEL_DIR / "fusion" / "fusion_model.pth",
        MODEL_DIR / "fusion" / "fusion_model_weights.json",
    )


if __name__ == "__main__":
    main()
