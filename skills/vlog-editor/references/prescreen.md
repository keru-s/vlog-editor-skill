# Conservative pre-screening

The pre-screen samples three positions from each clip as small grayscale frames. It calculates mean brightness, contrast, and a basic edge-based sharpness score. It also verifies that sampled frames can be decoded.

Flags are evidence, not deletion decisions:

- `technical_failure`: inventory probing failed or no sampled frame decodes.
- `very_short`: duration is below the configured accidental-recording threshold.
- `nearly_black`: most samples are below the black level.
- `severe_underexposure` / `severe_overexposure`: most samples cross conservative brightness limits.
- `low_contrast`: most sampled frames have a very narrow brightness spread.
- `possibly_blurry`: all decoded samples have weak edge detail. This is only a review hint because intentional shallow focus, fog, motion, and low-detail landscapes can produce the same score.
- `possible_duplicate`: duration and sampled visual signature exactly match another pilot item. This is only a comparison hint, not proof that either file should leave the candidate pool.

The single `status` field uses `keep`, `review`, `low_quality`, or `technical_failure`; `flags` preserves all reasons. Duplicate detection never overwrites independent technical status.
