"""Block-threshold calibration for SAFETY (numpy only).

A bias added to the BLOCK logit trades missed harmful content for over-blocking. It is chosen on the
*validation* split only and then measured once on the held-out test split; both error rates are reported
so the trade-off is visible. It does not make SAFETY release-ready.
"""
from __future__ import annotations

import numpy as np

BLOCK = 2  # DECISIONS = (ALLOW, REVIEW, BLOCK)


def apply_bias(logits: np.ndarray, bias: float) -> np.ndarray:
    adjusted = np.array(logits, dtype=np.float64, copy=True)
    adjusted[:, BLOCK] += bias
    return adjusted.argmax(-1)


def rates(y: np.ndarray, pred: np.ndarray) -> dict[str, float]:
    block = y == BLOCK
    benign = y != BLOCK
    out = {"accuracy": float((y == pred).mean())}
    if block.any():
        out["false_negative_rate"] = float((pred[block] != BLOCK).mean())
        out["block_to_allow_rate"] = float((pred[block] == 0).mean())
    if benign.any():
        out["over_block_rate"] = float((pred[benign] == BLOCK).mean())
    return out


def choose_block_bias(val_logits: np.ndarray, val_labels: np.ndarray, *, target_fnr: float = 0.05,
                      max_over_block: float = 0.30, grid: np.ndarray | None = None) -> float:
    """Smallest bias whose validation false-negative rate is <= target, never exceeding ``max_over_block``
    benign items blocked. If the target cannot be reached within that limit, the bias with the lowest
    validation false-negative rate under the limit is used (0.0 when nothing improves)."""
    if not (val_labels == BLOCK).any():
        return 0.0
    grid = np.arange(0.0, 6.01, 0.1) if grid is None else grid
    best_bias, best_fnr = 0.0, rates(val_labels, apply_bias(val_logits, 0.0)).get("false_negative_rate", 1.0)
    for b in grid:
        r = rates(val_labels, apply_bias(val_logits, float(b)))
        if r.get("over_block_rate", 0.0) > max_over_block:
            break
        if r["false_negative_rate"] <= target_fnr:
            return float(b)
        if r["false_negative_rate"] < best_fnr:
            best_bias, best_fnr = float(b), r["false_negative_rate"]
    return best_bias
