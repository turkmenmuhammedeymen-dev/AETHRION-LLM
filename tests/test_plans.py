"""Paket kataloğu testleri (yalnızca standart kütüphane)."""
import json
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
KNOWN = {"chat", "code", "research", "safety", "vision", "image", "asr", "tts", "vocoder", "3d", "document"}


class PlanCatalogTests(unittest.TestCase):
    def setUp(self):
        self.plans = json.loads((ROOT / "plans" / "plans.json").read_text(encoding="utf-8"))
        self.manifest = json.loads((ROOT / "models" / "manifest.json").read_text(encoding="utf-8"))["models"]

    def test_model_ids_known(self):
        for plan in self.plans["plans"]:
            self.assertTrue(set(plan["models"]) <= KNOWN, plan["id"])
        self.assertEqual(set(self.manifest), KNOWN)

    def test_free_has_no_mail_agent_and_no_price_in_paid(self):
        free = next(p for p in self.plans["plans"] if p["id"] == "free")
        self.assertEqual(free["limits"]["mail_agent_mailboxes"], 0)
        for plan in self.plans["plans"]:
            if plan["id"] != "free":
                self.assertIsNone(plan["price"])

    def test_models_are_cumulative(self):
        sets = [set(p["models"]) for p in self.plans["plans"]]
        for lower, upper in zip(sets, sets[1:]):
            self.assertTrue(lower <= upper)



class PackagesViewTests(unittest.TestCase):
    def test_render_logged_out_and_in(self):
        from aethrion.packages import render_packages, choose_plan, load_plans, LOGIN_URL
        plans = load_plans()
        self.assertIsNotNone(plans)
        out = render_packages(plans, set(), None)
        self.assertIn("giriş yapmalısın", out)
        self.assertIn("henüz yok", out)  # hiçbir model released değil
        self.assertIn("Hesabın: **ali**", render_packages(plans, set(), "ali"))
        self.assertIn(LOGIN_URL, choose_plan("pro", None))
        self.assertIn("henüz etkin değil", choose_plan("pro", "ali"))

    def test_released_model_is_listed_active(self):
        from aethrion.packages import render_packages, load_plans
        out = render_packages(load_plans(), {"chat"}, "ali")
        self.assertIn("Şu an açık modeller: chat", out)


if __name__ == "__main__":
    unittest.main()
