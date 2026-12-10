"""AETHRION API with explicit local and specialist capability routing."""
from __future__ import annotations
import os
import base64
import hmac
import json
import tempfile
import math
import uuid
from pathlib import Path
from typing import Any
from aethrion.routing import Capability,CapabilityRequest,CapabilityRouter,CapabilityUnavailable
from aethrion.orchestrator import AssistantOrchestrator, AssistantInputRequired, classify_intent
from aethrion.native_registry import NativeModelRegistry,NativeModelUnavailable,NativeModelError
from aethrion.native_runtime import NativeModelRuntime
from aethrion.workspace_agent import ProjectWorkspaceAgent, WorkspaceError, read_project_zip
from aethrion.document_tools import create_document,extract_document_text,DocumentError
from aethrion.security import require_api_token
from aethrion.connect import ConnectStore, ConnectorPrincipal, Operation
from aethrion.connect.identity import ConnectIdentityStore
from aethrion.connect.oauth import OAuthManager, OAuthError
from aethrion.connect.runtime import build_connect_service
from aethrion.connect.imap_smtp import IMAPSMTPAdapter
from aethrion.email_agent import EmailAgent, AETHRIONModelUnavailable
from aethrion.connect.contracts import (
    ConnectorAlreadyProcessing, ConnectorCredentialExpired, ConnectorCredentialMissing,
    ConnectorError, ConnectorPermissionDenied, ConnectorRateLimited, ConnectorRequest, Operation,
)
from aethrion import openai_compat
from fastapi.responses import JSONResponse
from aethrion.visual_safety import require_visual_output_allow, VisualSafetyError
from fastapi import UploadFile,File,Form,Response,Depends,Header,Query
try:
    from fastapi import FastAPI,HTTPException
    from pydantic import BaseModel,Field,SecretStr
except ImportError as exc: raise RuntimeError("Install API extras: pip install -e '.[api]'") from exc

class DispatchRequest(BaseModel):
    capability:str
    prompt:str=Field(min_length=1,max_length=12000)
    options:dict[str,Any]=Field(default_factory=dict)


class AssistantRequest(BaseModel):
    """Automatic-routing request; callers do not have to choose a capability."""
    prompt:str=Field(min_length=1,max_length=12000)
    options:dict[str,Any]=Field(default_factory=dict)


class FileRequest(BaseModel):
    filename:str=Field(min_length=1,max_length=255)
    content_base64:str=Field(min_length=1,max_length=12_000_000)
    question:str=Field(default="Summarize and analyze this file.",max_length=2000)


def _require_safety_allow(runtime: Any, text: str) -> dict[str, Any]:
    """Fail closed unless the independently released SAFE model returns ALLOW."""
    if not isinstance(text, str) or not text.strip():
        raise CapabilityUnavailable("AETHRION-SAFE received no reviewable text; request stopped.")
    try:
        if runtime.registry.status(Capability.SAFETY.value) != "ready":
            raise CapabilityUnavailable("AETHRION-SAFE is not trained and released; request stopped.")
        verdict = runtime.classify_safety(text)
    except CapabilityUnavailable:
        raise
    except Exception as exc:
        raise CapabilityUnavailable("AETHRION-SAFE inference failed; request stopped.") from exc
    decision = verdict.get("decision") if isinstance(verdict, dict) else None
    confidence = verdict.get("confidence") if isinstance(verdict, dict) else None
    if (
        decision != "ALLOW"
        or not isinstance(confidence, (int, float))
        or not math.isfinite(float(confidence))
        or not 0.65 <= float(confidence) <= 1.0
    ):
        label = decision if decision in {"REVIEW", "BLOCK"} else "UNKNOWN"
        raise CapabilityUnavailable(
            f"AETHRION-SAFE returned {label} or an untrusted confidence score; request stopped."
        )
    return verdict



def _require_safety_allow_http(runtime: Any, text: str) -> dict[str, Any]:
    """Translate a fail-closed SAFE verdict into a protected API response."""
    try:
        return _require_safety_allow(runtime, text)
    except CapabilityUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


def _visual_input_verifier_ready(runtime: Any) -> bool:
    status = getattr(runtime, "visual_input_safety_status", None)
    review = getattr(runtime, "review_visual_input", None)
    if not callable(status) or not callable(review):
        return False
    try:
        return status() == "ready"
    except Exception:
        return False


def _require_visual_input_allow(runtime: Any, path: str | Path) -> dict[str, Any]:
    """Require a separately released semantic verifier for uploaded image content."""
    artifact = Path(path)
    if not artifact.is_file() or artifact.is_symlink():
        raise CapabilityUnavailable("VISION input must be a regular, non-symlink file.")
    if artifact.stat().st_size < 1 or artifact.stat().st_size > 20 * 1024 * 1024:
        raise CapabilityUnavailable("VISION input exceeds the 20 MiB safety bound.")
    if not _visual_input_verifier_ready(runtime):
        raise CapabilityUnavailable("AETHRION visual-input safety verifier is not trained and released.")
    try:
        from PIL import Image
        with Image.open(artifact) as image:
            if image.format not in {"PNG", "JPEG", "WEBP"}:
                raise CapabilityUnavailable("Unsupported VISION input image format.")
            image_format = image.format
            width, height = image.size
            if not (1 <= width <= 4096 and 1 <= height <= 4096 and width * height <= 16_000_000):
                raise CapabilityUnavailable("VISION input dimensions exceed safety bounds.")
            image.verify()
        verdict = runtime.review_visual_input(
            str(artifact), {"format": image_format, "width": width, "height": height}
        )
    except CapabilityUnavailable:
        raise
    except Exception as exc:
        raise CapabilityUnavailable("VISION input integrity or semantic safety review failed.") from exc
    confidence = verdict.get("confidence") if isinstance(verdict, dict) else None
    if (
        not isinstance(verdict, dict)
        or verdict.get("decision") != "ALLOW"
        or not isinstance(confidence, (int, float))
        or not math.isfinite(float(confidence))
        or not 0.90 <= float(confidence) <= 1.0
    ):
        raise CapabilityUnavailable("VISION input was not approved by the local visual safety verifier.")
    return verdict



