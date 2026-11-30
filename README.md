# Full-Wave Verification of an Inverse-Designed Optical Classifier

**A block of clear plastic that reads handwriting with light, and a parallel full-wave simulation that checks
whether it really would.**

![A handwritten 2 and a handwritten 7 go into the block as light; the light flows through the block and the detector with that digit lights up. Underneath: 91.5% right on 10,000 digits it never saw; 196 full-wave simulations; 69 million grid cells in each, run on USC's CARC cluster](docs/figures/hero.webp)

*A handwritten digit goes in as a pattern of light, pockets carved into a block of polymer bend it, and the
brightest of ten detectors is the answer. Simulated, not printed: this is the full-wave solver's light, recorded
from the project's page. **[Draw your own digit at shresthrana.com/light](https://shresthrana.com/light).***

**Problem.** A block of transparent material can classify images with nothing electronic in it [1, 2]. When it is
many wavelengths across, it is designed with a cheap model in which light only travels forward, because simulating
the full wave (the wave equation on a grid, reflections included) is expensive.

**However.** The cheap model leaves out reflections, mishandles light at steep angles [5, 6], and rests on choices
it cannot check against itself. If it is wrong, the block that gets printed does not work, and nothing in the
design loop says so.

**We find.** A block designed on a laptop reads 91.5% of 10,000 unseen handwritten digits in the full-wave solver
written for this project (C and MPI, 69 million grid cells), where its cheap model promised 91.7%. Getting there
took the solver: it caught an early design that would have failed and showed what to repair in the cheap model.

**So what.** The expensive solver earns its cost as a referee: it says which cheap model to trust and corrects it
where it is off. Design stays on a laptop, plus 196 cluster runs per check.

USC CSCI 596 (Scientific Computing and Visualization), Fall 2026, final project. This is the one-minute version.
The [full report](docs/REPORT.md) has every table and the source of every number.

## Method

1. **Design, on a laptop.** Gradient descent on the block's 131,072 voxels, each one polymer or pocket, through the
   cheap model (PyTorch, 1 to 45 minutes).
2. **Referee, on the cluster.** `solver/wave3d.c`: the scalar wave equation with 4th-order finite differences, in C
   and MPI with a 3-D domain decomposition and halo exchange.
3. **Score.** Waves add up, so 196 solves, one per pixel of the 14 × 14 input, give the solver's answer for all
   10,000 test digits (about 75 minutes on 32 cores of USC's CARC cluster).
4. **Repair.** Fix what the referee shows to be wrong in the cheap model, then design and score again.

## Verification

<img src="docs/figures/verification.png" width="560" alt="Error of the solver against exact solutions at 4, 6 and 8 grid cells per half wavelength, for empty space, a solid block and a solid block with one lit pixel, with a 4th-order reference line">

On seven layered test blocks with exact solutions, the solver's field at the detectors is within 0.7 to 2.2% at the
resolution used for every score, 6 cells per half wavelength (6.7% for a single lit pixel, the hardest). From 4 to
6 cells the error falls at order 3.2 to 3.8, against the method's 4. A test block gives the same bytes on 1, 8, 27,
64 and 128 processes.

## Scaling

![Strong scaling: speedup on 1 to 64 processes for 69 million cells, against the ideal and the node's memory-bandwidth limit. Weak scaling: parallel efficiency on 1, 8, 27 and 64 processes at 20.5 million cells per process](docs/figures/scaling.png)

Measured on one 64-core node of USC's CARC cluster. The dotted line is the node's memory-bandwidth limit, found by
running 64 separate copies of the solver at once: one process alone has a whole memory domain to itself, 64
processes share eight.

- **Strong scaling** (69 million cells): 13 times faster on 64 processes than on one, which is 83% of that limit.
- **Weak scaling** (20.5 million cells per process): 76% of that limit on 64 processes.

Two nodes, other problem sizes and where the time goes are in the [report](docs/REPORT.md#parallel-behaviour).

## Results

![Six designs: the share of 10,000 unseen test digits read correctly, as the cheap model promised and as the full-wave solver measured. Design 1: 90.2 promised, 21.7 measured. Design 6: 91.7 promised, 91.5 measured](docs/figures/verdict.png)

1. **It works.** Design 6 reads 91.5% of 10,000 unseen digits in the full-wave solver, and its cheap model promised
   91.7%. With air in the pockets, design 4 reads 87.4% (86.6% from a second random start) and design 5, after one
   round of correction by the solver, 89.1%.
2. **What the solver caught.** Design 1 read 21.7% where its cheap model promised 90.2%. Mainly two things were
   wrong in that model: the material it assumes the light travels in (fixed in design 2) and how coarsely it
   samples the voxels' sharp edges (design 4). Design 3 fixes a third, smaller one.
3. **What was not the cause.** Reflections: they are 7 to 10% of the light in every block, and the repaired model
   still has none.
4. **Why water.** Design 6 is the version a printer could plausibly make: 98% of its pocket volume connects to the
   outside, so it can be rinsed and filled.
5. **How sure.** Counting every close call as wrong, then as right, design 6 reads 90.5% to 92.7%. Designs 1 and 2
   were scored with the solver's first version.

## Try it

**[shresthrana.com/light](https://shresthrana.com/light)**: draw a digit, and the full-wave solver's light carries
it through the block. The page (`page/`) is drawn from the solver's fields, not from a model made for the web.

## Not done yet

- A real block. Everything here is simulation: one colour of light, no polarisation, perfectly clear materials.
- More random starts per design (all but one were designed once), designs 1 and 2 again with the current solver,
  and a scoring run on a finer grid.
- The solver's exact gradient inside the design loop: its backward run is built and verified, the training loop on
  the cluster is not. And a rule that every pocket connects to the outside.

## Where things are

| Where | What |
|---|---|
| [docs/REPORT.md](docs/REPORT.md) | the full report: device, solver, verification, scaling, every result table, the page, how the work was checked |
| [solver/wave3d.c](solver/wave3d.c) | the full-wave solver (C, MPI), with its backward run for exact gradients |
| [src/optical_classifier/](src/optical_classifier/) | the cheap models, the design loop, scoring and verification (Python, PyTorch) |
| [jobs/](jobs/), [docs/scaling/](docs/scaling/), [docs/cluster/](docs/cluster/) | cluster jobs, the scaling study's data and charts, cluster logs |
| [artifacts/](artifacts/) | the result files the scores, tables and charts are made from |
| [page/](page/) | the interactive page, its checks, and the recorder of the animation above |
| [docs/review/](docs/review/) | the review of the first version: 35 findings, all confirmed; the fixes are in the changelog |
| [CHANGELOG.md](CHANGELOG.md) | what was done, what failed and why, day by day |

## Reproduce

```bash
make -C solver                                    # needs an MPI compiler (mpicc)
export PYTHONPATH=$PWD/src
PY="uv run --no-project --with numpy --with torch --with scipy --with matplotlib python"
$PY -m optical_classifier.verify slab5 6 4              # one exact-answer check: case, resolution, processes
$PY -m optical_classifier.design runs/design/demo --nlo 1.0 --up 3 --sub 2 --soft-up 3 --soft-sub 2 --device mps
$PY -m optical_classifier.honesty runs/design/demo 6 0 2 4     # two digits through the full solver (about a minute each)
$PY scripts/report_tables.py                      # the report's tables, from the committed result files
uv run --no-project --with pytest --with numpy --with pyyaml --with torch --with matplotlib pytest tests -q
```

`data/` holds MNIST as raw bytes (`train_x28.u8`, `test_x28.u8`, `train_y.u8`, `test_y.u8`: 28 × 28 unsigned
bytes per image, one byte per label); it is not committed. MNIST is by LeCun, Cortes and Burges, CC BY-SA 3.0.
Versions used: torch 2.15.0, numpy 2.5.4, Open MPI 5.0.10 with Apple clang 21 on the laptop, gcc 13.3.0 with
Open MPI 5.0.5 on the cluster. Cluster jobs are in `jobs/wave3d_*.sbatch` and go through the kit's budget guard.

## What was already known

None of the ingredients is new; the references are from a literature search made during the project's review
(pages opened are listed in [docs/review/science_S6.txt](docs/review/science_S6.txt)).

- Passive media that sort handwritten digits by scattering light: diffractive networks of thin masks in free
  space [1], and an inhomogeneous medium designed directly with a full-wave solver and the adjoint method, in 2-D
  and for a 4 × 4 × 6 wavelength 3-D medium [2]. Printed versions exist [3, 4].
- Beam-propagation (multi-slice) models can be trained by back-propagation [7]; they mishandle highly oblique
  scattering and omit back-scattering [5, 6, 8]; and their reference index must represent the medium the light is
  actually in [9]. Finding 2 above is that last, textbook point, measured on a classifier.
- For diffractive networks, reflections between layers are negligible at low index and substantial at high index
  [10]. Full-wave adjoint design of printed polymer volumes has been done at smaller sizes [11].
- Scoring every input from one solve per input pixel is the transmission-matrix idea [12].

Not found in that search (which was short, so this is not a claim of novelty): a full-wave referee test over a
whole 10,000-digit test set for a two-material block of half-wavelength cells, 32 × 32 × 16 wavelengths, across
material contrasts, with the size of each of the cheap model's errors measured.

## References

1. Lin et al., *Science* 361, 1004 (2018): diffractive deep neural networks.
2. Khoram et al., arXiv:1810.07815 (2019): nanophotonic media for neural inference, designed with full-wave FDFD and the adjoint method.
3. Dinc, Lim, Kakkava, Moser and Psaltis, *Nanophotonics* 9, 4173 (2020): volume elements designed with beam-propagation learning and printed by two-photon polymerisation.
4. Goi et al., *Light: Science & Applications* 10, 40 (2021): nano-printed perceptrons.
5. Chen, Ren, Liu, Chowdhury and Waller, *Optica* 7, 394 (2020): multi-slice models and their failure for oblique and backward scattering.
6. Lim et al., *Light: Science & Applications* 8, 82 (2019).
7. Kamilov et al., *Optica* 2, 517 (2015): training a beam-propagation model by back-propagation.
8. Schmidt et al., *Optics Express* 24, 30188 (2016): beyond the thin-element approximation.
9. Scarmozzino, Gopinath, Pregla and Helfert, *IEEE J. Sel. Top. Quantum Electron.* 6, 150 (2000): beam-propagation methods and the reference wavenumber.
10. Lou et al., *Optics Letters* 48, 219 (2023): reflections in diffractive networks at low and high index.
11. Roberts et al. (2023), PMC10183040: full-wave adjoint design of printed mid-infrared polymer volumes; what two-photon printing can and cannot make.
12. Popoff et al., *Physical Review Letters* 104, 100601 (2010): the optical transmission matrix.

Built on [carc-workflow-kit](https://github.com/slipstr34m/carc-workflow-kit). MIT licence.
