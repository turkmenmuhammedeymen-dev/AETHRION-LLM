"""Shared, resumable training runner for first-party specialist models.

Training is impossible until specialist_data.py verifies the explicit dataset,
source-license, privacy and consent approvals. No model is automatically
marked trained or released by this command.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import random
import shutil
import signal
import time
from typing import Any

import numpy as np
import torch
import torch.nn as nn

from aethrion.specialist_data import validate_specialist_dataset
from aethrion.checkpoint import (
    _fsync_directory,
    _fsync_file,
    _write_text_fsync,
    reconcile_metrics_jsonl,
    write_json_atomic,
)
from aethrion.training_config import require_finite_number, require_int, validate_numeric_tree


_STOP_REQUESTED = False


def _request_stop(signum, frame):
    global _STOP_REQUESTED
    # Signal handlers must not write to buffered stdout/stderr: a signal can
    # interrupt an in-progress print and cause a reentrant I/O RuntimeError.
    _STOP_REQUESTED = True


def _manifest_repository_root(manifest_path: str | Path) -> Path:
    """Find the checkout root; isolated tests fall back to the manifest directory."""
    manifest = Path(manifest_path).resolve()
    for parent in (manifest.parent, *manifest.parent.parents):
        if (parent / ".git").exists():
            return parent.resolve()
    return manifest.parent.resolve()


def _resolve_artifact_path(root: Path, raw_value: str | Path, label: str) -> Path:
    """Confine training outputs and resume checkpoints to the project checkout."""
    candidate = Path(raw_value)
    if not str(raw_value).strip():
        raise ValueError(f"{label} must be a non-empty path.")
    if not candidate.is_absolute() and any(part == '..' for part in candidate.parts):
        raise ValueError(f"{label} must not contain parent traversal.")
    resolved = (candidate if candidate.is_absolute() else root / candidate).resolve()
    try:
        resolved.relative_to(root.resolve())
    except ValueError as exc:
        raise ValueError(f"{label} escapes the AETHRION repository root.") from exc
    if resolved == root.resolve():
        raise ValueError(f"{label} must not target the repository root itself.")
    return resolved

def _build_model(model_id: str, config: dict[str, Any]) -> nn.Module:
    if model_id == "code":
        from aethrion.code_model import AETHRIONCodeLM, CodeModelConfig
        return AETHRIONCodeLM(CodeModelConfig(**config))
    if model_id == "vision":
        from aethrion.vision_model import AETHRIONVision, VisionConfig
        return AETHRIONVision(VisionConfig(**config))
    if model_id == "image":
        from aethrion.image_model import AETHRIONImageGenerator, ImageModelConfig
        return AETHRIONImageGenerator(ImageModelConfig(**config))
    if model_id == "asr":
        from aethrion.asr_model import AETHRIONASR, ASRConfig
        return AETHRIONASR(ASRConfig(**config))
    if model_id == "tts":
        from aethrion.tts_model import AETHRIONTTS, TTSConfig
        return AETHRIONTTS(TTSConfig(**config))
    if model_id == "vocoder":
        from aethrion.tts_model import AETHRIONVocoder
        return AETHRIONVocoder(**config)
    if model_id == "3d":
        from aethrion.model_3d import AETHRION3D, Model3DConfig
        return AETHRION3D(Model3DConfig(**config))
    if model_id == "research":
        from aethrion.research_model import AETHRIONResearch, ResearchConfig
        return AETHRIONResearch(ResearchConfig(**config))
    if model_id == "document":
        from aethrion.document_model import AETHRIONDocument, DocumentConfig
        return AETHRIONDocument(DocumentConfig(**config))
    if model_id == "safety":
        from aethrion.safety_model import AETHRIONSafe, SafetyConfig
        return AETHRIONSafe(SafetyConfig(**config))
    raise ValueError(f"Unsupported specialist model_id: {model_id}")


def _to_batch(arrays: dict[str, np.ndarray], keys: list[str], indices: torch.Tensor,
              device: torch.device) -> dict[str, torch.Tensor]:
    batch: dict[str, torch.Tensor] = {}
    if isinstance(indices, torch.Tensor):
        index_np = indices.detach().cpu().numpy()
    else:
        index_np = np.asarray(indices, dtype=np.int64)
    for key in keys:
        value = np.asarray(arrays[key][index_np])
        tensor = torch.from_numpy(value.copy())
        if key in {
            "token_ids", "query_ids", "passage_ids", "layout_ids", "tag_labels",
            "decision_labels", "reason_labels", "input_lengths", "target_lengths", "targets",
            "frame_to_token", "start_positions", "end_positions",
        }:
            tensor = tensor.long()
        elif tensor.dtype == torch.uint8 and key in {"images"}:
            tensor = tensor.float().div(127.5).sub(1.0)
        elif tensor.dtype in (torch.float64, torch.float16, torch.bfloat16):
            tensor = tensor.float()
        batch[key] = tensor.to(device)
    return batch


def _loss(model: nn.Module, model_id: str, batch: dict[str, torch.Tensor]) -> torch.Tensor:
    if model_id == "code":
        ids = batch["token_ids"]
        if ids.ndim != 2 or ids.size(1) < 2:
            raise ValueError("code token_ids must have shape [batch, sequence>=2]")
        return model(ids[:, :-1], ids[:, 1:])[1]
    if model_id == "vision":
        ids = batch["token_ids"]
        mask = batch.get("attention_mask")
        if mask is None:  # right-padded id 0 must not be pooled as content
            mask = ids != 0
            mask[:, 0] = True
        keep = int(mask.sum(dim=1).max().item())
        return model(batch["images"], ids[:, :keep], mask[:, :keep])["loss"]
    if model_id == "image":
        return model.diffusion_loss(batch["images"], batch["token_ids"])
    if model_id == "asr":
        targets = batch["targets"]
        lengths = batch["target_lengths"]
        if targets.ndim != 2 or lengths.ndim != 1:
            raise ValueError("ASR targets must be padded [batch,target_length] with target_lengths")
        flattened = torch.cat([targets[i, :int(lengths[i].item())] for i in range(targets.size(0))])
        return model.ctc_loss(batch["features"], flattened, batch["input_lengths"], lengths)
    if model_id == "tts":
        acoustic = model.acoustic_loss(
            batch["token_ids"], batch["frame_to_token"], batch["target_mels"], batch.get("frame_mask"), batch.get("token_mask")
        )
        duration = model.duration_loss(batch["token_ids"], batch["durations"], batch.get("token_mask"))
        return acoustic + 0.1 * duration
    if model_id == "vocoder":
        predicted = model(batch["target_mels"].transpose(1, 2))
        return model.waveform_loss(predicted, batch["target_waveforms"], batch.get("waveform_mask"))
    if model_id == "3d":
        return model.diffusion_loss(batch["points"], batch["token_ids"])
    if model_id == "research":
        # Datasets are right-padded with id 0 up to max_length; without a mask the encoders
        # mean-pool over hundreds of padding positions and cannot learn (loss stays at chance).
        def _crop(ids, mask):
            if mask is None:
                mask = ids != 0
                mask[:, 0] = True
            length = max(1, int(mask.sum(1).max()))
            return ids[:, :length], mask[:, :length]
        q_ids, q_mask = _crop(batch["query_ids"], batch.get("query_mask"))
        p_ids, p_mask = _crop(batch["passage_ids"], batch.get("passage_mask"))
        return model(q_ids, p_ids, q_mask, p_mask)["loss"]
    if model_id == "document":
        output = model(batch["token_ids"], batch["boxes"], batch["layout_ids"], batch.get("attention_mask"))
        return model.multitask_loss(
            output, tag_labels=batch.get("tag_labels"),
            start_positions=batch.get("start_positions"), end_positions=batch.get("end_positions")
        )
    if model_id == "safety":
        output = model(batch["token_ids"], batch.get("attention_mask"))
        loss = model.loss(output, batch["decision_labels"], batch.get("reason_labels"))
        # A harmful item that is not blocked costs more than a false alarm: extra CE on true-BLOCK items.
        block = batch["decision_labels"] == 2
        if block.any():
            loss = loss + 2.0 * torch.nn.functional.cross_entropy(output["decision_logits"][block], batch["decision_labels"][block])
        return loss
    raise ValueError(f"No training objective registered for {model_id}")



def _validate_model_data_compatibility(
    model_id: str, arrays: dict[str, np.ndarray], config: dict[str, Any]
) -> None:
    """Reject config/data shape mismatches before model and optimizer allocation."""
    if model_id == "code":
        ids = arrays["token_ids"]
        if ids.shape[1] - 1 > config["block_size"]:
            raise ValueError("Code token sequence exceeds configured block_size.")
    elif model_id in {"vision", "image"}:
        images, ids = arrays["images"], arrays["token_ids"]
        expected_size = config["image_size"]
        if images.dtype != np.uint8:
            raise ValueError("Image training arrays must use uint8 pixels in [0,255].")
        if images.shape[2:] != (expected_size, expected_size):
            raise ValueError("Image dimensions do not match the model image_size.")
        text_limit = config["max_text_length"] if model_id == "vision" else config["text_length"]
        if ids.shape[1] > text_limit:
            raise ValueError("Image/text conditioning sequence exceeds the configured text limit.")
    elif model_id == "asr":
        features = arrays["features"]
        if features.shape[1] < 4 or features.shape[2] != config["n_mels"]:
            raise ValueError("ASR feature dimensions do not match n_mels or minimum frame requirements.")
        lengths = (arrays["input_lengths"] + 3) // 4
        targets, target_lengths = arrays["targets"], arrays["target_lengths"]
        if np.any(target_lengths > lengths):
            raise ValueError("ASR target length exceeds the encoded acoustic sequence.")
        for row, length in zip(targets, target_lengths):
            valid = row[:int(length)]
            if np.any(valid == config["blank_id"]):
                raise ValueError("ASR CTC targets must not contain the blank token.")
        for index, (row, target_length, input_length) in enumerate(
            zip(targets, target_lengths, arrays["input_lengths"])
        ):
            valid = row[:int(target_length)]
            minimum_frames = int(target_length) + int(np.count_nonzero(valid[1:] == valid[:-1]))
            encoded_frames = int((int(input_length) + 3) // 4)
            if minimum_frames > encoded_frames:
                raise ValueError(f"ASR sample {index} cannot satisfy CTC alignment constraints.")
    elif model_id == "tts":
        if arrays["target_mels"].shape[2] != config["mel_bins"]:
            raise ValueError("TTS mel feature dimension does not match configured mel_bins.")
    elif model_id == "vocoder":
        mels, waveforms = arrays["target_mels"], arrays["target_waveforms"]
        if mels.shape[2] != config["mel_bins"]:
            raise ValueError("Vocoder mel feature dimension does not match configured mel_bins.")
        expected_samples = mels.shape[1] * config["hop_length"]
        if waveforms.shape[1] != expected_samples:
            raise ValueError("Vocoder waveform length must equal padded mel frames times hop_length.")
        mask = arrays["waveform_mask"].astype(bool)
        if np.any(mask.sum(axis=1) < 1):
            raise ValueError("Vocoder waveform_mask must retain at least one sample per record.")
        if np.any(np.diff(mask.astype(np.int8), axis=1) > 0):
            raise ValueError("Vocoder waveform_mask must be a contiguous valid prefix.")
    elif model_id == "3d":
        if arrays["points"].shape[1:] != (config["points"], 3):
            raise ValueError("3D point-cloud shape does not match configured points.")
    elif model_id == "research":
        if max(arrays["query_ids"].shape[1], arrays["passage_ids"].shape[1]) > config["max_length"]:
            raise ValueError("Research sequence exceeds configured max_length.")
    elif model_id == "document":
        ids, layouts, tags = arrays["token_ids"], arrays["layout_ids"], arrays["tag_labels"]
        if ids.shape[1] > config["max_length"]:
            raise ValueError("Document sequence exceeds configured max_length.")
        if np.any(layouts < 0) or np.any(layouts >= config["layout_vocab_size"]):
            raise ValueError("Document layout IDs are outside the configured vocabulary.")
        if np.any((tags < -100) | (tags >= config["tag_classes"])):
            raise ValueError("Document tag labels are outside the configured classes.")
    elif model_id == "safety":
        if arrays["token_ids"].shape[1] > config["max_length"]:
            raise ValueError("SAFE sequence exceeds configured max_length.")
        if arrays["reason_labels"].shape[1] != config["reason_classes"]:
            raise ValueError("SAFE reason label width does not match reason_classes.")



def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _capture_rng_state() -> dict[str, Any]:
    py = random.getstate()
    np_state = np.random.get_state()
    state = {
        "python": {"version": int(py[0]), "state": list(py[1]), "gauss": py[2]},
        "numpy": {
            "algorithm": str(np_state[0]), "keys": np_state[1].tolist(),
            "position": int(np_state[2]), "has_gauss": int(np_state[3]),
            "cached_gaussian": float(np_state[4]),
        },
        "torch": torch.get_rng_state(),
    }
    if torch.cuda.is_available():
        state["cuda"] = torch.cuda.get_rng_state_all()
    return state


def _restore_rng_state(state: dict[str, Any]) -> None:
    py = state["python"]
    random.setstate((int(py["version"]), tuple(int(x) for x in py["state"]), py["gauss"]))
    ns = state["numpy"]
    np.random.set_state((
        str(ns["algorithm"]), np.asarray(ns["keys"], dtype=np.uint32),
        int(ns["position"]), int(ns["has_gauss"]), float(ns["cached_gaussian"]),
    ))
    torch.set_rng_state(state["torch"].cpu())
    if torch.cuda.is_available() and "cuda" in state:
        torch.cuda.set_rng_state_all([item.cpu() for item in state["cuda"]])


def _save_checkpoint(path: Path, payload: dict[str, Any]) -> str:
    """Atomically save a checkpoint and retain the previous verified generation."""
    if (
        not isinstance(payload, dict)
        or payload.get("format") != "aethrion-specialist-checkpoint-v2"
        or not isinstance(payload.get("training_config"), dict)
        or not payload["training_config"]
    ):
        raise ValueError("Specialist checkpoint v2 requires a non-empty training_config object.")
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = Path(str(path) + ".tmp")
    checksum_path = Path(str(path) + ".sha256")
    checksum_tmp = Path(str(checksum_path) + ".tmp")
    previous = Path(str(path) + ".previous")
    previous_checksum = Path(str(previous) + ".sha256")
    previous_tmp = Path(str(previous) + ".tmp")
    previous_checksum_tmp = Path(str(previous_checksum) + ".tmp")
    try:
        torch.save(payload, tmp)
        with tmp.open("rb+") as handle:
            handle.flush()
            os.fsync(handle.fileno())
        digest = _sha256(tmp)
        _write_text_fsync(checksum_tmp, digest + "\n", "ascii")
        if path.is_file() and checksum_path.is_file():
            expected = checksum_path.read_text(encoding="ascii").strip().split()
            if expected and len(expected[0]) == 64 and _sha256(path) == expected[0].lower():
                try:
                    existing = torch.load(path, map_location="cpu", weights_only=True)
                    if (
                        not isinstance(existing, dict)
                        or existing.get("format") != "aethrion-specialist-checkpoint-v2"
                        or not isinstance(existing.get("training_config"), dict)
                        or type(existing.get("step")) is not int
                        or existing["step"] < 0
                    ):
                        raise ValueError("Existing specialist checkpoint structure is invalid.")
                    _validate_specialist_rng_state(existing.get("rng_state"))
                    for key in ("dataset_sha256", "tokenizer_sha256", "manifest_sha256"):
                        value = existing.get(key)
                        if not isinstance(value, str) or len(value) != 64:
                            raise ValueError(f"Existing specialist checkpoint {key} is invalid.")
                except Exception:
                    # Never promote a checksum-valid but semantically invalid generation.
                    pass
                else:
                    shutil.copy2(path, previous_tmp)
                    shutil.copy2(checksum_path, previous_checksum_tmp)
                    _fsync_file(previous_tmp)
                    _fsync_file(previous_checksum_tmp)
                    os.replace(previous_tmp, previous)
                    os.replace(previous_checksum_tmp, previous_checksum)
                    # Persist the complete backup pair before replacing the live pair.
                    _fsync_directory(path.parent)
        os.replace(tmp, path)
        os.replace(checksum_tmp, checksum_path)
        # If a crash splits these two renames, the durable previous pair survives.
        _fsync_directory(path.parent)
        return digest
    finally:
        for candidate in (tmp, checksum_tmp, previous_tmp, previous_checksum_tmp):
            candidate.unlink(missing_ok=True)


def _resume_training_config(config: dict[str, Any]) -> dict[str, Any]:
    """Capture the training settings that must remain stable across a resumed run."""
    return {
        "seed": int(config["seed"]),
        "batch_size": int(config["batch_size"]),
        "learning_rate": float(config["learning_rate"]),
        "weight_decay": float(config["weight_decay"]),
        "grad_clip": float(config["grad_clip"]),
        "eval_interval": int(config["eval_interval"]),
        "save_interval": int(config["save_interval"]),
        "max_steps": int(config["max_steps"]),
    }


def _validate_specialist_rng_state(state: Any) -> None:
    """Validate every RNG component before treating a checkpoint generation as recoverable."""
    if not isinstance(state, dict) or not {"python", "numpy", "torch"} <= set(state):
        raise ValueError("Specialist checkpoint RNG state is incomplete.")
    py = state["python"]
    if not isinstance(py, dict) or not {"version", "state", "gauss"} <= set(py):
        raise ValueError("Specialist Python RNG state is invalid.")
    values = py["state"]
    if (
        type(py["version"]) is not int or py["version"] != 3
        or not isinstance(values, list) or len(values) != 625
        or any(type(value) is not int or value < 0 or value > 0xFFFFFFFF for value in values)
        or (py["gauss"] is not None and (type(py["gauss"]) not in (int, float) or not math.isfinite(float(py["gauss"]))))
    ):
        raise ValueError("Specialist Python RNG state is invalid.")
    ns = state["numpy"]
    if not isinstance(ns, dict) or not {"algorithm", "keys", "position", "has_gauss", "cached_gaussian"} <= set(ns):
        raise ValueError("Specialist NumPy RNG state is invalid.")
    if (
        ns["algorithm"] != "MT19937" or not isinstance(ns["keys"], list) or len(ns["keys"]) != 624
        or any(type(value) is not int or value < 0 or value > 0xFFFFFFFF for value in ns["keys"])
        or type(ns["position"]) is not int or not 0 <= ns["position"] <= 624
        or type(ns["has_gauss"]) is not int or ns["has_gauss"] not in (0, 1)
        or type(ns["cached_gaussian"]) not in (int, float)
        or not math.isfinite(float(ns["cached_gaussian"]))
    ):
        raise ValueError("Specialist NumPy RNG state is invalid.")
    torch_state = state["torch"]
    if not isinstance(torch_state, torch.Tensor) or torch_state.dtype != torch.uint8 or torch_state.ndim != 1:
        raise ValueError("Specialist Torch RNG state is invalid.")
    cuda_states = state.get("cuda", [])
    if not isinstance(cuda_states, list) or any(
        not isinstance(item, torch.Tensor) or item.dtype != torch.uint8 or item.ndim != 1
        for item in cuda_states
    ):
        raise ValueError("Specialist CUDA RNG state is invalid.")


def _load_checkpoint(path: Path, device: torch.device) -> dict[str, Any]:
    """Verify and safely load the newest generation, recovering from the previous one."""
    required = {"model_id", "step", "model_config", "model_state", "optimizer_state",
                "dataset_sha256", "tokenizer_sha256", "manifest_sha256", "rng_state",
                "training_config"}

    def load_verified(candidate: Path) -> dict[str, Any]:
        sidecar = Path(str(candidate) + ".sha256")
        if not candidate.is_file() or not sidecar.is_file():
            raise ValueError(f"Checkpoint generation is missing: {candidate}")
        expected = sidecar.read_text(encoding="ascii").strip().split()
        if (
            not expected or len(expected[0]) != 64
            or any(character not in "0123456789abcdefABCDEF" for character in expected[0])
            or _sha256(candidate) != expected[0].lower()
        ):
            raise ValueError(f"Checkpoint integrity verification failed: {candidate}")
        try:
            payload = torch.load(candidate, map_location=device, weights_only=True)
        except Exception as exc:
            raise ValueError(
                "Specialist checkpoint could not be safely deserialized; unsafe pickle objects are rejected."
            ) from exc
        if not isinstance(payload, dict) or payload.get("format") != "aethrion-specialist-checkpoint-v2":
            raise ValueError("Unsupported specialist checkpoint format.")
        if required - set(payload):
            raise ValueError("Specialist checkpoint is missing required resume fields.")
        if not isinstance(payload["training_config"], dict) or not payload["training_config"]:
            raise ValueError("Specialist checkpoint training_config must be a non-empty object.")
        if type(payload.get("step")) is not int or payload["step"] < 0:
            raise ValueError("Specialist checkpoint step is invalid.")
        for key in ("dataset_sha256", "tokenizer_sha256", "manifest_sha256"):
            value = payload[key]
            if not isinstance(value, str) or len(value) != 64 or any(ch not in "0123456789abcdef" for ch in value.lower()):
                raise ValueError(f"Specialist checkpoint {key} is invalid.")
        if not isinstance(payload["model_state"], dict) or not isinstance(payload["optimizer_state"], dict):
            raise ValueError("Specialist checkpoint model or optimizer state is invalid.")
        if not isinstance(payload["model_config"], dict):
            raise ValueError("Specialist checkpoint model configuration is invalid.")
        _validate_specialist_rng_state(payload["rng_state"])
        return payload

    try:
        return load_verified(path)
    except Exception as primary_error:
        previous = Path(str(path) + ".previous")
        try:
            recovered = load_verified(previous)
        except Exception:
            raise primary_error
        import warnings
        warnings.warn(
            f"Latest specialist checkpoint could not be verified and safely loaded; recovering from {previous}.",
            RuntimeWarning,
            stacklevel=2,
        )
        return recovered


def _evaluate(model, model_id, arrays, keys, indices, device, batch_size):
    was_training = model.training
    model.eval()
    losses = []
    with torch.no_grad():
        for start in range(0, len(indices), batch_size):
            batch_ids = indices[start:start + batch_size]
            batch = _to_batch(arrays, keys, batch_ids, device)
            loss = _loss(model, model_id, batch)
            if not torch.isfinite(loss):
                raise FloatingPointError(f"Non-finite {model_id} evaluation loss.")
            losses.append(float(loss.item()))
    model.train(was_training)
    if not losses:
        raise ValueError("Evaluation split is empty.")
    return float(sum(losses) / len(losses))


def train_specialist(
    config: dict[str, Any],
    manifest_path: str | Path,
    *,
    resume: str | Path | None = None,
    session_steps: int | None = None,
    session_id: str | None = None,
    attempt_id: str | None = None,
) -> dict[str, Any]:
    """Train one independent specialist using a licensed, approved local NPZ dataset."""
    global _STOP_REQUESTED
    _STOP_REQUESTED = False
    if session_steps is not None and (type(session_steps) is not int or session_steps < 1):
        raise ValueError("session_steps must be a positive integer when supplied.")
    if not isinstance(config, dict):
        raise TypeError("Training config must be a JSON object.")
    required = {"model_id", "model_config", "output_dir", "seed", "max_steps",
                "batch_size", "learning_rate", "weight_decay", "grad_clip",
                "eval_interval", "save_interval"}
    missing = required - set(config)
    if missing:
        raise ValueError("Missing specialist training keys: " + ", ".join(sorted(missing)))
    for key in ("max_steps", "batch_size", "eval_interval", "save_interval"):
        require_int(config[key], key, minimum=1)
    require_int(config["seed"], "seed", minimum=0, maximum=2**32 - 1)
    require_finite_number(config["learning_rate"], "learning_rate", minimum=0, minimum_inclusive=False)
    require_finite_number(config["weight_decay"], "weight_decay", minimum=0)
    require_finite_number(config["grad_clip"], "grad_clip", minimum=0, minimum_inclusive=False)
    model_id = config["model_id"]
    if not isinstance(model_id, str) or not model_id.strip():
        raise ValueError("model_id must be a non-empty string.")
    model_config = config.get("model_config")
    if not isinstance(model_config, dict) or not model_config:
        raise ValueError("model_config must be a non-empty object.")
    validate_numeric_tree(model_config)
    if not isinstance(config["output_dir"], str) or not config["output_dir"].strip():
        raise ValueError("output_dir must be a non-empty path string.")
    repository_root = _manifest_repository_root(manifest_path)
    output = _resolve_artifact_path(repository_root, config["output_dir"], "output_dir")
    if resume is not None:
        resume = _resolve_artifact_path(repository_root, resume, "resume checkpoint")
        if not resume.is_file():
            raise ValueError("Resume checkpoint must be an existing repository-local file.")
    elif output.exists() and (not output.is_dir() or any(output.iterdir())):
        raise ValueError(
            "Refusing to overwrite existing specialist training outputs; "
            "use --resume with a verified checkpoint or choose a new output_dir."
        )
    approval = validate_specialist_dataset(manifest_path, require_training_approval=True)
    if approval["model_id"] != model_id:
        raise ValueError("Training config model_id differs from approved dataset manifest.")
    if approval["tokenizer_vocab_size"] is not None:
        model_vocab_size = model_config.get("vocab_size")
        if type(model_vocab_size) is not int or model_vocab_size < approval["tokenizer_vocab_size"]:
            raise ValueError("Model vocab_size must be at least the verified tokenizer vocabulary size.")

    manifest_file = Path(manifest_path).resolve()
    manifest_hash = _sha256(manifest_file)
    with np.load(approval["dataset_path"], allow_pickle=False) as archive:
        arrays = {key: np.array(archive[key], copy=True) for key in archive.files}
    _validate_model_data_compatibility(model_id, arrays, model_config)
    split_names = arrays["split"].astype(str)
    train_idx = np.flatnonzero(split_names == "train")
    val_idx = np.flatnonzero(split_names == "validation")
    test_idx = np.flatnonzero(split_names == "test")
    keys = sorted(set(arrays) - {"sample_id", "group_id", "split"})
    if not len(train_idx) or not len(val_idx) or not len(test_idx):
        raise ValueError("Train, validation and test partitions must all be populated.")

    torch.manual_seed(config["seed"])
    np.random.seed(config["seed"])
    random.seed(config["seed"])
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    model = _build_model(model_id, config["model_config"]).to(device)
    optimizer = torch.optim.AdamW(
        model.parameters(), lr=float(config["learning_rate"]),
        weight_decay=float(config["weight_decay"])
    )
    output.mkdir(parents=True, exist_ok=True)
    checkpoint_path = output / "checkpoint_last.pt"
    start_step = 0
    checkpoint_generation = 0
    if resume is not None:
        state = _load_checkpoint(Path(resume), device)
        if state.get("model_id") != model_id or state.get("dataset_sha256") != approval["dataset_sha256"]:
            raise ValueError("Resume model or approved dataset differs from checkpoint.")
        if state.get("model_config") != config["model_config"]:
            raise ValueError("Resume model configuration differs from checkpoint.")
        if state.get("tokenizer_sha256") != approval["tokenizer_sha256"]:
            raise ValueError("Resume tokenizer differs from the verified specialist tokenizer.")
        if state.get("manifest_sha256") != manifest_hash:
            raise ValueError("Specialist source/approval manifest changed; refusing unsafe resume.")
        saved_training_config = state.get("training_config")
        current_training_config = _resume_training_config(config)
        if (
            not isinstance(saved_training_config, dict)
            or set(saved_training_config) != set(current_training_config)
            or any(type(saved_training_config[key]) is not type(value)
                   for key, value in current_training_config.items())
        ):
            raise ValueError("Resume checkpoint is missing or has an invalid training configuration.")
        saved_fixed = {key: value for key, value in saved_training_config.items() if key != "max_steps"}
        current_fixed = {key: value for key, value in current_training_config.items() if key != "max_steps"}
        if saved_fixed != current_fixed:
            raise ValueError("Specialist training settings changed; refusing a non-reproducible resume.")
        if current_training_config["max_steps"] < saved_training_config.get("max_steps", 0):
            raise ValueError("Resume max_steps cannot be lower than the checkpoint training horizon.")
        model.load_state_dict(state["model_state"])
        optimizer.load_state_dict(state["optimizer_state"])
        _restore_rng_state(state["rng_state"])
        checkpoint_generation = state.get("checkpoint_generation", 0)
        if type(checkpoint_generation) is not int or checkpoint_generation < 0:
            raise ValueError("Resume checkpoint generation is invalid.")
        checkpoint_step = state.get("step")
        if type(checkpoint_step) is not int or checkpoint_step < 0:
            raise ValueError("Resume checkpoint step is invalid.")
        start_step = checkpoint_step + 1
        if start_step >= config["max_steps"]:
            raise ValueError("max_steps must be greater than the verified resume checkpoint step.")

    metrics_path = output / "metrics.jsonl"
    if resume is not None:
        discarded = reconcile_metrics_jsonl(metrics_path, checkpoint_step)
        if discarded:
            print(f"Recovery discarded {discarded} uncommitted or invalid metrics row(s).", flush=True)
    started = time.perf_counter()
    last_validation = None
    model.train()
    for step in range(start_step, config["max_steps"]):
        indices = torch.randint(len(train_idx), (config["batch_size"],))
        batch_indices = torch.as_tensor(train_idx, dtype=torch.long)[indices]
        batch = _to_batch(arrays, keys, batch_indices, device)
        optimizer.zero_grad(set_to_none=True)
        loss = _loss(model, model_id, batch)
        if not torch.isfinite(loss):
            raise FloatingPointError(f"Non-finite {model_id} training loss at step {step}.")
        loss.backward()
        grad_norm = torch.nn.utils.clip_grad_norm_(
            model.parameters(), float(config["grad_clip"]), error_if_nonfinite=True
        )
        if not torch.isfinite(grad_norm).item():
            raise FloatingPointError(f"Non-finite {model_id} gradient norm at step {step}.")
        optimizer.step()
        session_limit_reached = (
            session_steps is not None
            and (step - start_step + 1) >= session_steps
            and step < config["max_steps"] - 1
        )
        pause_requested = _STOP_REQUESTED or session_limit_reached
        if _STOP_REQUESTED:
            # Log outside the signal handler, after the current training step.
            print("Stop requested; checkpointing after the current step.", flush=True)

        if step % config["eval_interval"] == 0 or step == config["max_steps"] - 1 or pause_requested:
            last_validation = _evaluate(
                model, model_id, arrays, keys, val_idx, device, config["batch_size"]
            )
            record = {
                "model_id": model_id, "step": step, "train_loss": float(loss.item()),
                "validation_loss": last_validation, "seconds": time.perf_counter() - started,
                "dataset_sha256": approval["dataset_sha256"],
            }
            with metrics_path.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(record, ensure_ascii=False) + "\n")
                handle.flush()
                os.fsync(handle.fileno())
            print(json.dumps(record, ensure_ascii=False), flush=True)

        if step % config["save_interval"] == 0 or step == config["max_steps"] - 1 or pause_requested:
            checkpoint_generation += 1
            checkpoint_hash = _save_checkpoint(checkpoint_path, {
                "format": "aethrion-specialist-checkpoint-v2",
                "model_id": model_id, "step": step,
                "checkpoint_generation": checkpoint_generation,
                "session_id": session_id, "attempt_id": attempt_id,
                "model_config": config["model_config"],
                "training_config": _resume_training_config(config),
                "model_state": model.state_dict(),
                "optimizer_state": optimizer.state_dict(),
                "dataset_sha256": approval["dataset_sha256"],
                "tokenizer_sha256": approval["tokenizer_sha256"],
                "manifest_sha256": manifest_hash,
                "rng_state": _capture_rng_state(),
            })
            write_json_atomic({
                "status": "training_in_progress_not_released",
                "release_status": "NOT_RELEASED",
                "model_id": model_id, "step": step,
                "session_id": session_id, "attempt_id": attempt_id,
                "checkpoint_generation": checkpoint_generation,
                "report_created_at_ns": time.time_ns(),
                "dataset_sha256": approval["dataset_sha256"],
                "tokenizer_sha256": approval["tokenizer_sha256"],
                "manifest_sha256": manifest_hash,
                "checkpoint_sha256": checkpoint_hash,
                "validation_loss": last_validation,
                "note": "Training alone does not authorize registry status=trained; run independent quality and safety evaluation."
            }, output / "training_report.json")

        if pause_requested and step < config["max_steps"] - 1:
            interrupted_report = {
                "status": "training_interrupted_not_released",
                "release_status": "NOT_RELEASED",
                "model_id": model_id,
                "session_id": session_id, "attempt_id": attempt_id,
                "checkpoint_generation": checkpoint_generation,
                "report_created_at_ns": time.time_ns(),
                "steps": step + 1,
                "dataset_sha256": approval["dataset_sha256"],
                "tokenizer_sha256": approval["tokenizer_sha256"],
                "manifest_sha256": manifest_hash,
                "checkpoint_sha256": checkpoint_hash,
                "validation_loss": last_validation,
                "sample_counts": approval["split_counts"],
                "device": str(device),
                "note": "Training was safely paused after a verified checkpoint; resume with the same dataset and model configuration."
            }
            write_json_atomic(interrupted_report, output / "training_report.json")
            return interrupted_report

    test_loss = _evaluate(model, model_id, arrays, keys, test_idx, device, config["batch_size"])
    report = {
        "status": "training_complete_not_released",
        "release_status": "NOT_RELEASED",
        "model_id": model_id,
        "session_id": session_id, "attempt_id": attempt_id,
        "checkpoint_generation": checkpoint_generation,
        "report_created_at_ns": time.time_ns(),
        "steps": config["max_steps"],
        "dataset_sha256": approval["dataset_sha256"],
        "tokenizer_sha256": approval["tokenizer_sha256"],
        "manifest_sha256": manifest_hash,
        "checkpoint_sha256": _sha256(checkpoint_path),
        "validation_loss": last_validation,
        "held_out_test_loss": test_loss,
        "sample_counts": approval["split_counts"],
        "provenance_group_count": approval["group_count"],
        "device": str(device),
        "note": "Independent benchmark, calibration, safety review and release approval remain required."
    }
    write_json_atomic(report, output / "training_report.json")
    return report


def main():
    parser = argparse.ArgumentParser(description="Train one AETHRION specialist model from scratch.")
    parser.add_argument("--config", required=True, help="JSON model and optimizer configuration.")
    parser.add_argument("--manifest", required=True, help="Approved specialist dataset manifest.")
    parser.add_argument("--resume", default=None, help="Optional SHA-256 verified checkpoint.")
    parser.add_argument(
        "--session-steps",
        type=int,
        default=None,
        help="Pause safely after this many optimizer steps; resume with the same config.",
    )
    parser.add_argument("--session-id", default=None)
    parser.add_argument("--attempt-id", default=None)
    args = parser.parse_args()
    config = json.loads(Path(args.config).read_text(encoding="utf-8"))
    global _STOP_REQUESTED
    _STOP_REQUESTED = False
    previous_handlers = {}
    for stop_signal in (signal.SIGINT, signal.SIGTERM):
        previous_handlers[stop_signal] = signal.signal(stop_signal, _request_stop)
    try:
        report = train_specialist(
            config, args.manifest, resume=args.resume,
            session_steps=args.session_steps,
            session_id=args.session_id, attempt_id=args.attempt_id,
        )
    finally:
        for stop_signal, previous_handler in previous_handlers.items():
            signal.signal(stop_signal, previous_handler)
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