def _require_safety_allow_chunks(
    runtime: Any,
    text: str,
    *,
    chunk_chars: int = 400,
    chunk_overlap: int = 128,
) -> list[dict[str, Any]]:
    """Screen bounded, overlapping segments to reduce boundary-based safety bypasses."""
    if (
        not isinstance(text, str)
        or not text.strip()
        or type(chunk_chars) is not int
        or not 1 <= chunk_chars <= 4096
        or type(chunk_overlap) is not int
        or not 0 <= chunk_overlap < chunk_chars
    ):
        raise CapabilityUnavailable("AETHRION-SAFE received invalid or unreviewable text; request stopped.")
    verdicts = []
    step = chunk_chars - chunk_overlap
    for offset in range(0, len(text), step):
        segment = text[offset:offset + chunk_chars]
        if segment.strip():
            verdicts.append(_require_safety_allow(runtime, segment))
    return verdicts


def _require_safety_allow_chunks_http(
    runtime: Any,
    text: str,
    *,
    chunk_chars: int = 400,
    chunk_overlap: int = 128,
) -> list[dict[str, Any]]:
    try:
        return _require_safety_allow_chunks(
            runtime, text, chunk_chars=chunk_chars, chunk_overlap=chunk_overlap
        )
    except CapabilityUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


def _text_for_safety(result: Any) -> str:
    """Extract user-visible textual output for a second safety pass."""
    if not isinstance(result, dict):
        return ""
    pieces = []
    for key in ("text", "extractive_span", "answer"):
        value = result.get(key)
        if isinstance(value, str) and value.strip():
            pieces.append(value)
    rows = result.get("results")
    if isinstance(rows, list):
        for row in rows:
            if isinstance(row, dict):
                for key in ("text", "passage", "snippet", "content", "excerpt", "title", "description"):
                    value = row.get(key)
                    if isinstance(value, str) and value.strip():
                        pieces.append(value)
    return "\n".join(pieces)


def get_native_model_statuses(manifest: str | Path | None = None) -> dict[str, str]:
    """Report verified per-model release status without loading model weights."""
    selected = Path(manifest or os.environ.get("AETHRION_MODEL_MANIFEST", "models/manifest.json"))
    registry = NativeModelRegistry(Path.cwd(), selected)
    return {name: registry.status(name) for name in sorted(registry.capabilities())}


def build_router(*, allow_remote_providers: bool = False, allow_local_model: bool = True)->tuple[CapabilityRouter,dict[str,Any]]:
    """Build a native-only router from independently trained and verified local model releases."""
    if allow_remote_providers:
        raise ValueError("AETHRION native-only policy forbids external model and search APIs.")
    router=CapabilityRouter()
    providers={}
    if not allow_local_model:
        return router,providers
    manifest=Path(os.environ.get("AETHRION_MODEL_MANIFEST","models/manifest.json"))
    try:
        runtime=NativeModelRuntime(Path.cwd(),manifest)
    except NativeModelError as exc:
        providers["runtime_error"]=type(exc).__name__
        return router,providers
    providers["runtime"]=runtime
    # The retrieval and layout/OCR adapters are not registered until their own
    # local index and document preprocessing pipelines have passed release tests.
    supported = (
        Capability.CHAT, Capability.CODE, Capability.VISION, Capability.IMAGE,
        Capability.ASR, Capability.TTS, Capability.VOCODER, Capability.THREE_D, Capability.RESEARCH,
        Capability.DOCUMENT, Capability.SAFETY,
    )
    safety_ready = runtime.registry.status(Capability.SAFETY.value) == "ready"
    # Text SAFE can review prompts and text results, but cannot inspect image/3D
    # artifacts. Never expose file-producing visual models until an independent
    # local visual-output safety verifier is implemented and release-gated.
    visual_output_capabilities = {Capability.IMAGE, Capability.THREE_D}
    for capability in supported:
        if capability in visual_output_capabilities:
            continue
        if capability == Capability.VISION and (
            not _visual_input_verifier_ready(runtime)
        ):
            continue
        if runtime.registry.status(capability.value) != "ready":
            continue
        if capability == Capability.TTS and (
            runtime.registry.status("vocoder") != "ready"
            or runtime.registry.status(Capability.ASR.value) != "ready"
        ):
            continue
        if capability == Capability.VOCODER and (
            runtime.registry.status(Capability.ASR.value) != "ready"
        ):
            continue
        if capability == Capability.RESEARCH:
            try:
                runtime.validate_research_index()
            except Exception:
                # Missing, stale, malformed or unreadable local indexes fail closed.
                continue
        # No capability except the SAFE classifier is exposed until SAFE itself
        # has a verified local release.
        if capability != Capability.SAFETY and not safety_ready:
            continue
        def handler(request: CapabilityRequest, selected=capability.value):
            if selected not in {Capability.SAFETY.value, Capability.VOCODER.value}:
                _require_safety_allow_chunks(runtime, request.prompt)
            if selected == Capability.VISION.value:
                _require_visual_input_allow(runtime, request.options.get("image_path", ""))
            if selected == Capability.DOCUMENT.value:
                document_path = request.options.get("document_path")
                if isinstance(document_path, str) and document_path:
                    _require_safety_allow_chunks(runtime, extract_document_text(document_path))
            result = runtime.handle(selected, request)
            if selected in {Capability.TTS.value, Capability.VOCODER.value}:
                audio_path = result.get("audio_path") if isinstance(result, dict) else None
                try:
                    if not isinstance(audio_path, str) or not audio_path:
                        raise CapabilityUnavailable("TTS returned no verifiable audio file.")
                    spoken_text = runtime.transcribe_wav(audio_path)
                    if not isinstance(spoken_text, str) or not spoken_text.strip():
                        raise CapabilityUnavailable("Generated speech could not be transcribed for safety review.")
                    _require_safety_allow_chunks(runtime, spoken_text)
                    if selected == Capability.VOCODER.value and isinstance(result, dict):
                        result["transcript_for_safety"] = spoken_text
                except Exception:
                    if isinstance(audio_path, str):
                        Path(audio_path).unlink(missing_ok=True)
                    raise
            if selected != Capability.SAFETY.value:
                output_text = _text_for_safety(result)
                if output_text:
                    _require_safety_allow_chunks(runtime, output_text)
            return result
        router.register(capability,runtime.registry.resolve(capability.value).architecture,handler)
    return router,providers

app=FastAPI(title="AETHRION-LLM API",version="0.4.0")
_api_or_space_auth_configured = bool(os.environ.get("AETHRION_API_TOKEN")) or (
    bool(os.environ.get("AETHRION_SPACE_USERNAME")) and bool(os.environ.get("AETHRION_SPACE_PASSWORD"))
)
router,providers=build_router(allow_local_model=_api_or_space_auth_configured)

@app.get("/health")
def health(): return {"status":"ok","service":"AETHRION-LLM","version":app.version}

