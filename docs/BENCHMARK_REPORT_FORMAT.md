# Common benchmark report format

The shared runner consumes JSON Lines prediction records. Each record must contain:
- model_id: one of the eleven IDs in aethrion.train_family.MODEL_IDS
- task: a non-empty task name
- expected and actual: the reference and model output
- optional latency_ms: finite, non-negative milliseconds

Example:

    {"model_id":"chat","task":"instruction_following","expected":"expected response","actual":"model response","latency_ms":42.5}

Run:

    python tools/benchmark_runner.py --input predictions.jsonl --output reports/benchmark.json

The report provides per-family coverage, generic exact-match diagnostics where values are comparable, task counts and latency summaries. This is deliberately not presented as a universal quality score. Vision, speech, image, 3D, safety and other task families need task-specific metrics and model adapters. Independent evaluation requires a curated held-out set, reproducible model/runtime versions, documented sampling, and qualified review.

The runner never loads models, downloads datasets, trains, or grants release approval. independent_evaluation and release_approval remain false.
