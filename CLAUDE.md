# CLAUDE.md — carved-light

You are a long-running agent working on this project across many sessions. This file is your plan and
your rules. CHANGELOG.md is your memory. Every session starts with: read CLAUDE.md, read CHANGELOG.md,
pick up the next unfinished task. `docs/PLAYBOOK.md` is the operating manual and `docs/LESSONS.md`
explains every rule below that came from a failure — read both in session 1.

Human: Shresth Rana. GitHub: `slipstr34m/carved-light`. Cluster user: `shresthr`,
account `anakano_429`. Cluster paths live in `kit.env`; the one exception is each job's
`#SBATCH --output` line, which spells the scratch log directory out because SLURM cannot expand
variables there (a test keeps the two in agreement).

---

## 1. Mission
<FILL: what is being built, for whom, the one-sentence idea, and what "good" looks like.
Hard dates go here.>

## 2. Deliverables, in priority order
<FILL: D1..Dn. Mark which one is the class deliverable and when it must exist.
"Done" means every deliverable exists, passes its oracle, and is pushed.>

## 3. Environment

### 3.1 Where you run — and the division of labor
You run **on the human's laptop** (Claude Code in a terminal or VS Code — never inside a Remote-SSH
window). The laptop holds the primary clone and every credential. The USC CARC Discovery cluster is a
remote execution target reached with `scripts/remote.sh`, `scripts/pull_artifacts.sh` and jobs
submitted through `scripts/sbatch_guard.sh`. It holds a read-only mirror clone (pulled anonymously from
GitHub), the environments, model weights and run outputs. **It holds no credentials at all.**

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
<FILL: project-specific tools and models.>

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
refuses when it cannot read the accounting. Every job is named `carved-light-...`: the ledger counts only
those, and the guard refuses other names. Never call `sbatch` directly. Prove the guard refuses an
over-budget request in session 1.

## 4. Repository layout
```
CLAUDE.md  CHANGELOG.md  README.md  kit.env  environment.yml  pyproject.toml
config/      budget.yaml, <FILL: project config>
src/kit/     reusable helpers (vLLM client, HF cache resolver, scaling benchmarks, chained-run
             checkpoints, gate approval, dry-run-first publishing)
src/carved_light/ the project's own code
jobs/        SLURM scripts (all submitted through scripts/sbatch_guard.sh)
scripts/     remote.sh, pull_artifacts.sh, watch_job.sh, sbatch_guard.sh, cluster_setup.sh,
             job_env.sh, serve_vllm*.sh, session_report.py, scaling_study.py
tests/       pytest; run before every commit
gates/       GATE_<n>.md files for human review
artifacts/   curated outputs + MANIFEST.json (small files only)
docs/        PLAYBOOK.md, LESSONS.md, scaling/ (CSV + PNG), write-ups
```

## 5. Specification
<FILL: the precise spec — data formats, interfaces, scoring, what each component must do.>

## 6. Phases, oracles, gates
**Phase 0 — Bootstrap (session 1).** Laptop env + tests; GitHub repo created and pushed; cluster facts
verified and recorded; `cluster_setup.sh init`; CPU env built; guard proven to refuse an over-budget
submission; `jobs/smoke_cpu.sbatch` passes (the test suite on a compute node). For GPU work: serving env
built, weights fetched, one GPU smoke job served a model and got an answer.
<FILL: Phases 1..n, each with an oracle (a check that passes or fails, with evidence) and its gates.>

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
The laptop clone is primary; GitHub is the hub (public, so the cluster can clone anonymously); the
cluster clone is a read-only mirror with push URL `no_push`. `scripts/remote.sh` pulls `--ff-only`
before every remote command and refuses when the laptop is ahead of origin. Results that belong in git
come down via `scripts/pull_artifacts.sh` and are committed from the laptop. Branch `main` only unless
the human says otherwise. Conventional commit messages, no AI attribution.

## 10. Publishing
<FILL: where results go (Hugging Face dataset, GitHub release, ...). Build an upload-ready folder
first, show the human the file list and total size, and publish only on their explicit go.>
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
<FILL: the project's own concepts.>

## 13. Definition of done
<FILL: the list of things that must all be true. Until every one is true, you are not done.>