@app.get("/capabilities", dependencies=[Depends(require_api_token)])
def capabilities():
    available=router.available(); all_names=[c.value for c in Capability]
    try:
        model_status = get_native_model_statuses()
    except Exception as exc:
        model_status = {"registry": f"error:{type(exc).__name__}"}
    return {"available":available,"unavailable":[n for n in all_names if n not in available],
            "model_status":model_status,"execution_policy":"local_only","credentials_exposed":False,
            "assistant_entrypoint":"/assistant","default_model":"chat",
            "routing_mode":"deterministic_high_precision_with_chat_fallback",
            "internal_dependencies":{"tts":["vocoder","asr"],"specialist_text_io":["safety"]}}

@app.post("/assistant", dependencies=[Depends(require_api_token)])
def assistant(request: AssistantRequest):
    """Main text entry point: delegate clear tasks, otherwise use native CHAT."""
    # Never accept caller-controlled server paths through this general text route.
    forbidden = {"image_path", "audio_path", "document_path", "file_path"}
    if forbidden.intersection(request.options):
        raise HTTPException(status_code=400, detail="Use the dedicated bounded upload endpoint for file inputs.")
    allowed_options = {"max_new_tokens", "temperature", "top_k", "top_p", "capability"}
    unknown = set(request.options) - allowed_options
    if unknown:
        raise HTTPException(status_code=400, detail="Unsupported assistant options: " + ", ".join(sorted(unknown)))
    try:
        result = AssistantOrchestrator(router).dispatch(request.prompt, request.options)
        return {
            "capability": result.capability.value,
            "delegated": result.delegated,
            "reason": result.reason,
            "provider": result.provider,
            "result": result.output,
        }
    except AssistantInputRequired as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except (ValueError, TypeError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except CapabilityUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Assistant orchestration failed: {type(exc).__name__}") from exc


def _validate_upload_payload(suffix: str, raw: bytes) -> None:
    """Reject filename-only modality spoofing before a specialist reads bytes."""
    if not raw:
        raise HTTPException(status_code=400, detail="Uploaded file is empty.")
    signatures = {
        ".png": raw.startswith(b"\x89PNG\r\n\x1a\n"),
        ".jpg": raw.startswith(b"\xff\xd8\xff"),
        ".jpeg": raw.startswith(b"\xff\xd8\xff"),
        ".webp": len(raw) >= 12 and raw[:4] == b"RIFF" and raw[8:12] == b"WEBP",
        ".wav": len(raw) >= 12 and raw[:4] == b"RIFF" and raw[8:12] == b"WAVE",
        ".pdf": raw.startswith(b"%PDF-"),
        ".docx": raw.startswith(b"PK\x03\x04"),
    }
    if suffix in signatures:
        if not signatures[suffix]:
            raise HTTPException(status_code=400, detail="File content does not match its declared extension.")
        return
    if suffix in {".txt", ".md", ".json", ".csv", ".log"}:
        try:
            decoded = raw.decode("utf-8-sig")
            if suffix == ".json":
                import json
                json.loads(decoded)
        except (UnicodeDecodeError, ValueError) as exc:
            raise HTTPException(status_code=400, detail="Text upload is not valid UTF-8 or JSON.") from exc
        return
    raise HTTPException(status_code=400, detail="Unsupported uploaded file type.")


@app.post("/assistant/upload", dependencies=[Depends(require_api_token)])
async def assistant_upload(
    file: UploadFile = File(...),
    prompt: str = Form(..., min_length=1, max_length=12000),
    capability: str | None = Form(default=None),
):
    """Route one bounded uploaded file through CHAT's specialist intent path."""
    path = None
    try:
        try:
            selected = classify_intent(
                prompt,
                {"capability": capability} if capability else None,
            ).capability
        except (ValueError, TypeError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        file_contracts = {
            Capability.VISION: ({".png", ".jpg", ".jpeg", ".webp"}, 20 * 1024 * 1024, "image_path"),
            Capability.ASR: ({".wav"}, 25 * 1024 * 1024, "audio_path"),
            Capability.DOCUMENT: (
                {".pdf", ".docx", ".txt", ".md", ".json", ".csv", ".log"},
                8 * 1024 * 1024,
                "document_path",
            ),
        }
        contract = file_contracts.get(selected)
        if contract is None:
            raise HTTPException(
                status_code=400,
                detail="Uploaded files are supported only for VISION, ASR or DOCUMENT tasks.",
            )
        allowed_suffixes, max_bytes, option_key = contract
        suffix = Path(file.filename or "").suffix.lower()
        if suffix not in allowed_suffixes:
            raise HTTPException(status_code=400, detail=f"Unsupported file type for {selected.value}.")
        raw = await file.read(max_bytes + 1)
        if len(raw) > max_bytes:
            raise HTTPException(status_code=413, detail=f"Uploaded file exceeds {max_bytes // (1024 * 1024)} MiB.")
        _validate_upload_payload(suffix, raw)

        with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as handle:
            handle.write(raw)
            path = Path(handle.name)
        result = AssistantOrchestrator(router).dispatch(
            prompt,
            {"capability": selected.value, option_key: str(path)},
        )
        return {
            "capability": result.capability.value,
            "delegated": result.delegated,
            "reason": result.reason,
            "provider": result.provider,
            "result": result.output,
        }
    except AssistantInputRequired as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except CapabilityUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except (ValueError, TypeError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    finally:
        await file.close()
        if path is not None:
            path.unlink(missing_ok=True)


@app.get("/v1/models", dependencies=[Depends(require_api_token)])
def v1_models():
    try:
        statuses = get_native_model_statuses()
    except Exception:
        statuses = {}
    return openai_compat.list_models(router.available(), statuses)

@app.post("/v1/chat/completions", dependencies=[Depends(require_api_token)])
def v1_chat_completions(request: dict[str, Any]):
    try:
        capability, prompt, options = openai_compat.parse_chat_request(request)
    except openai_compat.ContractError as exc:
        status = 404 if exc.code == "model_not_found" else 400
        return JSONResponse(openai_compat.error_body(str(exc), exc.code), status_code=status)
    model = request["model"]
    try:
        result = router.dispatch(capability, CapabilityRequest(prompt, options))
        text = _text_for_safety(result.output)
        return openai_compat.build_chat_response(model, text, prompt)
    except CapabilityUnavailable:
        return JSONResponse(openai_compat.error_body(
            f"Model '{model}' is not trained/released yet.", "model_not_trained", "service_unavailable"), status_code=503)
    except openai_compat.ContractError as exc:
        return JSONResponse(openai_compat.error_body(str(exc), exc.code, "api_error"), status_code=502)
    except (ValueError, TypeError) as exc:
        return JSONResponse(openai_compat.error_body(str(exc), "invalid_request_error"), status_code=400)
    except Exception as exc:
        return JSONResponse(openai_compat.error_body(
            f"Native model operation failed: {type(exc).__name__}", "model_error", "api_error"), status_code=500)

@app.post("/dispatch", dependencies=[Depends(require_api_token)])
def dispatch(request:DispatchRequest):
    # File-bearing operations must use bounded upload endpoints. Never accept a
    # caller-controlled server filesystem path through arbitrary JSON options.
    if request.capability in {"document", "vision", "asr", "image", "3d", "tts", "vocoder"}:
        raise HTTPException(
            status_code=400,
            detail="Use the dedicated, bounded upload/output endpoint for this file-producing capability.",
        )
    try:
        result=router.dispatch(request.capability,CapabilityRequest(request.prompt,request.options))
        return {"capability":result.capability.value,"provider":result.provider,"result":result.output}
    except (ValueError,TypeError) as exc: raise HTTPException(status_code=400,detail=str(exc)) from exc
    except CapabilityUnavailable as exc: raise HTTPException(status_code=503,detail=str(exc)) from exc
    except Exception as exc: raise HTTPException(status_code=500,detail=f"Native capability operation failed: {type(exc).__name__}") from exc

@app.post("/files/analyze", dependencies=[Depends(require_api_token)])
def analyze_file(request:FileRequest):
    runtime=providers.get("runtime")
    if runtime is None or Capability.DOCUMENT.value not in router.available():
        raise HTTPException(status_code=503,detail="AETHRION-DOC is not trained and released.")
    _require_safety_allow_chunks_http(runtime, request.question)
    try:
        raw=base64.b64decode(request.content_base64,validate=True)
    except (ValueError,TypeError) as exc:
        raise HTTPException(status_code=400,detail="Invalid base64 document content.") from exc
    if not raw or len(raw)>8*1024*1024:
        raise HTTPException(status_code=413,detail="Document must be between 1 byte and 8 MiB.")
    with tempfile.NamedTemporaryFile(suffix=Path(request.filename).suffix.lower()) as handle:
        handle.write(raw); handle.flush()
        try:
            source_text = extract_document_text(handle.name)
            _require_safety_allow_chunks_http(runtime, source_text)
            result=runtime.analyze_document(handle.name)
            _require_safety_allow_chunks_http(runtime, str(result.get("text", "")))
        except CapabilityUnavailable:
            raise HTTPException(status_code=503,detail="AETHRION-SAFE did not allow this document output.")
        except HTTPException:
            raise
        except Exception as exc:
            raise HTTPException(status_code=422,detail=f"Native document analysis failed: {type(exc).__name__}") from exc
    result["question"]=request.question
    return {"capability":"document","result":result}

@app.post("/image/generate", dependencies=[Depends(require_api_token)])
def generate_image(request:dict[str,Any]):
    runtime=providers.get("runtime")
    if runtime is None or runtime.registry.status(Capability.IMAGE.value) != "ready":
        raise HTTPException(status_code=503,detail="AETHRION-IMAGE is not trained and released.")
    prompt=request.get("prompt")
    if not isinstance(prompt,str) or not prompt.strip() or len(prompt)>4000:
        raise HTTPException(status_code=400,detail="prompt must contain 1–4000 characters.")
    steps=request.get("inference_steps",30)
    if isinstance(steps,bool) or not isinstance(steps,int):
        raise HTTPException(status_code=400,detail="inference_steps must be an integer.")
    if not 2 <= steps <= 100:
        raise HTTPException(status_code=400,detail="inference_steps must be between 2 and 100.")
    _require_safety_allow_http(runtime,prompt)
    path=None
    try:
        with tempfile.NamedTemporaryFile(suffix=".png",delete=False) as handle:
            path=Path(handle.name)
        runtime.generate_image(prompt,output_path=path,inference_steps=steps)
        require_visual_output_allow(runtime,path,"image")
        return Response(content=path.read_bytes(),media_type="image/png",
                        headers={"Content-Disposition":'attachment; filename="aethrion-image.png"',
                                 "Cache-Control":"no-store"})
    except VisualSafetyError as exc:
        raise HTTPException(status_code=503,detail="AETHRION visual safety verifier blocked or could not approve this image.") from exc
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=422,detail=f"Native image generation failed: {type(exc).__name__}") from exc
    finally:
        if path is not None:
            path.unlink(missing_ok=True)


@app.get("/3d/tasks/{task_id}", dependencies=[Depends(require_api_token)])
def get_3d_task(task_id:str):
    raise HTTPException(status_code=410,detail="Native 3D generation is synchronous. Use POST /3d/generate; no hosted task service is used.")

@app.post("/3d/generate", dependencies=[Depends(require_api_token)])
def generate_3d(request:dict[str,Any]):
    runtime=providers.get("runtime")
    if runtime is None or Capability.THREE_D.value not in router.available():
        raise HTTPException(status_code=503,detail="AETHRION-3D is unavailable until local 3D-output safety screening is implemented and released.")
    prompt=request.get("prompt")
    if not isinstance(prompt,str) or not prompt.strip() or len(prompt)>4000:
        raise HTTPException(status_code=400,detail="prompt must contain 1–4000 characters.")
    _require_safety_allow_http(runtime, prompt)
    path=None
    try:
        steps=request.get("inference_steps",50)
        if isinstance(steps,bool) or not isinstance(steps,int):
            raise HTTPException(status_code=400,detail="inference_steps must be an integer.")
        if not 2 <= steps <= 100:
            raise HTTPException(status_code=400,detail="inference_steps must be between 2 and 100.")
        path=runtime.generate_point_cloud(prompt,inference_steps=steps)
        require_visual_output_allow(runtime,path,"3d")
        return Response(content=path.read_bytes(),media_type="text/plain",
            headers={"Content-Disposition":'attachment; filename="aethrion-point-cloud.obj"',
                     "X-Aethrion-3D-Format":"vertex-only-obj"})
    except VisualSafetyError as exc:
        raise HTTPException(status_code=503,detail="AETHRION visual safety verifier blocked or could not approve this 3D artifact.") from exc
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=422,detail=f"Native point-cloud generation failed: {type(exc).__name__}") from exc
    finally:
        if path is not None: path.unlink(missing_ok=True)

@app.post("/vision/compare", dependencies=[Depends(require_api_token)])
async def vision_compare(file:UploadFile=File(...),text:str=Form(...,max_length=4000)):
    runtime=providers.get("runtime")
    if runtime is None or Capability.VISION.value not in router.available():
        raise HTTPException(status_code=503,detail="AETHRION-VISION is not trained and released.")
    raw=await file.read(20*1024*1024+1)
    if not raw or len(raw)>20*1024*1024:
        raise HTTPException(status_code=413,detail="Image must be between 1 byte and 20 MiB.")
    suffix=Path(file.filename or "image.png").suffix.lower()
    if suffix not in {".png",".jpg",".jpeg",".webp"}:
        raise HTTPException(status_code=400,detail="Supported image formats are PNG, JPG and WebP.")
    _require_safety_allow_chunks_http(runtime, text)
    with tempfile.NamedTemporaryFile(suffix=suffix) as handle:
        handle.write(raw); handle.flush()
        try: score=runtime.image_text_similarity(handle.name,text)
        except Exception as exc: raise HTTPException(status_code=422,detail=f"Native image comparison failed: {type(exc).__name__}") from exc
    return {"capability":"vision","similarity":score,
            "note":"Embedding similarity only; not a natural-language image description."}

@app.post("/audio/transcriptions", dependencies=[Depends(require_api_token)])
async def audio_transcriptions(file:UploadFile=File(...)):
    runtime=providers.get("runtime")
    if runtime is None or Capability.ASR.value not in router.available():
        raise HTTPException(status_code=503,detail="AETHRION-ASR is not trained and released.")
    raw=await file.read(25*1024*1024+1)
    if not raw or len(raw)>25*1024*1024:
        raise HTTPException(status_code=413,detail="Audio must be between 1 byte and 25 MiB.")
    suffix=Path(file.filename or "audio.wav").suffix.lower()
    if suffix!=".wav":
        raise HTTPException(status_code=400,detail="Native ASR currently accepts PCM WAV only.")
    with tempfile.NamedTemporaryFile(suffix=".wav") as handle:
        handle.write(raw); handle.flush()
        try:
            transcript=runtime.transcribe_wav(handle.name)
            _require_safety_allow_chunks_http(runtime, transcript)
        except HTTPException:
            raise
        except CapabilityUnavailable:
            raise HTTPException(status_code=503,detail="AETHRION-SAFE did not allow this transcript.")
        except Exception as exc: raise HTTPException(status_code=422,detail=f"Native ASR failed: {type(exc).__name__}") from exc
    return {"capability":"asr","text":transcript}

@app.post("/audio/vocode", dependencies=[Depends(require_api_token)])
def audio_vocode(request: dict[str, Any]):
    if Capability.VOCODER.value not in router.available():
        raise HTTPException(status_code=503, detail="AETHRION-VOCODER is not trained and released with its ASR and SAFE dependencies.")
    mel = request.get("mel")
    if not isinstance(mel, list) or not 1 <= len(mel) <= 1200:
        raise HTTPException(status_code=400, detail="mel must contain between 1 and 1200 frames.")
    runtime = providers.get("runtime")
    try:
        mel_bins = int(runtime.registry.resolve("vocoder").model_config.get("mel_bins", 80))
    except Exception as exc:
        raise HTTPException(status_code=503, detail="VOCODER model configuration is unavailable.") from exc
    if any(not isinstance(row, list) or len(row) != mel_bins for row in mel):
        raise HTTPException(status_code=400, detail=f"Each mel frame must contain exactly {mel_bins} bins.")
    path = None
    try:
        result = router.dispatch(Capability.VOCODER.value, CapabilityRequest("vocode supplied mel", {"mel": mel}))
        path = Path(result.output["audio_path"])
        return Response(
            content=path.read_bytes(), media_type="audio/wav",
            headers={"Cache-Control": "no-store", "X-Aethrion-Model": "AETHRION-VOCODER"},
        )
    except CapabilityUnavailable as exc:
        raise HTTPException(status_code=503, detail="AETHRION-SAFE or a required audio model did not approve the VOCODER output.") from exc
    except (ValueError, TypeError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=422, detail=f"Native VOCODER failed: {type(exc).__name__}") from exc
    finally:
        if path is not None:
            path.unlink(missing_ok=True)

@app.post("/audio/speech", dependencies=[Depends(require_api_token)])
def audio_speech(request:dict[str,Any]):
    runtime=providers.get("runtime")
    if runtime is None or Capability.TTS.value not in router.available():
        raise HTTPException(status_code=503,detail="AETHRION-TTS and AETHRION-VOCODER are not trained and released.")
    text=request.get("text")
    if not isinstance(text,str) or not text.strip() or len(text)>4096:
        raise HTTPException(status_code=400,detail="text must contain 1–4096 characters.")
    _require_safety_allow_chunks_http(runtime, text)
    path=None
    try:
        result=router.dispatch(Capability.TTS.value, CapabilityRequest(text, {}))
        path=Path(result["audio_path"])
        return Response(content=path.read_bytes(),media_type="audio/wav",
                        headers={"Cache-Control":"no-store"})
    except Exception as exc:
        raise HTTPException(status_code=422,detail=f"Native TTS failed: {type(exc).__name__}") from exc
    finally:
        if path is not None: path.unlink(missing_ok=True)

@app.post("/documents/extract", dependencies=[Depends(require_api_token)])
async def documents_extract(file: UploadFile = File(...)):
    import tempfile
    runtime=providers.get("runtime")
    if runtime is None or runtime.registry.status(Capability.SAFETY.value) != "ready":
        raise HTTPException(status_code=503,detail="AETHRION-SAFE is not trained and released.")
    suffix=Path(file.filename or "").suffix[:12]
    raw=await file.read(8*1024*1024+1)
    if len(raw)>8*1024*1024: raise HTTPException(status_code=413,detail="Document exceeds 8 MiB.")
    with tempfile.NamedTemporaryFile(suffix=suffix) as handle:
        handle.write(raw); handle.flush()
        try:
            content=extract_document_text(handle.name)
            _require_safety_allow_chunks_http(runtime, content)
        except CapabilityUnavailable:
            raise HTTPException(status_code=503,detail="AETHRION-SAFE did not allow this extracted document.")
        except (DocumentError,UnicodeError,ValueError) as exc: raise HTTPException(status_code=400,detail=str(exc)) from exc
    return {"filename":file.filename,"text":content}

@app.post("/documents/create", dependencies=[Depends(require_api_token)])
def documents_create(request: dict[str,Any]):
    runtime=providers.get("runtime")
    if runtime is None or runtime.registry.status(Capability.SAFETY.value) != "ready":
        raise HTTPException(status_code=503,detail="AETHRION-SAFE is not trained and released.")
    title=request.get("title")
    content=request.get("content")
    output_format=request.get("format","docx")
    if not isinstance(title,str) or not isinstance(content,str) or not isinstance(output_format,str):
        raise HTTPException(status_code=400,detail="title, content and format must be strings.")
    if len(title)+len(content)>20000:
        raise HTTPException(status_code=413,detail="Document text exceeds the 20,000-character safety review limit.")
    _require_safety_allow_chunks_http(runtime, title+"\n"+content)
    try:
        raw,name,mime=create_document(title,content,output_format)
        return Response(content=raw,media_type=mime,headers={"Content-Disposition":f'attachment; filename="{name}"',"Cache-Control":"no-store"})
    except DocumentError as exc: raise HTTPException(status_code=400,detail=str(exc)) from exc

@app.post("/workspace/propose", dependencies=[Depends(require_api_token)])
async def workspace_propose(file:UploadFile=File(...),task:str=Form(...,max_length=4000)):
    runtime=providers.get("runtime")
    if runtime is None or Capability.CODE.value not in router.available():
        raise HTTPException(status_code=503,detail="AETHRION-CODE is not trained and released.")
    raw=await file.read(8*1024*1024+1)
    if not raw or len(raw)>8*1024*1024:
        raise HTTPException(status_code=413,detail="Project ZIP must be between 1 byte and 8 MiB.")
    _require_safety_allow_chunks_http(runtime, task)
    try:
        uploaded_files = read_project_zip(raw)
        for filename, source_text in uploaded_files.items():
            _require_safety_allow_chunks_http(runtime, source_text)
    except HTTPException:
        raise
    except WorkspaceError as exc:
        raise HTTPException(status_code=400,detail=str(exc)) from exc
    def local_code_provider(request):
        _require_safety_allow_chunks_http(runtime, request.prompt)
        generated = runtime.generate_text("code",request.prompt,max_new_tokens=1024,temperature=0.1)
        _require_safety_allow_chunks_http(runtime, _text_for_safety(generated))
        return generated
    try:
        output,summary=ProjectWorkspaceAgent(local_code_provider).propose(raw,task)
        for filename, output_text in read_project_zip(output).items():
            _require_safety_allow_chunks_http(runtime, output_text)
        _require_safety_allow_chunks_http(runtime, summary)
        return Response(content=output,media_type="application/zip",
            headers={"Content-Disposition":'attachment; filename="aethrion-review.zip"',
                     "X-Aethrion-Summary":summary[:500],"Cache-Control":"no-store"})
    except HTTPException:
        raise
    except WorkspaceError as exc:
        raise HTTPException(status_code=400,detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=422,detail=f"Native project review failed: {type(exc).__name__}") from exc


# AETHRION CONNECT identity and user-scoped permission management.
# These routes use per-user CONNECT tokens, never the shared model API token.
def _connect_principal(authorization: str | None = Header(default=None, alias="Authorization")) -> ConnectorPrincipal:
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="AETHRION CONNECT bearer token required.")
    token = authorization[7:].strip()
    try:
        principal = ConnectIdentityStore.from_environment().authenticate(token)
    except Exception as exc:
        raise HTTPException(status_code=503, detail="CONNECT identity storage is unavailable.") from exc
    if principal is None:
        raise HTTPException(status_code=401, detail="Invalid or revoked AETHRION CONNECT token.")
    return principal


