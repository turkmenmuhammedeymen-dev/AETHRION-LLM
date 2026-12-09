from types import SimpleNamespace

import numpy as np
import torch

from aethrion import specialist_eval as se


def test_edit_distance():
    assert se._edit_distance("kitten", "sitting") == 3
    assert se._edit_distance([], [1, 2]) == 2


class PerfectASR(torch.nn.Module):
    config = SimpleNamespace(blank_id=0)

    def __init__(self, targets):
        super().__init__()
        self.targets = targets
        self.calls = 0

    def forward(self, feats, lengths):
        seq = []
        for t in self.targets[self.calls]:
            seq += [t, 0]
        self.calls += 1
        logits = torch.full((len(seq), 1, 300), -10.0)
        for k, t in enumerate(seq):
            logits[k, 0, t] = 0.0
        return logits, torch.tensor([len(seq)])


def test_asr_greedy_ctc_perfect_transcript_scores_zero():
    targets = [[104, 105], [111, 107, 107]]
    arrays = {"features": np.zeros((2, 8, 4)), "input_lengths": np.array([8, 8]),
              "targets": np.array([[104, 105, 0], [111, 107, 107]]), "target_lengths": np.array([2, 3])}
    m = se._asr_metrics(PerfectASR(targets), arrays, [0, 1], "cpu")["task_metrics"]
    assert m["cer"] == 0.0 and m["support"] == 2


class FixedShape(torch.nn.Module):
    config = SimpleNamespace(diffusion_steps=50)

    def __init__(self, points):
        super().__init__()
        self.points = points

    def generate(self, tokens, inference_steps):
        from aethrion.model_3d import normalize_point_cloud
        return normalize_point_cloud(self.points.clone())


def test_point_cloud_metrics_identical_shape_has_zero_chamfer():
    pts = torch.randn(1, 64, 3)
    arrays = {"token_ids": np.ones((1, 4), dtype=np.int64), "points": pts.numpy()}
    m = se._point_cloud_metrics(FixedShape(pts), arrays, [0], "cpu")["task_metrics"]
    assert m["chamfer_distance"] < 1e-6 and m["point_cloud_validity"] == 1.0
