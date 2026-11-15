#!/usr/bin/env bash
# cluster_setup.sh — one-time cluster setup for a new project, run FROM THE LAPTOP (BatchMode ssh).
#
#   scripts/cluster_setup.sh facts      read-only: partitions, GPU and CPU node types + exact constraint
#                                       names, per-user QOS limits, queue priority factors, storage and
#                                       quotas, SU usage, modules, proxy vars (paste into the CHANGELOG)
#   scripts/cluster_setup.sh netcheck   1-CPU, 5-minute srun on `debug`: can compute nodes reach
#                                       huggingface.co / github.com / pypi.org / conda?
#   scripts/cluster_setup.sh init       create the kit.env directories (logs must exist BEFORE any job is
#                                       submitted, or SLURM cannot open --output), clone the repo
#                                       anonymously, and disable its push URL (the cluster never commits)
# Requires: the GitHub repo is public (anonymous clone) and pushed; kit.env filled in.
set -euo pipefail
. "$(dirname "$0")/_cluster_ssh.sh"
run() { ssh $CLUSTER_SSH_OPTS "$CLUSTER_HOST" "bash -lc $(printf '%q' "$1")" 2> >(grep -v 'module: command not found' >&2); }

case "${1:-}" in
  facts)
    run '
      echo "### partitions"; sinfo -s
      echo; echo "### gpu partition limits + SU billing weights"; scontrol show partition gpu | grep -E "MaxTime|TRES=|TRESBillingWeights"
      echo; echo "### GPU node types (count, gres, cpus, mem MB, features = --constraint names)"; sinfo -p gpu -h -N -o "%G %c %m %f" | sort | uniq -c
      echo; echo "### CPU node types on main (count, cpus, mem MB, features: a scaling series stays on one class)"; sinfo -p main -h -N -o "%c %m %f" | sort | uniq -c | sort -rn
      echo; echo "### debug partition nodes"; sinfo -p debug -N -o "%N %G %t %C %E"
      echo; echo "### per-user QOS limits (running TRES / running jobs / queued jobs)"; sacctmgr -n -P show qos format=Name,MaxTRESPU,MaxJobsPU,MaxSubmitPU 2>/dev/null | head -12
      echo; echo "### storage"; myquota 2>/dev/null || true
      echo; echo "### allocation SUs (myaccount drifts by tens of SU between calls: NOT a ledger; scripts/session_report.py is)"; myaccount 2>/dev/null || true
      echo; echo "### fair share (sshare RawUsage is half-life decayed: not a ledger either)"; sshare -u "$USER" -o Account,User,RawUsage,FairShare 2>/dev/null | head -5
      echo; echo "### what orders the queue: priority weights, then our pending jobs (age vs fair share) and their estimated starts"
      sprio -w 2>/dev/null | head -4; sprio -u "$USER" 2>/dev/null | head -6; squeue --start -u "$USER" 2>/dev/null | head -6
      echo; echo "### modules"; for m in conda cuda ffmpeg git; do echo "-- $m"; module spider $m 2>&1 | grep -E "^\s+$m/" | tail -4; done
      echo; echo "### proxy env on the login node"; env | grep -i proxy || echo none'
    ;;
  netcheck)
    run "srun --account=$KIT_ACCOUNT -p debug -n1 -c1 --mem=2G -t 00:05:00 bash -c 'echo node=\$(hostname); for u in https://huggingface.co https://github.com https://pypi.org/simple/ https://conda.anaconda.org/conda-forge/noarch/repodata.json; do echo \"\$u \$(curl -s -o /dev/null -m 20 -w %{http_code} \$u)\"; done; env | grep -i proxy || echo no-proxy-vars'"
    ;;
  init)
    run "set -e
      mkdir -p '$KIT_CLUSTER_PROJECT_ROOT' '$(dirname "$KIT_CLUSTER_CPU_ENV")' '$KIT_CLUSTER_ARTIFACTS' '$KIT_CLUSTER_SCRATCH/logs' '$KIT_CLUSTER_HF_HOME'
      if [ ! -d '$KIT_CLUSTER_PATH/.git' ]; then git clone -q '${KIT_CLUSTER_BARE:-https://github.com/$KIT_GITHUB_REPO.git}' '$KIT_CLUSTER_PATH'; fi
      cd '$KIT_CLUSTER_PATH' && git remote set-url --push origin no_push && git remote -v && git rev-parse --short HEAD
      ls -ld '$KIT_CLUSTER_ARTIFACTS' '$KIT_CLUSTER_SCRATCH/logs' '$KIT_CLUSTER_HF_HOME'"
    ;;
  *)
    echo "usage: scripts/cluster_setup.sh facts | netcheck | init" >&2; exit 2;;
esac