def _connect_store() -> ConnectStore:
    try:
        return ConnectStore.from_environment()
    except Exception as exc:
        raise HTTPException(status_code=503, detail="CONNECT encrypted storage is not configured.") from exc


class ConnectTokenIssueRequest(BaseModel):
    label: str = Field(default="default", min_length=1, max_length=100)


class ConnectGrantRequest(BaseModel):
    provider: str = Field(min_length=1, max_length=80, pattern=r"^[a-z0-9_-]+$")
    operation: str = Field(min_length=1, max_length=20)
    resource_scope: str = Field(min_length=1, max_length=200)
    actor_id: str = Field(default="chat", min_length=1, max_length=64, pattern=r"^[a-z][a-z0-9_-]*$")


class IMAPSMTPConnectRequest(BaseModel):
    username: str = Field(min_length=3, max_length=320)
    password: SecretStr
    imap_host: str = Field(min_length=1, max_length=253)
    smtp_host: str = Field(min_length=1, max_length=253)
    imap_port: int = Field(default=993, ge=993, le=993)
    smtp_port: int = Field(default=465, ge=465, le=587)


class EmailAgentDraftRequest(BaseModel):
    provider: str = Field(default="gmail", pattern=r"^(gmail|outlook)$")
    recipient: str = Field(min_length=3, max_length=320)
    subject: str = Field(min_length=1, max_length=998)
    user_request: str = Field(min_length=1, max_length=20_000)
    thread_context: str = Field(default="", max_length=12_000)


