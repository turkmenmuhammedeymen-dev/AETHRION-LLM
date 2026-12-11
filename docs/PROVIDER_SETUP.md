# Native-only AETHRION runtime

External inference and search adapters are not part of the production runtime.
Do not configure OpenAI, Anthropic, Gemini, Meshy, Tavily, Ollama, or any other
hosted model/search API for AETHRION. The old provider integration guide has
been retired.

Each capability must use a separate first-party model trained from random
initialization. Model artifacts are registered through
models/manifest.example.json and validated by aethrion/native_registry.py.
Only local, trained, non-empty artifacts with matching SHA-256 hashes can be
resolved. A missing model is unavailable; there is no fallback.

The current manifest distinguishes ten `training_complete_not_released` entries from one `blocked` CHAT entry. These states are not inference-ready. Do not change a model to `trained` until its checkpoint and training report hashes match, its architecture and processor/tokenizer are present, required held-out benchmarks pass, and genuine independent safety-review evidence is recorded.

See docs/NATIVE_ONLY_MODEL_FAMILY.md for the model-family plan and release
criteria. The existing document extraction/creation utilities are deterministic
software functions and do not require a language-model API.
