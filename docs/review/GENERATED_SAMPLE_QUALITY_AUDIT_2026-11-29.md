# Generated sample quality audit — 2026-11-29

## Scope and method

Reviewed the uploaded `aethrion-review-samples (4).zip` artifact from the IMAGE, TTS/VOCODER and 3D sample workflow. This is a technical screening of the supplied output files, not a full independent benchmark or a human listening panel.

Contents:
- 12 RGB PNG images, each 64×64.
- 22 WAV files, all 16 kHz, mono.
- 12 PLY point clouds, each containing 512 points.
- `ratings.csv` contains a blank rating template; it does not contain completed human MOS, visual-quality or 3D-quality ratings.

## Findings

### IMAGE — fail

Visual inspection of all 12 images shows substantial noise/blur and weak object/background separation. The requested geometric subjects and their colors are not rendered consistently enough to count as usable text-to-image output.

The sample generator's existing image check measures only approximate edge-background color and average foreground color. It does not validate shape, position, object count, geometry, image sharpness or full caption alignment. The current 2/12 color-alignment result therefore understates the complete evaluation requirement.

Required remediation:
- Preserve the existing sample set as a regression baseline.
- Add per-caption geometry and position checks for the synthetic benchmark.
- Evaluate on a genuinely held-out set and a broader, diverse image set.
- Add human visual ratings and image-safety review; the current ratings template is unfilled.
- Do not enable user-facing generation until prompt alignment and visual quality pass a predeclared benchmark.

### TTS / VOCODER — fail pending listening and intelligibility evaluation

All 22 files are technically valid 16 kHz mono WAV files, but waveform screening shows:
- Duration range: approximately 0.34–1.68 seconds.
- RMS amplitude range: approximately 0.0208–0.0958.
- With a coarse silence threshold of absolute amplitude below 0.002, the measured low-amplitude fraction ranges from approximately 10.3% to 61.1%.
- Several TTS samples show highly periodic/buzzy waveforms; several VOCODER samples show bursty or noise-like structure.

These signal measurements are warning indicators only. They are not a substitute for listening, MOS, intelligibility, pronunciation or speaker-consistency tests. The supplied ratings file has no completed listening scores.

Required remediation:
- Run a blinded human listening test with a defined rating rubric.
- Measure ASR-based intelligibility (WER/CER) against the exact transcript.
- Add multi-resolution STFT, spectral convergence, clipping, silence and loudness checks.
- Evaluate TTS and VOCODER end-to-end together; a vocoder-only output is not proof that the TTS pipeline works.
- Preserve speaker consent/provenance controls for any future human voice data. This audit did not record or collect new voice samples.

### 3D — fail

All 12 PLY files contain 512 points, but the point-cloud visualizations are inconsistent: some samples collapse into tight clusters or near-lines, while others have sparse outliers and poorly formed geometry.

Coordinate screening found large scale/outlier behavior, including:
- `cloud_036.ply`: x maximum about 56.09.
- `cloud_038.ply`: z maximum about 25.18 while the other axes remain comparatively narrow.
- `cloud_041.ply`: x maximum about 141.31 and y minimum about -50.92.

The model's training contract describes normalized point clouds. These outputs require normalization and outlier checks before geometry-quality claims can be made.

Required remediation:
- Enforce and test the dataset's documented coordinate normalization.
- Add finite-value, bounding-box, outlier and point-collapse checks.
- Measure Chamfer Distance and F-score against held-out ground-truth point clouds.
- Add surface reconstruction and mesh validity tests before describing the output as a 3D model. Current point clouds are not watertight meshes.
- Keep OBJ/GLB export and viewer claims disabled until validated.

## Release decision

| Family | Decision | Evidence |
|---|---|---|
| IMAGE | Not ready | 12/12 visual samples show quality/alignment concerns; ratings unfilled |
| TTS | Not ready | Waveform warnings; no human listening or intelligibility scores |
| VOCODER | Not ready | Waveform warnings; no end-to-end TTS/vocoder quality pass |
| 3D | Not ready | Visible geometry collapse/outliers; no Chamfer/F-score or valid mesh evaluation |

These samples are synthetic evaluation outputs. They do not establish generalization to real-world data. No model is approved for release by this audit.