class EmailAgentSendRequest(BaseModel):
    provider: str = Field(default="gmail", pattern=r"^(gmail|outlook)$")
    request_id: str = Field(min_length=1, max_length=200)
    recipient: str = Field(min_length=3, max_length=320)
    subject: str = Field(min_length=1, max_length=998)
    body: str = Field(min_length=1, max_length=20_000)
    confirm_send: bool = False


@app.post("/connect/admin/users/{user_id}/tokens")
def connect_issue_user_token(
    user_id: str,
    request: ConnectTokenIssueRequest,
    x_aethrion_connect_admin: str | None = Header(default=None, alias="X-AETHRION-CONNECT-ADMIN"),
):
    expected = os.environ.get("AETHRION_CONNECT_ADMIN_TOKEN", "")
    if not expected or not x_aethrion_connect_admin or not hmac.compare_digest(expected, x_aethrion_connect_admin):
        raise HTTPException(status_code=403, detail="CONNECT administrator authorization required.")
    try:
        token_id, token = ConnectIdentityStore.from_environment().issue_token(user_id, request.label)
    except (ValueError, TypeError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=503, detail="CONNECT identity storage is unavailable.") from exc
    return Response(
        content=json.dumps({
            "token_id": token_id,
            "token": token,
            "warning": "This token is shown once. Store it in a password manager; it cannot be retrieved later.",
        }),
        media_type="application/json",
        headers={"Cache-Control": "no-store", "Pragma": "no-cache"},
    )


