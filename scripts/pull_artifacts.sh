#!/usr/bin/env bash
# pull_artifacts.sh — the ONLY way files leave the cluster. The laptop pulls; the cluster never pushes,
# and nothing on the cluster ever commits (the laptop is the single writer of the repository).
#
#   scripts/pull_artifacts.sh all                 $KIT_CLUSTER_ARTIFACTS/ -> artifacts/
#   scripts/pull_artifacts.sh path <remote> [dst]  one cluster path (absolute, or relative to
#                                                  $KIT_CLUSTER_SCRATCH; symlinks followed) -> artifacts/review/<dst>/
#   scripts/pull_artifacts.sh gate <n>            exactly the paths listed in gates/GATE_<n>.files
#                                                  -> artifacts/review/gate<n>/
# GATE_<n>.files: one cluster path per line, files or directories ('#' comments and blank lines skipped).
#   relative  = relative to $KIT_CLUSTER_ARTIFACTS (where jobs write curated output; never the clone),
#               kept as is:      elite/fox/best.svg               -> review/gate<n>/elite/fox/best.svg
#   absolute  = kept below a '/./' marker if it has one, else in full:
#                                /scratch1/u/p/./runs/7/sheet.png -> review/gate<n>/runs/7/sheet.png
#   Directories come with their contents, same-named files in different directories never collide, and
#   if ANY listed path is missing on the cluster nothing is pulled (a gate is never reviewed on a
#   silently incomplete set).
# Keep artifacts/review/ gitignored; commit only small curated files (CSVs, plots, summaries).
set -euo pipefail
. "$(dirname "$0")/_cluster_ssh.sh"
REPO="$(cd "$(dirname "$0")/.." && pwd)"
# an array, never a string run through eval: a laptop path with a space must stay one argument
RSYNC=(rsync -avzL --partial -e "ssh $CLUSTER_SSH_OPTS")

mode="${1:-}"
case "$mode" in
  all)
    mkdir -p "$REPO/artifacts"
    "${RSYNC[@]}" "$CLUSTER_HOST:$KIT_CLUSTER_ARTIFACTS/" "$REPO/artifacts/"
    ;;
  path)
    src="${2:?usage: pull_artifacts.sh path <remote_path> [dst_name]}"
    case "$src" in /*) ;; *) src="$KIT_CLUSTER_SCRATCH/$src";; esac
    dst="$REPO/artifacts/review/${3:-$(basename "$src")}"
    mkdir -p "$dst"
    "${RSYNC[@]}" "$CLUSTER_HOST:${src%/}/" "$dst/"
    ;;
  gate)
    n="${2:?usage: pull_artifacts.sh gate <n>}"
    list="$REPO/gates/GATE_$n.files"
    [ -f "$list" ] || { echo "no $list (one cluster path per line)" >&2; exit 2; }
    dest="$REPO/artifacts/review/gate$n"
    SRCS=(); RELS=()
    while IFS= read -r line || [ -n "$line" ]; do
      line="${line#"${line%%[![:space:]]*}"}"; line="${line%"${line##*[![:space:]]}"}"   # trim
      case "$line" in ''|'#'*) continue;; esac
      case "$line" in /*) src="$line";; *) src="$KIT_CLUSTER_ARTIFACTS/$line";; esac
      case "$line" in */./*) rel="${line#*/./}"; src="${src%%/./*}/${src#*/./}";; *) rel="${line#/}";; esac
      case "/$rel/" in */../*|//) echo "bad entry '$line' in $list" >&2; exit 2;; esac
      while [ "${src%/}" != "$src" ]; do src="${src%/}"; done
      while [ "${rel%/}" != "$rel" ]; do rel="${rel%/}"; done
      SRCS+=("$src"); RELS+=("$rel")
    done < "$list"
    [ ${#SRCS[@]} -gt 0 ] || { echo "$list lists no paths" >&2; exit 2; }
    # one round trip: every path must exist before anything is copied
    q=""; for s in "${SRCS[@]}"; do q="$q $(printf '%q' "$s")"; done
    missing=$(ssh $CLUSTER_SSH_OPTS "$CLUSTER_HOST" "for p in$q; do [ -e \"\$p\" ] || echo \"\$p\"; done") \
      || { echo "ssh failed; nothing pulled" >&2; exit 1; }
    if [ -n "$missing" ]; then
      echo "missing on the cluster, so nothing was pulled:" >&2; printf '  %s\n' $missing >&2; exit 1
    fi
    for i in "${!SRCS[@]}"; do
      parent="$dest/$(dirname "${RELS[$i]}")"
      mkdir -p "$parent"
      "${RSYNC[@]}" "$CLUSTER_HOST:${SRCS[$i]}" "$parent/"      # a directory arrives with its contents
    done
    printf '%s\n' "${RELS[@]}" > "$dest/.pulled"
    echo "[pull_artifacts.sh] gate $n: ${#SRCS[@]} path(s) -> $dest"
    ;;
  *)
    echo "usage: scripts/pull_artifacts.sh all | path <remote> [dst] | gate <n>" >&2
    exit 2
    ;;
esac
echo "[pull_artifacts.sh] done: $mode ${2:-}"
