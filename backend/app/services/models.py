from __future__ import annotations
import json
import math
from typing import Optional

import joblib
import numpy as np
import pandas as pd

from ..config import MODEL_DIR, ENABLE_EXPERIMENTAL_FUSION, ENABLE_RECONSTRUCTED_MODEL2


class ModelRegistry:
    """Loads and runs only the supplied artifacts that are genuinely usable.

    - Model 1: calibrated susceptibility classifier (ACTIVE).
    - Model 2: reconstructed NN — DISABLED until the original class is supplied.
    - Model 3: IsolationForest anomaly evidence (ACTIVE).
    - Model 4: supplied artifact is a climate classifier, NOT spatial
      vulnerability -> DISABLED.
    - Fusion: 4-input network requiring Model 2 + a Model 4
      spatial_vulnerability_score -> DISABLED unless ENABLE_EXPERIMENTAL_FUSION.
    """

    def __init__(self):
        self.status: dict[str, dict] = {}
        self.m1 = self.m2 = self.m2_pre = self.m3 = self.m3_scaler = self.fusion = self.fusion_scaler = None
        self.m1_features = self.m2_features = self.m3_features = []
        self._load()

    # ------------------------------------------------------------------
    def _load(self):
        # Model 1
        try:
            self.m1 = joblib.load(MODEL_DIR / "model1" / "model_1_pipeline.pkl")
            cfg = json.loads((MODEL_DIR / "model1" / "feature_config.json").read_text())
            self.m1_features = cfg["feature_order"]
            self.status["model1"] = {
                "name": "Terrain/Susceptibility Classifier",
                "loaded": True,
                "enabled": True,
                "status": "ACTIVE",
                "artifact": "model_1_pipeline.pkl",
                "framework": "scikit-learn CalibratedClassifierCV (LogisticRegression)",
                "n_features": len(self.m1_features),
                "default_inputs": True,
                "note": "Calibrated P(landslide) used as the primary operational score when fusion is unavailable.",
            }
        except Exception as e:  # noqa: BLE001
            self.status["model1"] = {"name": "Terrain/Susceptibility Classifier", "loaded": False,
                                     "enabled": False, "status": "ERROR", "error": str(e), "default_inputs": True}

        # Model 3
        try:
            self.m3_scaler = joblib.load(MODEL_DIR / "model3" / "model_3_scaler.pkl")
            self.m3 = joblib.load(MODEL_DIR / "model3" / "model_3_isolation_forest.pkl")
            cfg = json.loads((MODEL_DIR / "model3" / "model_3_feature_config.json").read_text())
            self.m3_features = cfg["feature_order"]
            self.status["model3"] = {
                "name": "Environmental Anomaly Detector",
                "loaded": True,
                "enabled": True,
                "status": "ACTIVE",
                "artifact": "model_3_isolation_forest.pkl",
                "framework": "scikit-learn IsolationForest",
                "n_features": len(self.m3_features),
                "note": "Anomaly evidence only; not a calibrated landslide probability.",
            }
        except Exception as e:  # noqa: BLE001
            self.status["model3"] = {"name": "Environmental Anomaly Detector", "loaded": False,
                                     "enabled": False, "status": "ERROR", "error": str(e)}

        # Model 2 (reconstructed)
        try:
            self.m2 = json.loads(
                (MODEL_DIR / "model2" / "model2_dynamic_risk_nn_weights.json").read_text()
            )["state_dict"]
            preprocessor = joblib.load(MODEL_DIR / "model2" / "model2_preprocessor.pkl")
            self.m2_pre = preprocessor["preprocessor"] if isinstance(preprocessor, dict) else preprocessor
            cfg = json.loads((MODEL_DIR / "model2" / "model2_feature_config.json").read_text())
            self.m2_features = cfg["feature_order"]
            self.status["model2"] = {
                "name": "Dynamic Risk Neural Network",
                "loaded": True,
                "enabled": ENABLE_RECONSTRUCTED_MODEL2,
                "status": "ACTIVE" if ENABLE_RECONSTRUCTED_MODEL2 else "DISABLED",
                "artifact": "model2_dynamic_risk_nn_weights.json",
                "framework": "NumPy (exported PyTorch state_dict)",
                "n_features": len(self.m2_features),
                "reason": ("Original Model 2 class definition is missing. The checkpoint supports a "
                           "34->64->32->16->1 architecture, but its training activations cannot be confirmed."),
                "note": "Enable only with ENABLE_RECONSTRUCTED_MODEL2=true.",
            }
        except Exception as e:  # noqa: BLE001
            self.status["model2"] = {"name": "Dynamic Risk Neural Network", "loaded": False,
                                     "enabled": False, "status": "DISABLED",
                                     "reason": f"Cannot load state dict: {e}"}

        # Model 4
        self.status["model4"] = {
            "name": "Spatial Vulnerability Model",
            "loaded": False,
            "enabled": False,
            "status": "DISABLED",
            "reason": ("Supplied Model 4 artifact predicts a 5-class climate label, "
                       "not a 0-1 spatial_vulnerability_score required by the fusion engine."),
        }

        # Fusion
        try:
            self.fusion = json.loads(
                (MODEL_DIR / "fusion" / "fusion_model_weights.json").read_text()
            )["state_dict"]
            self.fusion_scaler = joblib.load(MODEL_DIR / "fusion" / "feature_scaler.pkl")
            self.status["fusion"] = {
                "name": "Fusion Decision Engine",
                "loaded": True,
                "enabled": ENABLE_EXPERIMENTAL_FUSION,
                "status": "ACTIVE" if ENABLE_EXPERIMENTAL_FUSION else "DISABLED",
                "framework": "NumPy (exported PyTorch state_dict)",
                "inputs": ["susceptibility_prob", "dynamic_prob", "anomaly_score", "spatial_vulnerability_score"],
                "reason": ("Requires Model 2 dynamic_prob and a real Model 4 spatial_vulnerability_score. "
                           "Experimental mode substitutes a GIS exposure proxy."),
                "note": "Enable only with ENABLE_EXPERIMENTAL_FUSION=true.",
            }
        except Exception as e:  # noqa: BLE001
            self.status["fusion"] = {"name": "Fusion Decision Engine", "loaded": False,
                                     "enabled": False, "status": "ERROR", "error": str(e),
                                     "reason": "Fusion artifact failed to load."}

    def _model1_feature_importance(self) -> list[dict]:
        try:
            if self.m1 is None or self.m1_features == []:
                return []
            clf = self.m1.calibrated_classifiers_[0].estimator.named_steps["classifier"]
            if not hasattr(clf, "coef_"):
                return []
            coef = np.asarray(clf.coef_[0], dtype=float)
            ranked = []
            for idx, feat in enumerate(self.m1_features):
                if feat == "Slope_Angle":
                    continue
                ranked.append({
                    "feature": feat,
                    "coefficient": float(coef[idx]),
                    "absolute_weight": float(abs(coef[idx])),
                })
            ranked.sort(key=lambda x: abs(x["coefficient"]), reverse=True)
            slope_idx = self.m1_features.index("Slope_Angle")
            slope_coef = float(coef[slope_idx]) if slope_idx < len(coef) else 0.0
            return [
                {
                    "feature": "Slope_Angle",
                    "coefficient": slope_coef,
                    "absolute_weight": float(abs(slope_coef)),
                    "direction": "positive" if slope_coef >= 0 else "negative",
                    "rank": 1,
                },
                *[
                    {
                        **item,
                        "rank": idx + 2,
                    }
                    for idx, item in enumerate(ranked[:9])
                ],
            ]
        except Exception as e:  # noqa: BLE001
            self.status["model1"]["feature_importance_error"] = str(e)
            return []

    # ------------------------------------------------------------------
    def predict(self, features: dict, spatial_proxy: Optional[float] = None) -> dict:
        out: dict = {}
        if self.m1 is not None:
            try:
                df = pd.DataFrame([[features.get(k) for k in self.m1_features]], columns=self.m1_features)
                p = float(self.m1.predict_proba(df)[0, 1])
                out["susceptibility_prob"] = max(0.0, min(1.0, p))
                out["model1_feature_importance"] = self._model1_feature_importance()
                try:
                    slope_idx = self.m1_features.index("Slope_Angle")
                    out["slope_feature_input_received"] = features.get("Slope_Angle")
                    out["slope_feature_model_index"] = slope_idx
                except Exception:
                    out["slope_feature_input_received"] = features.get("Slope_Angle")
                    out["slope_feature_model_index"] = None
            except Exception as e:  # noqa: BLE001
                self.status["model1"]["inference_error"] = str(e)

        if ENABLE_RECONSTRUCTED_MODEL2 and self.m2 is not None and self.m2_pre is not None:
            try:
                df = pd.DataFrame([[features.get(k) for k in self.m2_features]], columns=self.m2_features)
                x = self.m2_pre.transform(df)
                p = float(_forward_model2(x, self.m2).reshape(-1)[0])
                out["dynamic_prob"] = max(0.0, min(1.0, p))
            except Exception as e:  # noqa: BLE001
                self.status["model2"]["inference_error"] = str(e)

        if self.m3 is not None and self.m3_scaler is not None:
            try:
                df = pd.DataFrame([[features.get(k) for k in self.m3_features]], columns=self.m3_features)
                x = self.m3_scaler.transform(df)
                decision = float(self.m3.decision_function(x)[0])
                # Map small negative decision -> high anomaly. Fixed scale (20)
                # chosen so decision==-0.15 -> ~0.95. Score is evidence, not probability.
                anomaly = float(1 / (1 + math.exp(20 * decision)))
                out["anomaly_score"] = max(0.0, min(1.0, anomaly))
                out["anomaly_decision_function"] = round(decision, 6)
            except Exception as e:  # noqa: BLE001
                self.status["model3"]["inference_error"] = str(e)

        if ENABLE_EXPERIMENTAL_FUSION and self.fusion is not None and self.fusion_scaler is not None:
            required = ["susceptibility_prob", "dynamic_prob", "anomaly_score"]
            if spatial_proxy is not None and all(k in out for k in required) and self.m2 is not None:
                try:
                    arr = np.array([[out["susceptibility_prob"], out["dynamic_prob"], out["anomaly_score"], spatial_proxy]])
                    scaled = self.fusion_scaler.transform(arr)
                    fp = float(_forward_fusion(scaled, self.fusion).reshape(-1)[0])
                    out["fusion_prob"] = max(0.0, min(1.0, fp))
                    out["spatial_vulnerability_score"] = spatial_proxy
                    out["fusion_mode"] = "experimental_proxy"
                except Exception as e:  # noqa: BLE001
                    self.status["fusion"]["inference_error"] = str(e)
        return out