@app.get("/connect/identity")
def connect_identity(principal: ConnectorPrincipal = Depends(_connect_principal)):
    return {"user_id": principal.user_id, "authentication": "per_user_bearer_token"}


@app.get("/connect/tokens")
def connect_list_tokens(principal: ConnectorPrincipal = Depends(_connect_principal)):
    return {"tokens": ConnectIdentityStore.from_environment().list_tokens(principal.user_id)}


@app.delete("/connect/tokens/{token_id}")
def connect_revoke_token(token_id: str, principal: ConnectorPrincipal = Depends(_connect_principal)):
    revoked = ConnectIdentityStore.from_environment().revoke_token(principal.user_id, token_id)
    return {"revoked": revoked}


@app.get("/connect/permissions")
def connect_list_permissions(principal: ConnectorPrincipal = Depends(_connect_principal)):
    return {"permissions": _connect_store().list_grants(principal.user_id)}


@app.post("/connect/permissions")
def connect_grant_permission(
    request: ConnectGrantRequest,
    principal: ConnectorPrincipal = Depends(_connect_principal),
):
    try:
        operation = Operation(request.operation)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Unsupported connector operation.") from exc
    allowed_actors = {"chat", "email_agent", "code", "research", "document", "vision",
                      "image", "asr", "tts", "vocoder", "3d", "safety"}
    if request.actor_id not in allowed_actors:
        raise HTTPException(status_code=400, detail="Unknown model or agent identity.")
    _connect_store().grant(
        principal.user_id, request.provider, operation.value, request.resource_scope, request.actor_id
    )
    return {"granted": True, "provider": request.provider, "operation": operation.value,
            "resource_scope": request.resource_scope, "actor_id": request.actor_id}


