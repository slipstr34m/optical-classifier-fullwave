# CHANGELOG — carved-light

## Status
- **Phase:** 1 done on the laptop (solver verified); 2 and 3 in progress; 0 (cluster bootstrap) and 4 blocked
- **Next task:** score `runs/design/b_nlo1.00/score_r6.json` when the 196-solve run finishes (`runs/basis.log`);
  then cluster bootstrap + `jobs/wave3d_scaling.sbatch`
- **Blockers:** no ssh master connection to Discovery; GitHub repository is private (the cluster clones anonymously, so it must be public before cluster work)
- **SUs used / cap:** 0 / 250,000 (nothing submitted)
- **Last job ids:** none
- **Cluster clone commit:** not cloned yet
- **NEEDS HUMAN:** run `ssh -fN discovery`; make the repository public: `gh repo edit slipstr34m/carved-light --visibility public --accept-visibility-change-consequences`

## Known limitations
- Scalar light only (one colour, no polarisation).
- Honesty tests so far use 2 to 6 digits per design; single seed per design.
- Default settling leaves a 2-3% change between the last two measurement windows; detector shares are stable
  to 0.006 (`artifacts/convergence/a0_digit0.json`).
- `jobs/wave3d_*.sbatch` are untested on the cluster (launcher flags for Open MPI under SLURM unverified).

## Scoring / prompt change log
| date | what changed | before → after | reason | evidence |
|------|--------------|----------------|--------|----------|

---

## 2026-11-14 — solver, verification, first honesty tests (laptop only)

### Done
- `solver/wave3d.c`: MPI full-wave solver; `src/carved_light/{oneway,design,verify,honesty,basis}.py`;
  `tests/test_carved_light.py`; cluster jobs `jobs/wave3d_scaling.sbatch`, `jobs/wave3d_basis.sbatch`.
- CLAUDE.md filled in; README report drafted; top image `docs/figures/hero.png` (`scripts/make_hero.py`).

### Metrics
- Verification: empty space 3.3% / 0.65% / 0.26% and slab 5.5% / 1.2% / 0.39% at r = 4 / 6 / 8; one-way model 26%
  on the slab (`artifacts/verify/*.verify.json`).
- Convergence on design a0: `artifacts/convergence/a0_digit0.json`.
- Honesty tests: `artifacts/honesty/summary.json`.
- Laptop speed: about 3.5e9 cell updates per second on 8 ranks; one r = 6 solve of the small device takes about
  60 s (per-run `.json` files under `runs/`, not committed).

### Failed approaches and why
- Design model A (one-way, light travels in air inside the block): 90.2% in its own model, 0 of 2 digits in the
  full simulation, field overlap 0.14. The block is 93% polymer, so light at an angle accumulates a different
  phase than model A assumes. Do not design with model A.
- Finer steps inside the one-way model do not help (tested 2, 4, 8 sub-steps): the remaining gap of model B at
  full contrast (overlap about 0.5) is not a step-size error.

### Decisions
- Small study device (64 x 64 x 32 cells, 14 x 14 input) so one full solve takes a minute on a laptop.
- Material coefficients tuned so the numerical wavelength is exact on-axis in each material (slab error at
  r = 8 fell from 1.5% to 0.39%).
- r = 6 with default settling is the working resolution for classification-level results.

### Pins
- Laptop: Open MPI 5.0.10, Apple clang 21; numpy and torch as resolved by uv on 2026-11-14.

### Open questions for the human
- Repository visibility: the kit needs it public for the cluster to clone anonymously.

## 2026-11-14 — project bootstrapped from carc-workflow-kit

### Done
- Repository created from the kit (`bootstrap.sh`).
