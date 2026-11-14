# carved-light

<FILL: one paragraph — what this is and why it is interesting.>

**Status:** see `CHANGELOG.md`.

## Setup

```bash
export MAMBA_ROOT_PREFIX=~/micromamba   # put this in ~/.zshrc: without it micromamba looks inside its Homebrew prefix
micromamba create -y -n carved-light-dev -f environment.yml
micromamba run -n carved-light-dev pytest -q
```

Cluster work (USC CARC Discovery) goes through the kit scripts: `scripts/remote.sh`,
`scripts/sbatch_guard.sh` (budget guard), `scripts/watch_job.sh`, `scripts/pull_artifacts.sh`.
The full procedure is in `docs/PLAYBOOK.md`.

## Concepts applied (CSCI 596)

<FILL with measured numbers only, each citing its CSV/plot in `docs/scaling/` and the job that made it.>

## Reproduction

<FILL as results land: the commands and jobs that reproduce every committed result.>

## License

Code: MIT.