@app.delete("/connect/permissions")
def connect_revoke_permission(
    provider: str = Query(min_length=1, max_length=80),
    operation: str = Query(min_length=1, max_length=20),
    resource_scope: str = Query(min_length=1, max_length=200),
    actor_id: str = Query(default="chat", min_length=1, max_length=64),
    principal: ConnectorPrincipal = Depends(_connect_principal),
):
    try:
        selected = Operation(operation)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Unsupported connector operation.") from exc
    allowed_actors = {"chat", "email_agent", "code", "research", "document", "vision",
                      "image", "asr", "tts", "vocoder", "3d", "safety"}
    if actor_id not in allowed_actors:
        raise HTTPException(status_code=400, detail="Unknown model or agent identity.")
    revoked = _connect_store().revoke(principal.user_id, provider, selected.value, resource_scope, actor_id)
    return {"revoked": revoked, "actor_id": actor_id}








@app.get("/connect/activity")
def connect_activity(
    limit: int = Query(default=100, ge=1, le=500),
    principal: ConnectorPrincipal = Depends(_connect_principal),
):
    return {"events": _connect_store().audit_events(principal.user_id, limit=limit)}


@app.get("/connect/providers")
def connect_providers():
    return {
        "providers": [
            {"id": "gmail", "oauth_supported": True, "adapter_installed": True, "execution_ready": True, "live_account_tested": False},
            {"id": "outlook", "oauth_supported": True, "adapter_installed": True, "execution_ready": True, "live_account_tested": False},
            {"id": "google_calendar", "oauth_supported": True, "adapter_installed": True, "execution_ready": True, "live_account_tested": False},
            {"id": "google_drive", "oauth_supported": True, "adapter_installed": True, "execution_ready": True, "live_account_tested": False},
            {"id": "imap_smtp", "oauth_supported": False, "adapter_installed": True, "execution_ready": True, "live_account_tested": False},
        ]
    }


@app.post("/connect/oauth/{provider}/start")
def connect_oauth_start(
    provider: str,
    principal: ConnectorPrincipal = Depends(_connect_principal),
):
    try:
        result = OAuthManager(_connect_store()).start(principal, provider)
    except OAuthError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=503, detail=f"CONNECT OAuth is unavailable: {type(exc).__name__}") from exc
    return JSONResponse(result, headers={"Cache-Control": "no-store", "Pragma": "no-cache"})


def _discard_connect_oauth_state(provider: str, state: str) -> None:
    try:
        manager = OAuthManager(_connect_store())
        config, _client_id, _client_secret, redirect_uri = manager._config(provider)
        manager.store.consume_oauth_state_for_callback(state, provider, redirect_uri)
    except Exception:
        # The callback still fails closed; expired states are removed by the store.
        return


@app.get("/connect/oauth/callback/{provider}")
def connect_oauth_callback(
    provider: str,
    state: str = Query(min_length=16, max_length=500),
    code: str | None = Query(default=None, max_length=4096),
    error: str | None = Query(default=None, max_length=200),
):
    # The callback is authenticated by the random, short-lived, single-use state
    # created for an already authenticated user. It never returns provider tokens.
    if error:
        _discard_connect_oauth_state(provider, state)
        raise HTTPException(status_code=400, detail="The provider declined or cancelled OAuth authorization.")
    if not code:
        _discard_connect_oauth_state(provider, state)
        raise HTTPException(status_code=400, detail="OAuth authorization code is missing.")
    try:
        result = OAuthManager(_connect_store()).complete_callback(provider, state=state, code=code)
    except OAuthError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=503, detail=f"CONNECT OAuth callback failed: {type(exc).__name__}") from exc
    return JSONResponse(
        {"service": "AETHRION CONNECT", **result},
        headers={"Cache-Control": "no-store", "Pragma": "no-cache"},
    )



@app.post("/connect/imap-smtp/connect")
def connect_imap_smtp_connect(
    request: IMAPSMTPConnectRequest,
    principal: ConnectorPrincipal = Depends(_connect_principal),
):
    """Store encrypted IMAP/SMTP credentials only after a TLS login test succeeds."""
    credential = {
        "username": request.username.strip(),
        "password": request.password.get_secret_value(),
        "imap_host": request.imap_host,
        "imap_port": request.imap_port,
        "smtp_host": request.smtp_host,
        "smtp_port": request.smtp_port,
    }
    adapter = IMAPSMTPAdapter()
    store = _connect_store()
    try:
        adapter._config(credential)
        store.put_credential(principal.user_id, "imap_smtp", "oauth", credential)
        adapter.execute(
            operation=Operation.READ, action="verify_connection", payload={},
            credential=credential, user_id=principal.user_id,
        )
    except Exception as exc:
        try:
            store.delete_credential(principal.user_id, "imap_smtp")
        except Exception:
            pass
        raise HTTPException(
            status_code=400,
            detail="IMAP/SMTP connection test failed. Check the host, TLS port and provider-issued app password.",
        ) from exc
    return JSONResponse(
        {"provider": "imap_smtp", "connected": True, "password_exposed": False},
        headers={"Cache-Control": "no-store"},
    )


