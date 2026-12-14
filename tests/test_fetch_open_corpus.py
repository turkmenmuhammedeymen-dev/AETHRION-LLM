import importlib.util, json, tempfile, unittest
from pathlib import Path

spec = importlib.util.spec_from_file_location("foc", Path(__file__).resolve().parents[1] / "scripts" / "fetch_open_corpus.py")
foc = importlib.util.module_from_spec(spec); spec.loader.exec_module(foc)
from aethrion.data_governance import GovernanceError, validate_governance_record

LONG = "Ankara, Türkiye'nin başkentidir ve İç Anadolu Bölgesi'nde yer alan büyük bir şehirdir. " * 4


def rows(n=60):
    out = [{"id": str(i), "title": f"Madde {i}", "url": f"https://tr.wikipedia.org/wiki/M{i}",
            "text": f"{LONG} Madde numarası {i} hakkında ayrıntılı ve benzersiz bir paragraf içeriği burada yer alır, sayı {i * 7919}."} for i in range(n)]
    out.append({"id": "pii", "title": "K", "url": "u", "text": LONG + "\nBize ali@example.com adresinden ulaşın, telefon 0532 123 45 67 ve çok uzun bir paragraf daha."})
    out.append({"id": "dup", "title": "D", "url": "u", "text": out[0]["text"]})
    return out


class OpenCorpusTests(unittest.TestCase):
    def test_pipeline_filters_dedups_splits_and_produces_valid_governance(self):
        splits, articles, stats, owner = foc.process_rows(rows(), max_bytes=10_000_000)
        self.assertGreaterEqual(stats["dropped_pii"], 1)
        self.assertGreaterEqual(stats["dropped_duplicate"], 1)
        joined = "\n".join("\n".join(v) for v in splits.values())
        self.assertNotIn("ali@example.com", joined); self.assertNotIn("0532", joined)
        self.assertEqual(sum(len(v) for v in splits.values()), stats["articles_kept"])
        with tempfile.TemporaryDirectory() as d:
            m = foc.write_outputs(Path(d), splits, articles, stats, owner, license_spdx="CC-BY-SA-4.0",
                                  revision="a" * 40, uri="https://huggingface.co/datasets/x/y")
            rec = json.loads((Path(d) / "manifest.json").read_text())["governance"]
            validate_governance_record(rec, model_id="base")
            self.assertIs(rec["human_review_performed"], False)
            self.assertTrue((Path(d) / "ATTRIBUTION.md").is_file())

    def test_split_is_deterministic_and_article_disjoint(self):
        self.assertEqual(foc.split_of("42"), foc.split_of("42"))
        _, _, _, owner = foc.process_rows(rows(300), max_bytes=10_000_000)
        self.assertEqual(set(owner.values()), {"train", "validation", "test"})

    def test_unpinned_revision_or_bad_license_is_rejected(self):
        splits, articles, stats, owner = foc.process_rows(rows(), max_bytes=10_000_000)
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaises(GovernanceError):
                foc.write_outputs(Path(d), splits, articles, stats, owner, license_spdx="CC-BY-SA-4.0",
                                  revision="main", uri="https://huggingface.co/datasets/x/y")
        with self.assertRaises(SystemExit):
            foc.pick_license(["cc-by-nc-4.0", "gfdl"])
        self.assertEqual(foc.pick_license(["cc-by-sa-3.0", "gfdl"]), "CC-BY-SA-3.0")

    def test_byte_cap_is_respected(self):
        _, _, stats, _ = foc.process_rows(rows(200), max_bytes=20_000)
        self.assertLessEqual(stats["bytes"], 20_000)


if __name__ == "__main__":
    unittest.main()
