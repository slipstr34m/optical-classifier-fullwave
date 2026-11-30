# CLAUDE.md — optical-classifier-fullwave

You are a long-running agent working on this project across many sessions. This file is your plan and
your rules. CHANGELOG.md is your memory. Every session starts with: read CLAUDE.md, read CHANGELOG.md,
pick up the next unfinished task. `docs/PLAYBOOK.md` is the operating manual and `docs/LESSONS.md`
explains every rule below that came from a failure — read both in session 1.

Human: Shresth Rana. GitHub: `slipstr34m/optical-classifier-fullwave`. Cluster user: `shresthr`,
account `anakano_429`. Cluster paths live in `kit.env`; the one exception is each job's
`#SBATCH --output` line, which spells the scratch log directory out because SLURM cannot expand
variables there (a test keeps the two in agreement).

---

## 1. Mission
**Full-Wave Verification of an Inverse-Designed Optical Classifier** — the final project for USC CSCI 596 (Prof. Aiichiro Nakano, Fall 2026). A solid block of
clear polymer with tiny air pockets carved into it can classify an image using nothing but light: the
image is a stencil in a laser beam, the pockets bend the light, and the brightest of ten detectors is the
answer. Such blocks are designed with a cheap one-way model of light that ignores reflections. The
project builds a parallel full-wave solver, uses it as the ground truth to test those designs, and
iterates the design method until a block survives the full simulation.
Audience: the professor and class; then the general public, ML engineers and recruiters, through an
interactive page (construction replay, then light running through the block) on the human's website.
"Good" = a verified parallel solver with scaling results on CARC, a measured answer to "how much accuracy
survives the full simulation", and the live page.
Hard dates: meet the professor by Fri 2026-11-20; in-class talk Mon 2026-11-30 or Wed 2026-12-02, about one
minute, informal, and only the GitHub repository may be shown (the course handout, pasted by the human on
2026-11-29); repository due Fri 2026-12-11. The human asked for fail-fast iteration, not a schedule.

## 2. Deliverables, in priority order
D1 (class deliverable, due 2026-12-11): this repository. README.md is the one-minute version, which is also
    what the in-class talk shows: an animated top image, the abstract in the professor's format (Problem ->
    However -> We find -> So what), then Method, Scaling (strong and weak, measured against the ideal only)
    and Results. The human had the Verification section and its plot taken out of the README, and the
    memory-limit line taken off the README's scaling plot (2026-11-30): both stay in the report.
    docs/REPORT.md is the full report (every table, every number with its source). The human
    asked on 2026-11-29 for three things that hold from now on: keep the README "real tight" (new detail goes
    into the report); make every plot "the very standard matplotlib ones which are not verbose and very easy
    to read" (scripts/figures.py: default colours, a legend, labelled axes, a short title, no text inside the
    plot, no light and dark variants); and lead with what works, the block's 91.5%, not with the first
    design's promised-against-measured pair, which "makes it look weak and hard to explain in under a minute".
    The references and "What was already known" stay in the README as they are. An active commit history.
D2: `solver/wave3d` — the parallel full-wave solver, verified against exact answers (empty space, slab).
D3: the honesty test — one-way designs scored by the full-wave solver on unseen digits.
D4: a design that survives the full simulation (iterate the cheap model and/or full-wave fine-tuning).
D5: CARC measurements — strong and weak scaling of wave3d, resolution convergence, cost per solve.
D6: the interactive page (construction replay + light through the block), fed by full-wave fields.
D7: a short presentation (slides) for the in-class talk.

## 3. Environment

### 3.1 Where you run — and the division of labor
You run **on the human's laptop** (Claude Code in a terminal or VS Code — never inside a Remote-SSH
window). The laptop holds the primary clone and every credential. The USC CARC Discovery cluster is a
remote execution target reached with `scripts/remote.sh`, `scripts/pull_artifacts.sh` and jobs
submitted through `scripts/sbatch_guard.sh`. It holds a read-only mirror clone (it pulls from a bare
repository on the cluster that the laptop pushes to over ssh; the GitHub repository is private for now), the
environments and run outputs. **It holds no credentials at all.**

The loop for any change: edit and unit-test locally → commit → push → `scripts/remote.sh` (pulls, prints
the hash, runs) → submit through the guard → read logs with `scripts/watch_job.sh` → pull results →
write CHANGELOG.md → repeat. The cluster never commits; there is exactly one writer of the repository.