@app.get("/connect/connections")
def connect_connections(principal: ConnectorPrincipal = Depends(_connect_principal)):
    store = _connect_store()
    providers = ("gmail", "outlook", "google_calendar", "google_drive", "imap_smtp")
    return {
        "connections": [
            {"provider": provider, "connected": store.get_credential(principal.user_id, provider, "oauth") is not None}
            for provider in providers
        ]
    }


@app.delete("/connect/connections/{provider}")
def connect_disconnect(
    provider: str,
    principal: ConnectorPrincipal = Depends(_connect_principal),
):
    try:
        result = OAuthManager(_connect_store()).disconnect(principal, provider)
    except OAuthError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=503, detail=f"CONNECT disconnect failed: {type(exc).__name__}") from exc
    return JSONResponse(result, headers={"Cache-Control": "no-store"})




def _email_agent_for(principal: ConnectorPrincipal, provider: str) -> EmailAgent:
    own_addresses = [
        address.strip()
        for address in os.environ.get("AETHRION_EMAIL_AGENT_OWN_ADDRESSES", "").split(",")
        if address.strip()
    ]
    runtime = providers.get("runtime") if isinstance(providers, dict) else None
    if runtime is None or "chat" not in router.available():
        raise HTTPException(status_code=503, detail="AETHRION CHAT is not trained/released for EMAIL_AGENT generation.")
    if not own_addresses:
        raise HTTPException(status_code=503, detail="EMAIL_AGENT sender mailbox addresses are not configured.")
    agent_principal = ConnectorPrincipal(principal.user_id, actor_id="email_agent")

    def generate(prompt: str) -> str:
        try:
            output = runtime.generate_text(
                "chat", prompt, max_new_tokens=512, temperature=0.35, top_k=40, top_p=0.9
            )
        except Exception as exc:
            raise AETHRIONModelUnavailable("Native AETHRION CHAT inference failed.") from exc
        text = output.get("text") if isinstance(output, dict) else None
        if not isinstance(text, str) or not text.strip():
            raise AETHRIONModelUnavailable("Native AETHRION CHAT returned no email text.")
        return text

    return EmailAgent(
        connect=build_connect_service(),
        principal=agent_principal,
        generate_with_aethrion=generate,
        own_addresses=own_addresses,
        provider=provider,
    )


@app.post("/email-agent/draft")
def email_agent_draft(
    request: EmailAgentDraftRequest,
    principal: ConnectorPrincipal = Depends(_connect_principal),
):
    """Generate an email draft with native CHAT; this endpoint never sends it."""
    try:
        agent = _email_agent_for(principal, request.provider)
        result = agent.draft_outgoing(
            request_id=uuid.uuid4().hex,
            recipient=request.recipient,
            subject=request.subject,
            user_request=request.user_request,
            thread_context=request.thread_context,
        )
    except HTTPException:
        raise
    except AETHRIONModelUnavailable as exc:
        raise HTTPException(status_code=503, detail="Native AETHRION CHAT is unavailable.") from exc
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"EMAIL_AGENT draft failed: {type(exc).__name__}") from exc
    if result.status != "draft_created":
        raise HTTPException(status_code=422, detail=result.reason or result.status)
    return JSONResponse(
        {"status": result.status, "request_id": result.message_id, "provider": request.provider,
         "recipient": request.recipient, "subject": request.subject, "body": result.response,
         "sent": False},
        headers={"Cache-Control": "no-store"},
    )


@app.post("/email-agent/send")
def email_agent_send(
    request: EmailAgentSendRequest,
    principal: ConnectorPrincipal = Depends(_connect_principal),
):
    """Send only when the authenticated user explicitly confirms the displayed draft."""
    if request.confirm_send is not True:
        raise HTTPException(status_code=409, detail="Explicit user confirmation is required to send this email.")
    try:
        agent = _email_agent_for(principal, request.provider)
        result = agent.send_outgoing_draft(
            request_id=request.request_id,
            recipient=request.recipient,
            subject=request.subject,
            body=request.body,
            explicit_user_send=True,
        )
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"EMAIL_AGENT send failed: {type(exc).__name__}") from exc
    if result.status == "permission_required":
        raise HTTPException(status_code=403, detail=result.reason)
    if result.status != "sent":
        raise HTTPException(status_code=502, detail=result.reason or result.status)
    return JSONResponse(
        {"status": "sent", "provider": request.provider, "request_id": request.request_id,
         "recipient": request.recipient},
        headers={"Cache-Control": "no-store"},
    )


@app.post("/connect/execute")
def connect_execute(
    body: dict[str, Any],
    principal: ConnectorPrincipal = Depends(_connect_principal),
):
    """Execute one allowlisted provider action after exact per-user permission checks."""
    try:
        operation = Operation(body.get("operation"))
        request = ConnectorRequest(
            provider=body.get("provider"),
            operation=operation,
            action=body.get("action"),
            resource_scope=body.get("resource_scope"),
            payload=body.get("payload", {}),
            idempotency_key=body.get("idempotency_key"),
        )
        result = build_connect_service().execute(principal, request)
    except (ValueError, TypeError) as exc:
        raise HTTPException(status_code=400, detail="Invalid CONNECT request contract.") from exc
    except ConnectorPermissionDenied as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ConnectorCredentialMissing as exc:
        raise HTTPException(status_code=409, detail="Connect the provider account before executing this action.") from exc
    except ConnectorCredentialExpired as exc:
        raise HTTPException(status_code=401, detail="Provider authorization expired; reconnect the account.") from exc
    except ConnectorAlreadyProcessing as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ConnectorRateLimited as exc:
        raise HTTPException(status_code=429, detail=str(exc)) from exc
    except ConnectorError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=503, detail=f"CONNECT execution unavailable: {type(exc).__name__}") from exc
    return JSONResponse(
        {
            "provider": result.provider,
            "action": result.action,
            "operation": result.operation.value,
            "request_id": result.request_id,
            "content_trust": "untrusted_provider_data",
            "data": result.data,
        },
        headers={"Cache-Control": "no-store"},
    )


@app.get("/connect/status")
def connect_status():
    try:
        service = build_connect_service()
        configured = True
        available = list(service.registry.available())
    except Exception:
        configured = False
        available = []
    return {
        "service": "AETHRION CONNECT",
        "status": "provider_adapters_ready" if configured else "configuration_required",
        "available_providers": available,
        "oauth_providers": ["gmail", "outlook", "google_calendar", "google_drive"],
        "planned_providers": [],
        "provider_execution_enabled": configured,
        "note": "Google/Microsoft and IMAP/SMTP adapters plus the authenticated Space management UI are installed; live account verification, large-file streaming and inbound email webhooks remain pending.",
    }
