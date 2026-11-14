#!/usr/bin/env bash
# remote.sh — run a command on the cluster clone, always at the pushed commit.
#
#   scripts/remote.sh '<command...>'
#   scripts/remote.sh 'MODEL=org/name TP=2 scripts/sbatch_guard.sh jobs/x.sbatch arg'   # env vars go INSIDE the quotes
#
# Does: ssh (BatchMode) -> cd $KIT_CLUSTER_PATH -> git pull --ff-only -> print the short hash -> run.
# The clone is a read-only mirror (push URL = no_push): push from the laptop BEFORE calling this —
# the script refuses when the laptop is ahead of origin. Runs in a login shell so `module` works.
# The command runs inside a { } group so a failed pull stops everything even if the command has ';'.
# The group closes on its OWN line, so a command may end in a heredoc, a '# comment' or a '&'.
# Never put credentials in the command.
set -euo pipefail
. "$(dirname "$0")/_cluster_ssh.sh"

if [ $# -eq 0 ]; then
  echo "usage: scripts/remote.sh '<command...>'" >&2
  exit 2
fi

REPO="$(cd "$(dirname "$0")/.." && pwd)"
if git -C "$REPO" rev-parse --verify -q "origin/$KIT_BRANCH" >/dev/null 2>&1; then
  ahead=$(git -C "$REPO" rev-list --count "origin/$KIT_BRANCH..HEAD" 2>/dev/null || echo 0)
  if [ "$ahead" != "0" ]; then
    echo "remote.sh: laptop is $ahead commit(s) ahead of origin/$KIT_BRANCH — push first." >&2
    exit 3
  fi
fi

REMOTE_CMD="cd '$KIT_CLUSTER_PATH' && git pull -q --ff-only origin $KIT_BRANCH && echo \"[remote.sh] cluster HEAD=\$(git rev-parse --short HEAD) host=\$(hostname -s) \$(date '+%F %T')\" && {
$*
}"

# Some cluster ~/.bashrc files call `module` before it is defined in non-login shells; drop only that noise.
exec ssh $CLUSTER_SSH_OPTS "$CLUSTER_HOST" "bash -lc $(printf '%q' "$REMOTE_CMD")" \
  2> >(grep -v 'module: command not found' >&2)
