import importlib.util, json, tempfile, unittest
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("tob", ROOT / "scripts" / "train_open_base.py")
tob = importlib.util.module_from_spec(spec); spec.loader.exec_module(tob)
fspec = importlib.util.spec_from_file_location("foc", ROOT / "scripts" / "fetch_open_corpus.py")
foc = importlib.util.module_from_spec(fspec); fspec.loader.exec_module(foc)

TEXT = ("Ankara Türkiye'nin başkentidir ve İç Anadolu'da bulunur. İstanbul büyük bir şehirdir. "
        "Kitap okumak bilgiyi artırır ve düşünmeyi geliştirir. ") 


class OpenBaseTests(unittest.TestCase):
    def test_bpe_merges_stay_inside_words_and_fast_encode_matches_reference(self):
        from aethrion.tokenizer import ByteBPETokenizer
        lines = [(TEXT + f"Madde {i % 7} açıklaması.\n") for i in range(400)]
        freq = Counter(t for ln in lines for t in tob.PRETOKEN.findall(ln))
        tok = ByteBPETokenizer(tob.learn_bpe(freq, 200))
        self.assertGreater(tok.vocab_size, 256)
        for ln in lines[:50]:
            fast = [i for t in tob.PRETOKEN.findall(ln) for i in tok.encode(t)]
            self.assertEqual(fast, tok.encode(ln))
            self.assertEqual(tok.decode(fast), ln)

    def test_smoke_training_end_to_end(self):
        pytest = __import__("pytest")
        pytest.importorskip("torch"); pytest.importorskip("numpy")
        rows = [{"id": str(i), "title": f"M{i}", "url": f"https://tr.wikipedia.org/wiki/M{i}",
                 "text": (TEXT * 6) + f"\nBenzersiz içerik numarası {i} {i * 7919} paragrafı uzun ve ayrıdır, hiçbir kişisel bilgi içermez."} for i in range(400)]
        splits, articles, stats, owner = foc.process_rows(rows, max_bytes=10_000_000, min_chars=50)
        for k in ("train", "validation", "test"):
            self.assertTrue(splits[k], k)
        with tempfile.TemporaryDirectory() as d:
            corpus = Path(d) / "c"; out = Path(d) / "o"
            foc.write_outputs(corpus, splits, articles, stats, owner, license_spdx="CC-BY-SA-4.0",
                              revision="a" * 40, uri="https://huggingface.co/datasets/x/y")
            report = tob.main(["--corpus", str(corpus), "--out", str(out), "--preset", "smoke",
                               "--max-steps", "6", "--eval-blocks", "5", "--tokenizer-sample-bytes", "200000"])
            self.assertEqual(report["status"], "training_complete_not_released")
            self.assertEqual(report["release_status"], "NOT_RELEASED")
            self.assertGreater(report["metrics"]["held_out_test_loss"], 0)
            self.assertTrue((out / "checkpoint_last.pt").is_file())
            again = tob.main(["--corpus", str(corpus), "--out", str(out), "--preset", "smoke",
                              "--max-steps", "8", "--eval-blocks", "5"])  # resumes
            self.assertGreaterEqual(again["step"], 7)


if __name__ == "__main__":
    unittest.main()
