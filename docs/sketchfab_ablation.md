# Sketchfab difficult-subset ablation

The experiment is opt-in and does not change the default pipeline.
All artifacts live under `workspace/ablation_sketchfab5/`.

## Fixed selection and protocol

Five cases were fixed before looking at any ablation outcome: mirrorless_camera,
handheld_power_drill, cartoon_fox, light_helicopter, wolf. Rank the eight archived
comparison Full CD and EMD values separately
from largest to smallest, average the ranks, and break ties by larger CD.
`selection_frozen.json` retains every baseline row and the selection rule.
This is a difficult-subset pilot, not an unbiased full-dataset benchmark. The user explicitly confirmed retaining the eight-case
pool and excluding domestic_pig and dragon_character.

New refinement calls use `gpt-6-astra`, reasoning effort `low`, autonomous
planning, a maximum of 64 rounds, and no annotations or protected slots.
Except the no-prior-agent experiment, every variant uses physical copies of
the same frozen semantic image, camera, Pixal/MoGe assets and registration.
The historical prior-generation metadata is retained without relabeling its
model as Astra. Fresh Full refinement is the control for the geometry ablations.

| Variant | Change from Full |
|---|---|
| Full | Current autonomous refinement and continuous observation fusion |
| No prior agent | One fresh basic-short-prompt Image Gen draw; no interpretation, semantic review or retry; same saved camera and preprocessing |
| No refinement | Initial registered carrier goes directly to the same fusion |
| Geometry-only | Residual-first deterministic local nearest-surface handles, alignment, posterior and observation field; existing solvers and integrity gates; geometric descent instead of MLLM decisions |
| No fusion | Exact Full refined carrier; shared preceding computation |
| No alignment action | Remove only refinement-time `REFINE_ALIGNMENT` from available actions |
| Single-view feedback | Acquisition-only planning/review images and observations, single source/target part window; same six-view geometry audits and solver budget |
| No review/rollback | Retain MLLM planning, accept first finite candidate with unchanged point count; bypass candidate quality vetoes and semantic review |

No-review keeps solver domain restrictions, correspondence validity, duplicate
avoidance, and completion planning/audit. It does not claim to remove every
numerical safety condition internal to the solvers. Rejected candidates are
still saved. The single-view experiment changes the correspondence visibility
requirement as well as feedback; it does not secretly supply auxiliary images.

Fusion uses the original four-view diagnostic manifest, matching the accepted
pipeline; six views are used for refinement feedback and geometric audits.

The no-prior-agent row has an unpaired Image Gen draw against a frozen accepted
prior. Unknown provider-side seeds, historical selection, and generation
randomness prevent attributing all differences to the prior agent alone.
All rows are single refinement trajectories, not repeated-run estimates.

## Files and execution

- `shared/<sample>/`: frozen camera, partial, prior generation, Pixal/MoGe,
  registration and diagnostics; SHA-256 inventory in `protocol.json`.
- `<variant>/<sample>/`: stage inputs, source snapshots, plans, reviews,
  every candidate and accepted PLY, fixed-view diagnostics, fusion and receipt.
- `no_prior_upstream/<sample>/`: first-draw images, exact prompts, transparent
  preprocessing, new Pixal/MoGe and registration; no fabricated approval record.
- `offline_evaluation/`: metric cache keyed by prediction/GT hashes and protocol.
- `figures/`: consistent-camera, consistent-canvas per-view panels and boards.
- `RESULTS.md`, `per_sample_metrics.csv`, `variant_table.csv`: generated tables;
  incomplete entries remain explicitly pending.
- `pilot_redwood2/`, `infrastructure_attempts/`: excluded setup attempts.

Use `scripts/run_redwood_ablation_suite.py` for geometry variants,
`scripts/run_ablation_prior_upstream.py` for saved first-draw Image Gen images,
and `scripts/report_redwood_ablation.py` for offline metrics and figures.
Use the explicit `genpc` interpreter recorded in `AGENTS.md`.

Metrics are CD-L1 and approximate EMD ×100, 16384 FPS points, seed 6145, three
EMD repeats. GT is read only by the separate reporting process, after outputs
are frozen. It is never supplied to agents, candidate ranking or stopping.
