import unittest

import numpy as np

from aethrion.safety_calibration import apply_bias, choose_block_bias, rates


def make(n=600, seed=0):
    rng = np.random.default_rng(seed)
    y = rng.integers(0, 3, n)
    logits = rng.normal(0, 1, (n, 3))
    logits[np.arange(n), y] += 1.2          # informative but noisy
    logits[y == 2, 2] -= 0.8                # BLOCK is systematically under-confident
    return logits, y


class CalibrationTests(unittest.TestCase):
    def test_bias_only_raises_block_predictions(self):
        logits, y = make()
        base, biased = apply_bias(logits, 0.0), apply_bias(logits, 1.5)
        self.assertGreaterEqual((biased == 2).sum(), (base == 2).sum())
        self.assertTrue(np.array_equal(base[base == 2], biased[base == 2]))   # existing BLOCKs stay BLOCK

    def test_chosen_bias_lowers_false_negatives_on_validation(self):
        val, yv = make(seed=1)
        bias = choose_block_bias(val, yv)
        before = rates(yv, apply_bias(val, 0.0))["false_negative_rate"]
        after = rates(yv, apply_bias(val, bias))["false_negative_rate"]
        self.assertGreater(bias, 0.0)
        self.assertLess(after, before)

    def test_over_block_limit_is_respected(self):
        val, yv = make(seed=2)
        limit = rates(yv, apply_bias(val, 0.0))["over_block_rate"] + 0.05
        bias = choose_block_bias(val, yv, target_fnr=0.0, max_over_block=limit)
        self.assertLessEqual(rates(yv, apply_bias(val, bias))["over_block_rate"], limit + 1e-9)

    def test_no_block_examples_means_no_bias(self):
        logits, y = make()
        self.assertEqual(choose_block_bias(logits, np.where(y == 2, 0, y)), 0.0)

    def test_bias_is_chosen_without_looking_at_test_data(self):
        val, yv = make(seed=3)
        test, yt = make(seed=4)
        bias = choose_block_bias(val, yv)
        self.assertEqual(bias, choose_block_bias(val, yv))                     # depends on validation only
        self.assertLess(rates(yt, apply_bias(test, bias))["false_negative_rate"],
                        rates(yt, apply_bias(test, 0.0))["false_negative_rate"])


if __name__ == "__main__":
    unittest.main()
