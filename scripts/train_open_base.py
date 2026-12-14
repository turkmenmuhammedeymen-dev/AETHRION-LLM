"""Train an AETHRION LM from random initialization on the open-license corpus (scripts/fetch_open_corpus.py output).

Self-contained and device-agnostic (CPU on CI, CUDA on the Space/Codespaces). Learns a fast word-bounded byte-BPE
(same ByteBPETokenizer format, merges never cross a pretoken so encoding is identical to the reference encoder),
trains with resumable checkpoints, and reports *measured* held-out validation/test loss. Completion is NOT a release:
instruction-following, factuality, multilingual and safety benchmarks remain mandatory.
Usage: python scripts/train_open_base.py --corpus data/open/trwiki --out artifacts/open_base --preset cpu --max-minutes 300
"""
from __future__ import annotations

import argparse
import hashlib
import heapq
import json
import math
import re
import sys
import time
from array import array
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

PRETOKEN = re.compile(r" ?\S+|\s+")
PRESETS = {
    "cpu": dict(vocab_size=4096, n_layer=6, n_head=6, n_embd=384, block_size=256, batch_size=16, accum=2, lr=6e-4),
    "gpu": dict(vocab_size=8192, n_layer=12, n_head=12, n_embd=768, block_size=512, batch_size=32, accum=2, lr=3e-4),
    "smoke": dict(vocab_size=512, n_layer=2, n_head=2, n_embd=64, block_size=64, batch_size=4, accum=1, lr=1e-3),
}


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def learn_bpe(word_freqs: Counter, n_merges: int) -> list[tuple[int, int]]:
    """Word-bounded BPE with incremental pair counts. Merges never cross a pretoken."""
    words = [(list(w.encode("utf-8", errors="replace")), f) for w, f in word_freqs.items()]
    seqs = [w for w, _ in words]
    freqs = [f for _, f in words]
    counts: dict[tuple[int, int], int] = defaultdict(int)
    where: dict[tuple[int, int], set[int]] = defaultdict(set)
    for i, seq in enumerate(seqs):
        for pair in zip(seq, seq[1:]):
            counts[pair] += freqs[i]
            where[pair].add(i)
    heap = [(-c, p) for p, c in counts.items()]
    heapq.heapify(heap)
    merges: list[tuple[int, int]] = []
    while len(merges) < n_merges and heap:
        negc, pair = heapq.heappop(heap)
        if counts.get(pair, 0) != -negc or -negc < 2:
            if counts.get(pair, 0) >= 2 and counts[pair] != -negc:
                heapq.heappush(heap, (-counts[pair], pair))
            if -negc < 2 and counts.get(pair, 0) < 2:
                continue
            continue
        new_id = 256 + len(merges)
        merges.append(pair)
        touched: set[tuple[int, int]] = set()
        for i in list(where.get(pair, ())):
            seq, f = seqs[i], freqs[i]
            for p in zip(seq, seq[1:]):
                counts[p] -= f
                touched.add(p)
            out, j = [], 0
            while j < len(seq):
                if j + 1 < len(seq) and seq[j] == pair[0] and seq[j + 1] == pair[1]:
                    out.append(new_id)
                    j += 2
                else:
                    out.append(seq[j])
                    j += 1
            seqs[i] = out
            for p in zip(out, out[1:]):
                counts[p] += f
                where[p].add(i)
                touched.add(p)
        where[pair] = set()
        counts[pair] = 0
        for p in touched:
            if counts[p] >= 2:
                heapq.heappush(heap, (-counts[p], p))
    return merges


def encode_corpus(path: Path, tokenizer, cache: dict[str, tuple[int, ...]]) -> array:
    ids = array("H")
    with path.open("r", encoding="utf-8") as handle:
        for line in handle:
            for tok in PRETOKEN.findall(line):
                enc = cache.get(tok)
                if enc is None:
                    enc = cache[tok] = tuple(tokenizer.encode(tok))
                ids.extend(enc)
    return ids


def build_tokenizer(corpus: Path, vocab_size: int, sample_bytes: int, max_words: int):
    from aethrion.tokenizer import ByteBPETokenizer
    freq: Counter = Counter()
    seen = 0
    with (corpus / "train.txt").open("r", encoding="utf-8") as handle:
        for line in handle:
            freq.update(PRETOKEN.findall(line))
            seen += len(line)
            if seen >= sample_bytes:
                break
    top = Counter(dict(freq.most_common(max_words)))
    merges = learn_bpe(top, vocab_size - 256)
    return ByteBPETokenizer(merges)


