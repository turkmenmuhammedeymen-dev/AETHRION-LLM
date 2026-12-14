# Native Assistant API

The authenticated `POST /assistant` endpoint routes a text request through AETHRION's native capability router.

## Request

```http
POST /assistant
Authorization: Bearer <AETHRION_API_TOKEN>
Content-Type: application/json
```

General conversation:

```json
{"prompt":"Explain how a transformer attention layer works."}
```

Automatic task selection:

```json
{"prompt":"Write a Python function that sorts a list of records."}
```

Optional explicit capability:

```json
{"prompt":"Summarize the algorithmic complexity.","capability":"code"}
```

## Routing and failure behavior

- General or ambiguous prompts remain with CHAT.
- Clear task cues can route to CODE, RESEARCH, IMAGE, 3D or TTS.
- VISION, ASR and DOCUMENT require an attachment; use their dedicated bounded-input endpoints instead of sending a server filesystem path.
- SAFE is a mandatory policy gate, not a user-selectable task. VOCODER is an internal TTS dependency.
- If a selected native model is unavailable or not released, the API returns HTTP 503. It never silently substitutes a third-party model.
- The response includes the selected capability, whether it was delegated, provider identifier, result and `execution_policy: local_only`.

## Security

- A valid API bearer token is required.
- The endpoint accepts no caller-controlled local file paths.
- File inputs must use the dedicated bounded upload endpoints, which enforce size/type checks and existing safety gates.
- A successful HTTP response does not imply that an unreleased model has been enabled; routing is limited to handlers registered by the native runtime.
