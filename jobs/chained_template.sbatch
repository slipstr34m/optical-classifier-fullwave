#!/bin/bash
#SBATCH --job-name=optical-classifier-fullwave-chain
#SBATCH --partition=gpu
#SBATCH --nodes=1
#SBATCH --ntasks=1
#SBATCH --cpus-per-task=8
#SBATCH --mem=48G
#SBATCH --gres=gpu:1
#SBATCH --constraint=a40|a100|l40s
#SBATCH --time=04:00:00
#SBATCH --output=/scratch1/%u/optical-classifier-fullwave/logs/%x-%j.out
# Template: a long GPU run as a chain of jobs ("links"). Each link serves the model, runs the project's
# controller against it, then resubmits itself through the guard with --dependency=afterany:<this job>
# and this link's own time limit, unless the run is DONE or STOPped.
#   arg 1    run name; the run directory is $KIT_CLUSTER_SCRATCH/runs/<name>. Later args go to MODULE.
#   MODULE   the controller, run as: $PY -m $MODULE --run-dir <dir> --server <url> --model <id> <args...>
#            It drives its units with kit.chain.run_units (src/kit/chain.py): resume after the newest
#            COMPLETE unit, never start a unit that cannot finish before the deadline, write DONE at
#            max_units (a smoke test is a small max_units, so it can never chain). MODULE=kit.chain is
#            a demo controller for trying the chain itself.
#   MODEL, TP as in jobs/gpu_vllm_template.sbatch (exported, so every link serves the same model).
# The chain ends on: $RUN/DONE (finished); $RUN/STOP (pause: touch it, the current unit finishes,
# nothing resubmits; delete it and resubmit by hand to resume); a non-zero exit (a crash never chains:
# fix it, resubmit, the run resumes from its newest complete unit); or a guard refusal (budget).
# DONE and STOP are checked BEFORE the model loads, so a link queued before the run stopped exits in
# seconds. One chain per run directory: check `squeue -u $USER` before resubmitting by hand.
# Keep the job name: the guard refuses names without the project prefix (budget.yaml job_name_prefix).
# If you copy this file, update SELF below: SLURM runs a copy of the script, so $0 is not its path.
# Cost: 8 CPU + 12 (48 GB) + 8 (1 GPU) = 28 SU/min -> at most 6,720 SU per 4-hour link, and EVERY link
#   costs that again: size max_units so the whole chain fits the budget (the guard sees one link at a time).
#   scripts/remote.sh 'MODULE=kit.chain scripts/sbatch_guard.sh -t 00:30:00 jobs/chained_template.sbatch demo --max-units 30 --unit-seconds 60'
#   scripts/remote.sh 'MODULE=mypkg.controller scripts/sbatch_guard.sh jobs/chained_template.sbatch run1 --max-units 100'
set -euo pipefail
SELF=jobs/chained_template.sbatch
RUN_NAME=${1:?usage: <run name> [controller args...]}; shift
case "$RUN_NAME" in *[!A-Za-z0-9._-]*|.*) echo "run name '$RUN_NAME': use letters, digits, '.', '_' or '-'"; exit 2;; esac
export MODEL=${MODEL:-Qwen/Qwen3-VL-8B-Instruct} TP=${TP:-1} MODULE=${MODULE:?set MODULE=<python module>}
cd "${SLURM_SUBMIT_DIR:-$(dirname "$0")/..}"
[ -f "$SELF" ] || { echo "SELF=$SELF does not exist in $(pwd): this link could not resubmit"; exit 2; }
. scripts/_kit_env.sh
RUN=$KIT_CLUSTER_SCRATCH/runs/$RUN_NAME
stopped() { for f in DONE STOP; do if [ -f "$RUN/$f" ]; then echo "$f: $(head -c 300 "$RUN/$f")"; return 0; fi; done; return 1; }
if why=$(stopped); then echo "run $RUN_NAME is stopped ($why): nothing to do, not resubmitting"; exit 0; fi
MODE=serve source scripts/job_env.sh
mkdir -p "$RUN"
echo "run=$RUN model=$MODEL rev=$(model_rev "$MODEL") tp=$TP module=$MODULE args=$*"
nvidia-smi --query-gpu=name,memory.total --format=csv,noheader || true
TP=$TP source scripts/serve_vllm.sh "$MODEL"
"$PY" -m "$MODULE" --run-dir "$RUN" --server "$VLLM_URL" --model "$MODEL" "$@"
stop_vllm
if why=$(stopped); then
  echo "run $RUN_NAME stopped ($why): not resubmitting"
else
  # this link's own limit (a 30-minute test chains as 30-minute links); SLURM tools run without conda's libs
  TL=$(slurm squeue -h -j "$SLURM_JOB_ID" -o %l 2>/dev/null || true)
  echo "resubmitting through the guard after job $SLURM_JOB_ID (time limit ${TL:-from the directives})"
  slurm scripts/sbatch_guard.sh --dependency=afterany:"$SLURM_JOB_ID" ${TL:+--time="$TL"} "$SELF" "$RUN_NAME" "$@" \
    || { echo "the guard refused the next link: the chain stops here"; exit 1; }
fi
echo "CHAIN_JOB_DONE"