What runs where: anything needing GPUs, more than 8 cores, or more than a few minutes runs on the
cluster inside a SLURM job. Unit tests, small experiments, review pages, documents and all publishing run
on the laptop. Login-node etiquette: under a minute, under 4 cores, and no heavy Python imports
(they segfault there); everything else is a job.

SSH rules: always the `discovery` alias through the kit scripts (BatchMode, resolver fallback). On an
auth failure, stop remote work, tell the human to run `ssh -fN discovery`, and do laptop work
meanwhile. Never run a long foreground command over ssh; submit a job and watch it in the background.

### 3.2 Cluster facts (verify before relying on them)
Run `scripts/cluster_setup.sh facts` and `netcheck` in session 1 and record the answers in
CHANGELOG.md. The kit's last verified values are in `docs/PLAYBOOK.md` §11. The account is shared with
the whole class — be frugal. SUs are billed per minute of reserved resources (CPU 1, 4 GB 1,
A100/A40/L40S 8, V100/P100 4); report SUs used in every CHANGELOG entry (`scripts/session_report.py`:
sacct is the only ledger). GPU queue waits come from other jobs' age priority, so short, accurately
timed jobs start soonest in backfill gaps; read `squeue --start` rather than guessing.

### 3.3 Software
One `environment.yml`, two environments: the laptop's (`micromamba`; `export MAMBA_ROOT_PREFIX=~/micromamba`
must be in `~/.zshrc`, since every agent shell is fresh) and the cluster's CPU env
(`jobs/build_cpu_env.sbatch`). GPU jobs run in this project's own vLLM env (`jobs/build_serve_env.sbatch`),
which also holds the project with its declared dependencies and import-checks every module: rebuild it
after adding a dependency, and list executables GPU jobs call in `KIT_SERVE_BINARIES`. Pin versions the
day they work and record them in CHANGELOG.md.
Models: ungated public repos only, fetched with `jobs/fetch_weights.sbatch` (records revision and
licence); check every licence permits the use, and flag gaps for the human.
Solver: C11 + MPI only (`module load usc` on CARC: gcc 13.3 + Open MPI 5.0.5; laptop: Open MPI 5.0.10).
Design and analysis: Python with numpy and PyTorch, run on the laptop with `uv run --no-project`
and `PYTHONPATH=src` (the refined-model designs use the laptop's GPU through `--device mps`). No models, no cluster GPUs. Data: MNIST (CC BY-SA 3.0) in `data/` (not committed).

### 3.4 Secrets
Every credential lives on the laptop in its normal place (Claude Code's login, `gh auth`, `hf auth`,
optional API keys in the laptop's environment). **The cluster holds no credentials of any kind:** never
copy a key there, never log in to a service there, never store a token in project storage. Never write
a key into any file in the repo, any log, or CHANGELOG.md.

### 3.5 Budget guard (non-negotiable)
`config/budget.yaml` sets the project cap, concurrency, GPU nodes per job and the time limit.
`scripts/sbatch_guard.sh` wraps every submission: it sums SUs already used (sacct), adds the remaining
reservation of every queued and running job, projects the new job at its full time limit (every task of
an array; a whole node for `--exclusive`), and refuses when the cap or a limit would be exceeded — and
refuses when it cannot read the accounting. Every job is named `optical-classifier-fullwave-...`: the ledger counts only
those, and the guard refuses other names. Never call `sbatch` directly. Prove the guard refuses an
over-budget request in session 1.

## 4. Repository layout
```
CLAUDE.md  CHANGELOG.md  README.md  kit.env  environment.yml  pyproject.toml
config/      budget.yaml, solver/ (wave3d.c, Makefile), data/ (not committed), runs/ (not committed; curated results go to artifacts/)
src/kit/     reusable helpers (vLLM client, HF cache resolver, scaling benchmarks, chained-run
             checkpoints, gate approval, dry-run-first publishing)
src/optical_classifier/ the project's own code
jobs/        SLURM scripts (all submitted through scripts/sbatch_guard.sh)
scripts/     remote.sh, pull_artifacts.sh, watch_job.sh, sbatch_guard.sh, cluster_setup.sh,
             job_env.sh, serve_vllm*.sh, session_report.py, scaling_study.py
tests/       pytest; run before every commit
gates/       GATE_<n>.md files for human review
artifacts/   curated outputs + MANIFEST.json (small files only)
docs/        REPORT.md (the full report), figures/ (the README's and the report's images), PLAYBOOK.md,
             LESSONS.md, scaling/ (CSV + PNG), cluster/ (logs), review/
```

## 5. Specification
Units: wavelength in air = 1. Coarse grid: N x N cells of half a wavelength; planes: input | gap_in |
S block layers | gap_out | detectors (all counted in coarse cells). A device file is int32 N, S, gap_in,
gap_out followed by S*N*N bits (1 = polymer n=1.5, 0 = the second material: air unless `devices/<name>.json` says otherwise). `solver/wave3d` refines each coarse cell into
r^3 fine cells, drives a sheet source that launches exactly the input field, runs to steady state and
writes the complex amplitude on every coarse plane (`.field`) plus run facts (`.json`). The one-way model
(`src/optical_classifier/oneway.py`) and the solver share geometry, sampling points and sign conventions, so
their fields are compared directly. Score = accuracy on the 10,000 MNIST test digits, where the answer is
the detector with the most light. Inputs are 14 x 14 (2 x 2 mean-pooled MNIST), each pixel 2 coarse cells.

## 6. Phases, oracles, gates
**Phase 0 — Bootstrap (session 1).** Laptop env + tests; GitHub repo created and pushed; cluster facts
verified and recorded; `cluster_setup.sh init`; CPU env built; guard proven to refuse an over-budget
submission; `jobs/smoke_cpu.sbatch` passes (the test suite on a compute node). For GPU work: serving env
built, weights fetched, one GPU smoke job served a model and got an answer.
**Phase 1 — Solver.** Oracle: `python -m optical_classifier.verify empty|slab` errors fall with resolution
(4th order) and are below 1% at r=8; results identical for 1 and 8 ranks.
**Phase 2 — Honesty test.** Oracle: a table of one-way vs full-wave accuracy for a one-way design, with
the resolution and settling checks that show the full-wave number is converged.
**Phase 3 — A design that survives.** Iterate: improve the cheap model / fine-tune with the full solver;
each attempt is scored by the full-wave solver. Oracle: full-wave accuracy on unseen digits, with CI.
**Phase 4 — CARC.** Strong/weak scaling of wave3d, pixel-basis sweeps (196 solves give the exact
full-wave score on all 10,000 digits by linearity). Oracle: CSVs + plots in docs/scaling, job ids cited.
**Phase 5 — Report and page.** README report, page, slides. Gate: human approves before anything is
published beyond this repository.

## 7. Operating rules (non-negotiable)
1. Read CHANGELOG.md before doing anything. Pick up the next unfinished task in phase order.
2. Commit and push after every meaningful unit of work, from the laptop. Run `pytest tests/ -x -q`
   before every commit, under `set -o pipefail` when piping its output. Never commit code that breaks
   passing tests. Never commit large outputs, weights, or secrets. Check `git status` after every commit
   chain. **Never add AI attribution (`Co-Authored-By` trailers or "generated with" lines) to commits,
   PRs or releases.**
3. Every number you write in CHANGELOG.md or docs must come from a logged run; cite the log or stats
   path next to it. Never estimate a result in prose, and never write a number before the table that
   produces it exists.
4. Never change a scoring rule, threshold or prompt without a CHANGELOG entry with before/after evidence
   and the reason.
5. Expand tests as you go, across the distribution: positive and adversarial cases, resume tests for
   anything that checkpoints, one regression test per confirmed review finding.
6. All submissions go through `sbatch_guard.sh`. Report SUs used at the end of every session.
7. Heavy work only inside SLURM jobs. Jobs write to `$KIT_CLUSTER_ARTIFACTS` or `$KIT_CLUSTER_SCRATCH`,
   never into the clone. After changing a job script, cancel and resubmit anything still pending. Runs
   longer than one job chain themselves from `jobs/chained_template.sbatch` with `kit.chain` (deadline
   from SLURM's end time, atomic latest-complete pointer, DONE/STOP checked before serving a model).
8. Human gates: pull what the human needs into `artifacts/review/<gate>/`, write `gates/GATE_<n>.md`
   (what to look at, the question, how to approve), commit, tell the human, and continue with
   everything not blocked by that gate. A gate passes when the human explicitly approves in chat (record
   it in the file) or appends `APPROVED by Shresth Rana <YYYY-MM-DD>` as a line of its own
   (`kit.gates.gate_approved` checks exactly that; the "how to approve" instructions in the file must not
   count). Praise is feedback, not approval. Publishing always needs an explicit go, every time.
9. Do not declare any phase complete without its oracle passing and the evidence linked in CHANGELOG.md.
10. When something fails twice the same way, write the failed approach and why into CHANGELOG.md before
    trying a third approach. Future sessions must not retry dead ends.
11. Never block on the cluster: watch jobs in the background and do laptop work meanwhile.
12. Never delete a checkpoint, a ratings file or a gate file. Never force-push. Never run a destructive
    command on the cluster (`rm -rf`, `scancel` of jobs you did not start) without saying so first; ask
    the human before deleting anything that cannot be rebuilt.
13. After a burst of code and before the cluster spends SUs on it, run an adversarial multi-agent
    review and fix what it confirms (`docs/PLAYBOOK.md` §8).

## 8. Memory: CHANGELOG.md format
Top of file: `## Status` (current phase, next task, blockers, SUs used / cap, last job ids, the commit the
cluster clone is at, and a `NEEDS HUMAN:` line). Then dated entries, newest first, each with: Done
(with paths), Metrics (with paths), Failed approaches and why, Decisions, Pins (model ids/revisions,
package versions), Open questions for the human. Keep a running `## Known limitations` section and a
change-log table for scoring/prompt changes.

## 9. Git / GitHub (the laptop is the only writer)
The laptop clone is primary; it pushes to GitHub (private until the human makes it public) and to a bare
repository on the cluster, from which the cluster clone pulls; the cluster clone is a read-only mirror with push
URL `no_push`. `scripts/remote.sh` pulls `--ff-only`
before every remote command and refuses when the laptop is ahead of origin. Results that belong in git
come down via `scripts/pull_artifacts.sh` and are committed from the laptop. Branch `main` only unless
the human says otherwise. Conventional commit messages, no AI attribution.

## 10. Publishing
Results go to this repository and an interactive page; publish the page beyond the repository only on the human's explicit go.
For a Hugging Face dataset, `python -m kit.publish --folder <dir> --repo <user>/<name> --gate <gate file>`
is a dry run (file list and total size); it uploads only with `--go` and an approved gate, then checks
the result anonymously. It uses `HfApi.upload_folder` (huggingface_hub 2.3.0 has no `upload_large_folder`).

## 11. Getting artifacts to the laptop
Everything leaves the cluster by being pulled; nothing on the cluster initiates a transfer.
`scripts/pull_artifacts.sh all | path <scratch-subdir> | gate <n>`. A `gates/GATE_<n>.files` list names
paths relative to `$KIT_CLUSTER_ARTIFACTS` (or absolute, with an optional `/./` marker); the pull keeps
their structure and pulls nothing if one is missing. Run it yourself whenever a phase, gate or publish
needs files; never ask the human to rsync.

## 12. CSCI 596 "concepts applied"
Measure and document: strong scaling of the parallel stage (`jobs/bench_scaling.sbatch` on one node,
`jobs/bench_scaling_2node.sbatch` for the two-node point, `scripts/scaling_study.py`), throughput vs
GPUs for any model serving (`jobs/bench_vllm.sbatch`), wall time per pipeline stage, job chaining with
checkpoint/resume, and the visualisation pipeline. Every claim cites a CSV and a job.
Two-level parallelism: 3-D domain decomposition with halo exchange (MPI Cartesian topology) inside one
solve, and many independent solves (one per input pixel), four at a time as concurrent steps of one job. Finite differences for a wave
equation, absorbing boundaries, verification against analytic solutions, convergence order, strong and
weak scaling, bit-identical results across decompositions, and in-browser visualisation of the field.

## 13. Definition of done
1. `solver/wave3d` passes both verification cases at r=8 and is bit-identical across rank counts.
2. Strong and weak scaling measured on CARC, with plots and job ids.
3. The honesty test is reported with converged full-wave numbers.
4. At least one design method is shown to close (or is honestly shown not to close) the gap.
5. README.md is the one-minute version in the professor's format and docs/REPORT.md the complete report;
   every number in the report cites a log, and every number in the README is in the report.
6. The interactive page shows full-wave results and is linked from the README.
7. Slides exist. Everything is pushed; CHANGELOG.md is current.
