import json
from pathlib import Path

import numpy as np

from app.services import models
from app.services.models import ModelRegistry, _forward_fusion, _forward_model2


MODEL_DIR = Path(__file__).resolve().parents[1] / "model_artifacts"


def _weights(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))["state_dict"]


def test_numpy_model2_matches_exported_torch_reference():
    values = np.linspace(-1, 1, 68, dtype=np.float32).reshape(2, 34)
    actual = _forward_model2(
        values,
        _weights(MODEL_DIR / "model2" / "model2_dynamic_risk_nn_weights.json"),
    ).reshape(-1)

    assert np.allclose(actual, [0.0050282921, 0.1269685179], rtol=1e-5, atol=1e-7)


def test_numpy_fusion_matches_exported_torch_reference():
    values = np.array(
        [[0, 0, 0, 0], [0.25, 0.5, 0.75, 1], [-1, 2, -3, 4]],
        dtype=np.float32,
    )
    actual = _forward_fusion(
        values,
        _weights(MODEL_DIR / "fusion" / "fusion_model_weights.json"),
    ).reshape(-1)

    assert np.allclose(
        actual,
        [0.0000553310, 0.1508266479, 0.4786834717],
        rtol=1e-5,
        atol=1e-7,
    )


def test_registry_runs_optional_models_with_exported_weights(monkeypatch):
    monkeypatch.setattr(models, "ENABLE_RECONSTRUCTED_MODEL2", True)
    monkeypatch.setattr(models, "ENABLE_EXPERIMENTAL_FUSION", True)
    defaults = json.loads((MODEL_DIR / "feature_defaults.json").read_text(encoding="utf-8"))
    registry = ModelRegistry()

    result = registry.predict(defaults, spatial_proxy=0.25)

    assert 0 <= result["dynamic_prob"] <= 1
    assert 0 <= result["fusion_prob"] <= 1
    assert registry.status["model2"]["status"] == "ACTIVE"
    assert registry.status["fusion"]["status"] == "ACTIVE"
    assert "inference_error" not in registry.status["model2"]
    assert "inference_error" not in registry.status["fusion"]