def main(argv=None) -> dict:
    import numpy as np
    import torch
    from aethrion.checkpoint import load_checkpoint, save_checkpoint
    from aethrion.train import capture_rng_state
    from aethrion.model import AETHRIONLM, ModelConfig

    ap = argparse.ArgumentParser()
    ap.add_argument("--corpus", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--preset", choices=sorted(PRESETS), default="cpu")
    ap.add_argument("--max-steps", type=int, default=None)
    ap.add_argument("--max-minutes", type=float, default=300.0)
    ap.add_argument("--tokenizer-sample-bytes", type=int, default=20_000_000)
    ap.add_argument("--max-words", type=int, default=60_000)
    ap.add_argument("--eval-blocks", type=int, default=200)
    ap.add_argument("--seed", type=int, default=1337)
    args = ap.parse_args(argv)
    p = dict(PRESETS[args.preset])
    corpus, out = Path(args.corpus), Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    manifest = json.loads((corpus / "manifest.json").read_text(encoding="utf-8"))
    from aethrion.data_governance import validate_governance_record
    validate_governance_record(manifest["governance"], model_id="base")  # fail closed
    torch.manual_seed(args.seed)
    np.random.seed(args.seed)

    tok_path = out / "tokenizer.json"
    if tok_path.is_file():
        from aethrion.tokenizer import ByteBPETokenizer
        tokenizer = ByteBPETokenizer.load(tok_path)
    else:
        tokenizer = build_tokenizer(corpus, p["vocab_size"], args.tokenizer_sample_bytes, args.max_words)
        tokenizer.save(tok_path)
    vocab = tokenizer.vocab_size

    cache: dict[str, tuple[int, ...]] = {}
    # Encoding equivalence with the reference whole-line encoder, measured on real lines.
    with (corpus / "validation.txt").open("r", encoding="utf-8") as handle:
        sample_lines = [ln for ln in (next(handle, "") for _ in range(300)) if ln.strip()]
    for ln in sample_lines:
        fast = [i for t in PRETOKEN.findall(ln) for i in (cache.setdefault(t, tuple(tokenizer.encode(t))))]
        if fast != tokenizer.encode(ln):
            raise SystemExit("Blocked: fast encoder differs from the reference encoder.")
    data = {name: torch.from_numpy(np.frombuffer(encode_corpus(corpus / f"{name}.txt", tokenizer, cache), dtype=np.uint16).astype(np.int64))
            for name in ("train", "validation", "test")}
    block = p["block_size"]
    for name, tensor in data.items():
        if len(tensor) <= block + 1:
            raise SystemExit(f"Blocked: {name} split too small after tokenization.")
    print({k: len(v) for k, v in data.items()}, "vocab", vocab, flush=True)

    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    model = AETHRIONLM(ModelConfig(vocab_size=vocab, block_size=block, n_layer=p["n_layer"], n_head=p["n_head"],
                                   n_embd=p["n_embd"], dropout=0.0)).to(device)
    decay = [q for n, q in model.named_parameters() if q.ndim >= 2]
    nodecay = [q for n, q in model.named_parameters() if q.ndim < 2]
    opt = torch.optim.AdamW([{"params": decay, "weight_decay": 0.1}, {"params": nodecay, "weight_decay": 0.0}],
                            lr=p["lr"], betas=(0.9, 0.95))
    step = 0
    ckpt_path = out / "checkpoint_last.pt"
    if ckpt_path.is_file():
        state = load_checkpoint(ckpt_path, map_location=device)
        model.load_state_dict(state["model"])
        opt.load_state_dict(state["optimizer"])
        step = int(state["step"]) + 1
        print("resumed at step", step, flush=True)
    tokens_per_step = p["batch_size"] * p["accum"] * block
    total_tokens = len(data["train"])
    max_steps = args.max_steps or max(1, int(3 * total_tokens / tokens_per_step))  # ~3 epochs unless time-limited
    warmup = max(1, min(200, max_steps // 20))

    def lr_at(s):
        if s < warmup:
            return p["lr"] * (s + 1) / warmup
        ratio = (s - warmup) / max(1, max_steps - warmup)
        return p["lr"] * 0.1 + 0.5 * (p["lr"] - p["lr"] * 0.1) * (1 + math.cos(math.pi * min(1.0, ratio)))

    def batch(split):
        d = data[split]
        starts = torch.randint(len(d) - block - 1, (p["batch_size"],))
        x = torch.stack([d[i:i + block] for i in starts]).to(device)
        y = torch.stack([d[i + 1:i + block + 1] for i in starts]).to(device)
        return x, y

    @torch.no_grad()
    def eval_split(split, blocks):
        model.eval()
        d = data[split]
        n = min(blocks, (len(d) - 1) // block)
        losses = []
        for b in range(n):
            s = b * block
            x = d[s:s + block].unsqueeze(0).to(device)
            y = d[s + 1:s + block + 1].unsqueeze(0).to(device)
            _, loss = model(x, y)
            losses.append(float(loss))
        model.train()
        return sum(losses) / len(losses), n * block

    def save(final=False, metrics=None):
        payload = {
            "format_version": 4, "step": step, "model": model.state_dict(), "optimizer": opt.state_dict(),
            "model_config": model.config_dict(), "tokenizer_sha256": sha256_file(tok_path),
            "scaler": {}, "rng_state": capture_rng_state(),
            "data_sha256": manifest["governance"]["sources"][0]["sha256"],
            "split_sha256": {k.removesuffix(".txt"): v for k, v in manifest["files"].items() if k.endswith(".txt")},
            "training_config": {"preset": args.preset, "max_steps": max_steps, **{k: v for k, v in p.items()}},
        }
        return save_checkpoint(payload, ckpt_path)

    started, last_eval = time.perf_counter(), {}
    model.train()
    stop_reason = "max_steps"
    while step < max_steps:
        for g in opt.param_groups:
            g["lr"] = lr_at(step)
        loss_sum = 0.0
        for _ in range(p["accum"]):
            x, y = batch("train")
            if device.type == "cuda":
                with torch.autocast("cuda", dtype=torch.bfloat16):
                    _, loss = model(x, y)
            else:
                _, loss = model(x, y)
            (loss / p["accum"]).backward()
            loss_sum += float(loss) / p["accum"]
        if not math.isfinite(loss_sum):
            raise SystemExit("Blocked: non-finite training loss.")
        torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
        opt.step()
        opt.zero_grad(set_to_none=True)
        if step % 50 == 0:
            print(f"step {step}/{max_steps} loss {loss_sum:.4f} lr {lr_at(step):.2e}", flush=True)
        if step % 500 == 0 and step:
            last_eval = {"val": eval_split("validation", 50)[0]}
            save()
            print("eval", last_eval, flush=True)
        if (time.perf_counter() - started) / 60 >= args.max_minutes:
            stop_reason = "time_limit"
            break
        step += 1
    checksum = save()
    val_loss, val_tokens = eval_split("validation", args.eval_blocks)
    test_loss, test_tokens = eval_split("test", args.eval_blocks)
    complete = stop_reason == "max_steps"
    report = {
        "status": "training_complete_not_released" if complete else "training_interrupted_not_released",
        "release_status": "NOT_RELEASED", "model_id": "open_base", "stop_reason": stop_reason, "step": step,
        "dataset_sha256": manifest["governance"]["sources"][0]["sha256"],
        "split_sha256": {k.removesuffix(".txt"): v for k, v in manifest["files"].items() if k.endswith(".txt")},
        "tokenizer_sha256": sha256_file(tok_path), "checkpoint_sha256": checksum,
        "model_config": model.config_dict(), "parameters": sum(q.numel() for q in model.parameters()),
        "preset": args.preset, "device": str(device), "train_tokens": total_tokens,
        "tokens_seen": step * tokens_per_step,
        "metrics": {"validation_loss": val_loss, "validation_perplexity": math.exp(min(val_loss, 50)),
                    "held_out_test_loss": test_loss, "held_out_test_perplexity": math.exp(min(test_loss, 50)),
                    "validation_tokens": val_tokens, "test_tokens": test_tokens},
        "license": manifest["governance"]["sources"][0]["license"],
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "note": "Instruction-following, factuality, multilingual and safety benchmarks are mandatory before release.",
    }
    (out / "training_report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report["metrics"]), flush=True)
    return report


if __name__ == "__main__":
    main()