def _linear(values: np.ndarray, state: dict, prefix: str) -> np.ndarray:
    weight = np.asarray(state[f"{prefix}.weight"], dtype=np.float32)
    bias = np.asarray(state[f"{prefix}.bias"], dtype=np.float32)
    return np.asarray(values, dtype=np.float32) @ weight.T + bias


def _relu(values: np.ndarray) -> np.ndarray:
    return np.maximum(values, np.float32(0))


def _sigmoid(values: np.ndarray) -> np.ndarray:
    values = np.asarray(values, dtype=np.float32)
    positive = values >= 0
    result = np.empty_like(values)
    result[positive] = 1 / (1 + np.exp(-values[positive]))
    exp_values = np.exp(values[~positive])
    result[~positive] = exp_values / (1 + exp_values)
    return result


def _batch_norm(values: np.ndarray, state: dict, prefix: str) -> np.ndarray:
    values = np.asarray(values, dtype=np.float32)
    mean = np.asarray(state[f"{prefix}.running_mean"], dtype=np.float32)
    variance = np.asarray(state[f"{prefix}.running_var"], dtype=np.float32)
    weight = np.asarray(state[f"{prefix}.weight"], dtype=np.float32)
    bias = np.asarray(state[f"{prefix}.bias"], dtype=np.float32)
    normalized = (values - mean) / np.sqrt(variance + np.float32(1e-5))
    return normalized * weight + bias


def _forward_model2(values: np.ndarray, state: dict) -> np.ndarray:
    values = _linear(values, state, "network.0")
    values = _relu(_batch_norm(values, state, "network.1"))
    values = _linear(values, state, "network.4")
    values = _relu(_batch_norm(values, state, "network.5"))
    values = _relu(_linear(values, state, "network.8"))
    return _sigmoid(_linear(values, state, "network.10"))


def _forward_fusion(values: np.ndarray, state: dict) -> np.ndarray:
    values = _linear(values, state, "net.0")
    values = np.asarray(values, dtype=np.float32)
    mean = np.mean(values, axis=1, keepdims=True, dtype=np.float32)
    centered = values - mean
    variance = np.mean(centered * centered, axis=1, keepdims=True, dtype=np.float32)
    normalized = centered / np.sqrt(variance + np.float32(1e-5))
    normalized = normalized * np.asarray(state["net.1.weight"], dtype=np.float32)
    normalized += np.asarray(state["net.1.bias"], dtype=np.float32)
    values = _relu(normalized)
    values = _relu(_linear(values, state, "net.4"))
    return _sigmoid(_linear(values, state, "net.6"))