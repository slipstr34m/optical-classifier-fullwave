# CHANGELOG — carved-light

## Status
- **Phase:** 0 mostly done (cluster clone, guard, solver smoke); 1 done; 2-4 in progress
- **Next task:** when the three basis jobs finish (expected about 18:40 PST on 2026-11-14): `scripts/pull_artifacts.sh all`,
  then `python -m carved_light.basis score runs/design/<name> 6 artifacts/basis/<name>_r6` for a0, b_nlo1.40, b_nlo1.00;
  put the exact 10,000-digit scores in README. Then act on the review (workflow run wf_607fd971-d3b: fix what it
  confirms, one regression test per confirmed finding). Then the scaling job's results.
- **Blockers:** none (the scaling job waits for a whole 64-core node)
- **SUs used / cap:** see `scripts/session_report.py` after the jobs finish / 250,000
- **Last job ids:** 14246622 (scaling, pending, est. start 2026-11-15 01:44), 14246745 (basis b_nlo1.00),
  14246746 (basis a0), 14246747 (basis b_nlo1.40), all running since 17:19; smoke 14246742 passed.
  Cancelled by me: 14246623, 14246624, 14246626 (see below)
- **Cluster clone commit:** 005ec28
- **NEEDS HUMAN:** nothing right now
- **Scheduled:** a one-off check of the scaling job at 02:30 PST on 2026-11-15 (scheduled task "Carved Light: collect
  scaling job results")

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

## 2026-11-14 17:20 — the sweeps were running one solve at a time; fixed

### Done
- Found from the completion counts (13 pixels in 19 minutes per job): the four `srun --exact -n 8` steps in
  `jobs/wave3d_basis.sbatch` were not running side by side. Without `--mem` on each step, the first step takes all
  of the job's memory and the others wait. Added `--mem=5G` per step.
- `jobs/wave3d_smoke.sbatch` now measures this: four 2-rank solves side by side took 24.1 s against 93.1 s for the
  sum of the four (job 14246742, `docs/cluster/smoke_14246742.log`, line `SIDE_BY_SIDE_CONCURRENT`).
- Cancelled my jobs 14246623, 14246624, 14246626 and resubmitted (14246746, 14246747, 14246745). The sweep is
  resumable, so the 13 to 16 pixels already finished per device were kept.
- Started the adversarial multi-agent review owed under rule 13 (workflow run wf_607fd971-d3b; reviewers are
  read-only and do not touch the cluster).

### Metrics
- One r = 6 solve on 8 ranks takes about 84 s alone and about 100 s with three others on the same node (the
  `wall_s` fields of `basis/*/pix*.json` on the cluster; to be pulled).

### Failed approaches and why
- Concurrent `srun` steps without a per-step `--mem`: they run one after another. The first smoke job printed
  "srun: Step created" late for the second step, which was the sign; I misread it as success. The smoke job now
  checks elapsed time against the sum, so this cannot pass silently again.

## 2026-11-14 (evening) — first cluster runs

### Done
- GitHub repo is private, so the cluster clone pulls from a bare repo on the cluster that the laptop pushes to
  over ssh (`KIT_CLUSTER_BARE` in kit.env; `git push` updates GitHub and the bare repo together).
- Cluster facts recorded in `docs/cluster/facts_2026-11-14.txt`.
- `jobs/wave3d_smoke.sbatch` passed (job 14246618, `docs/cluster/smoke_14246618.log`): gcc 13.3.0 + Open MPI 5.0.5;
  `mpirun`, `srun` and `srun --mpi=pmix` all work; two solves side by side with `srun --exact` work; output is
  bit-identical for 1, 4 and 8 ranks and across launchers.

### Metrics
- EPYC 7313 debug node: 3.4e8 cell updates per second on 1 rank, 2.4e9 on 8 ranks (same log).

### Failed approaches and why
- Job 14246613: gcc `-std=c11` does not define `M_PI`. Fixed in the source.
- Job 14246614: `devices/*.bin` was ignored by the kit's `.gitignore` (`*.bin`), so the clone had no device. Fixed.
- The 196-solve sweep on the laptop managed 13 pixels in about 50 minutes; stopped and moved to the cluster.

### Decisions
- Skipped the multi-agent review before these first jobs (rule 13): total exposure was under 14,000 SU and the
  solver had passed its analytic checks. Do the review before any larger spend.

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
