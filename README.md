# Full-Wave Verification of an Inverse-Designed Optical Classifier

**A block of clear plastic that reads handwriting with light, and a parallel full-wave simulation that checks
whether it really would.**

USC CSCI 596 (Scientific Computing and Visualization), Fall 2026, final project. Work in progress: what was done,
what failed and what is still open is logged in [CHANGELOG.md](CHANGELOG.md).

![One handwritten 7 going through the block, in the full-wave simulation: stencil, side view of the light, detector plane, detector shares](docs/figures/hero.png)

*A handwritten 7 is a stencil in a beam of light. The light crosses a block of polymer with water-filled pockets
carved into it, and the brightest of ten detectors gives the answer. Everything shown is the full-wave simulation
written for this project, for block c32_water, which reads 91.5% of 10,000 unseen digits. An [interactive
page](#the-interactive-page) replays the design of this block and reads digits you draw.*

## Abstract

**Problem.** A passive block of transparent material can classify images: light carrying the picture is bent by
the block's internal structure onto one of ten detectors, and nothing electronic does the recognising [1, 2].
Blocks many wavelengths across are designed with cheap one-way models of light (beam propagation), because
simulating the full wave is expensive.

**However.** One-way models leave out reflections, are known to mishandle light travelling at steep angles
[5, 6], and rest on choices the model cannot check against itself. Whether a designed block still works can only
be settled by a full-wave simulation of the whole volume: here 69 million grid cells and about 3,000 time steps
for each of 196 inputs.

**We find.**

1. *The referee.* A scalar full-wave solver (C and MPI, 3-D domain decomposition) that is within 1.6% of exact
   answers for thin layered test blocks at the working resolution (2.2% for a solid block as thick as the
   device), and whose output is byte-for-byte the same for every way of dividing the block among processes.
   On a 64-core node it reaches 83% of the node's measured ceiling, which is set by memory bandwidth, not by
   the number of cores.
2. *The verdict.* Scored by the solver on all 10,000 MNIST test digits: a block designed with the
   thin-mask-in-air model of diffractive networks drops from 90.2% to 21.7%. With the model's reference medium
   set to polymer, a low-contrast block (polymer against n = 1.40) keeps 90.0% of its 91.2%, and an air-pocket
   block drops from 88.0% to 68.6%.
3. *The causes.* For the air-pocket block the two that change decisions are the reference medium and how finely
   the model samples the sharp edges of the cells. With 3 × 3 samples per cell the cheap model gives the solver's
   answer on 87% of digits (72% before) and predicts how much light arrives, still with no reflections in it.
4. *The repair.* An air-pocket block designed with that refined model, with no full-wave solve in the design
   loop, reads 87.4% of the digits in the full simulation (its own model promised 90.3%): the gap between promise
   and measurement falls from 19 points to 3. One correction round, in which the cheap model is anchored to the
   solver's fields and trusted only for the change, lifts it to 89.1% (predicted 89.4%). A block whose pockets
   hold water instead of air, the version a printer could make, reads 91.5% (promised 91.7%).

**So what.** The full solver earns its cost as a referee and as an anchor: it shows which cheap model can be
trusted and corrects it where it is off, so design stays at laptop cost (26 to 45 minutes on a laptop GPU) plus one
196-solve sweep per correction. Its backward run, which gives the exact gradient for every cell, is built and
verified for the part that correction rounds cannot reach.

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

## The device

| | |
|---|---|
| Input | 14 × 14 image (MNIST, 2 × 2 averaged), each pixel one wavelength wide, as a grey-level stencil in the beam |
| Block | 64 × 64 × 32 cells of half a wavelength (32 × 32 × 16 wavelengths); each cell is polymer (n = 1.5) or a second material |
| Second material | air (n = 1.0), or a liquid that fills the pockets (tried: n = 1.45, 1.40, 1.33 = water, 1.30); the gaps in front of and behind the block are air in every case |
| Output | ten detectors, 4 wavelengths square, 12 wavelengths behind the block; the brightest is the answer |
| Design | gradient descent on the 131,072 cells (1,400 steps): 1 to 3 minutes on a laptop with one sample per cell, 26 to 45 minutes with the refined model on the laptop's GPU |

How real is it? The light is modelled as one colour without polarisation (the scalar wave equation); polarised
light is not attempted here. Half-wavelength cells are printable by two-photon lithography for mid-infrared light
(about 4 µm wavelength: 2 µm cells, a 128 × 128 × 64 µm block) and not for visible light [11]. A printer leaves
liquid resin in every pocket, which can only be washed out, and replaced by air or another liquid, if the pocket
connects to the outside. Most of the pocket volume of the low-contrast blocks is one connected network, so
filling the pockets with a liquid is plausible; a large part of the air blocks' pocket volume is sealed in:

| block | pockets, share of the block | separate pockets | largest pocket, share of pocket volume | sealed inside the polymer |
|---|---|---|---|---|
| a0 (air, first design model) | 7.1% | 200 | 18% | 38% |
| b_nlo1.00 (air) | 6.2% | 260 | 20% | 40% |
| c32_air (air, refined design model) | 6.8% | 127 | 42% | 14% |
| b_nlo1.30 | 9.1% | 79 | 74% | 9% |
| b_nlo1.40 | 11.9% | 26 | 90% | 4% |
| b_nlo1.45 | 12.8% | 22 | 93% | 5% |
| c32_water (water, refined design model) | 8.5% | 29 | 91% | 2% |

Source: `artifacts/scores/pocket_connectivity.json` (`scripts/pocket_connectivity.py`). The design has no
connectivity constraint yet.

Where the pockets are (`artifacts/scores/block_anatomy.json`, `scripts/block_anatomy.py`): the water-pocket block
has 11,072 pocket cells, 57% of them straight behind the stencil, which covers 19% of the cross-section, and 17 in
the absorbing frame at the sides. A third of the cells within 8 cells of the axis are pockets, against 5% at 20 to
24 cells out. By depth, pockets are 9% of the first layer, 7% of the middle one and 12% of the last. The air-pocket
blocks spread their pockets more evenly across the beam (33 to 39% behind the stencil) and carve hardest at the
exit face (14 to 17% of the last layer). Absorption is left out as well: every material is treated as perfectly clear, which
real polymers and liquids are not (water in the mid-infrared, for one).

## The solver (`solver/wave3d.c`)

- Scalar wave equation driven at one frequency until it settles; 4th-order finite differences in space
  (13-point stencil), leapfrog in time; absorbing layers on all sides.
- The time step and each material's update coefficient are chosen so the numerical wavelength is exact along the
  grid axes in every material.
- MPI with a 3-D Cartesian decomposition, a halo of two cells and six face exchanges per step. A cell's
  arithmetic depends only on its position, and the build forbids re-association and fused multiply-add
  (`-ffp-contract=off`, no `-ffast-math`), so the output is byte-identical for every decomposition. With
  `-ffast-math` it was not: the vectorised part of a row and its leftover cells rounded differently.
- A sheet source launches exactly the input field of the cheap model, the block's faces lie on the planes where
  both models report the field, and the output is sampled on the cheap model's grid, so the two are compared
  field for field on every plane.

### Verification

Error of the field on the detector plane against the exact answer (relative L2, central region), by resolution
r = fine cells per half wavelength. Every test block is uniform sideways, so the exact answer is a
transfer-matrix calculation per plane wave, reflections included, and the input is not uniform.

| case (exact answer: transfer matrices) | r = 4 | r = 6 | r = 8 | inside the block, r = 6 | cheap model A | cheap model B |
|---|---|---|---|---|---|---|
| empty space | 3.10% | 0.66% | 0.36% | 0.71% | 3.0% | 27.3% |
| polymer slab, 3 wavelengths (reflections cancel in transmission) | 5.43% | 1.20% | 0.49% | 1.93% | 25.6% | 4.8% |
| polymer slab, 2.5 wavelengths (reflections do not cancel) | 5.18% | 1.43% | 0.76% | 2.75% | 27.2% | 9.2% |
| slab of the second material, n = 1.3 | 4.27% | 0.92% | 0.43% | 1.13% | 19.8% | 10.2% |
| polymer with three air layers inside | 5.58% | 1.53% | 0.75% | 1.24% | 21.0% | 18.5% |
| solid 16-wavelength block, real geometry, patterned input | 10.30% | 2.17% | 0.75% | 2.44% | 61.0% | 5.1% |
| solid 16-wavelength block, one input pixel | 28.26% | 6.67% | 3.67% | 5.52% | 117.6% | 7.4% |

Source: `artifacts/verify/*.verify.json` (`python -m optical_classifier.verify <case> <r>`); the table is printed by
`scripts/report_tables.py verify`. Reading it:

- The error falls with resolution as the method predicts until about 0.4%, where the comparison itself stops: the
  solver's box has absorbing walls and the exact answer is for open space (the launched field already differs by
  0.3%).
- At the working resolution, r = 6, thin blocks are within 1.6% on the detector plane and within 2.8% inside the
  block. Error grows with thickness: light at an angle accumulates a direction-dependent phase error, and a
  single input pixel sends more of its light at steep angles than a whole image does (6.7% at r = 6).
- The cheap models are scored on the same cases (last two columns; their error does not depend on r). Model A
  (air between thin masks) is far off whenever there is polymer; model B (polymer) is far off only in empty
  space, and 5 to 18% off where the reflections it leaves out matter.

On real devices the field is less accurate than on these test blocks. For block a0 and one digit, between r = 6
and r = 8 (both settled for 200 periods) the detector-plane field differs by 8.5%, while each detector's share of
the light moves by at most 0.004. At the sweeps' setting (r = 6, 90 settling periods) the field differs from that
reference by 11% and the shares by at most 0.006 (`artifacts/convergence/a0_digit0.json`, made with the first
version of the solver). So classification-level results are robust at r = 6 and field-level statements are good
to about 10%.

### Parallel behaviour

Measured on one 64-core node of the CARC Discovery cluster (two AMD EPYC 7513 processors, 8 memory domains of 8
cores each; gcc 13.3, Open MPI 5.0.5; one process pinned per core, in core order). Job 14255346; the
69-million-cell points run for 8 to 12 s on 1 to 4 processes and for about 21 s on 8 to 64, and are medians of
three runs that agree within 1.3%.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/scaling/strong_14255346_dark.png">
  <img src="docs/scaling/strong_14255346_light.png" alt="Cell updates per second against the number of processes for three problem sizes, in total and per process, with the node's ceiling marked">
</picture>

The 69-million-cell problem (r = 6, the working resolution):

| processes | cell updates per second | speed-up over 1 | share of the ceiling for that many cores (3.56e8 each) |
|---|---|---|---|
| 1 | 1.41e9 | 1.0× | (one process alone is not limited by memory) |
| 2 | 2.35e9 | 1.7× | |
| 4 | 2.66e9 | 1.9× | |
| 8 | 2.53e9 | 1.8× | 89% |
| 16 | 4.91e9 | 3.5× | 86% |
| 32 | 9.18e9 | 6.5× | 81% |
| 64 | 18.91e9 | 13.4× | 83% |

- **The limit is memory, not cores.** One process alone updates 1.41 billion cells per second. With this pinning
  the first 8 processes share one memory domain, and together they deliver no more than 2.7 billion: that
  domain's memory channels are saturated (each cell update moves about 13 bytes). From there the throughput
  follows the number of memory domains in use: 4.9, 9.2 and 18.9 billion on 16, 32 and 64 processes.
- **Against what the node can do, the solver reaches 83%.** The ceiling is measured, not assumed: 64 separate
  one-process runs at once, exchanging nothing, total 22.8 billion updates per second (3.56e8 per core). One
  69-million-cell problem on 64 processes reaches 18.9 billion, 83% of it; the 164-million-cell problem 71%.
  The speed-up over one process, 13.4×, says more about how fast one process is with a memory domain to itself
  than about the parallel code.
- **A cache effect.** The smallest problem on 64 processes leaves 320,000 cells per process, which fit in cache:
  40 billion updates per second, 1.75 times the memory-bound ceiling.
- **Weak scaling** (20.5 million cells per process, on 8, 27 and 64 processes): 3.14e8, 2.89e8 and 2.69e8 updates
  per second per process, which is 88%, 81% and 76% of the per-core ceiling.
- **The shape of the cut matters.** On 64 processes: 4 × 4 × 4 blocks 18.9 billion, 8 × 8 pencils 12.6, 16 × 4
  pencils 11.1, 64 slabs 7.6. A slab is 7 cells thick against 2 cells of halo on each side.
- **The answer does not depend on any of this.** The same bytes come out on 1, 8, 27 and 64 processes and for
  three ways of cutting, compared on non-zero data (`CORRECT` lines of `docs/cluster/scaling_14255346.log`).

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/scaling/time_14255346_dark.png">
  <img src="docs/scaling/time_14255346_light.png" alt="Share of a process's time spent updating cells, in MPI calls and copying halo cells, for 1 to 64 processes">
</picture>

On 64 processes about half of a process's time is no longer spent updating cells. A run with a barrier before
each exchange splits the rest: 57% updating, 8% copying halo cells, 20% moving them, 15% waiting for neighbours.
The waiting comes from imbalance: in the ordinary 64-process run the update time per process ranged from 7.0 to
14.4 s (11.2 to 15.0 s in the barrier run). Its cause has not been
tested (sub-domains that lie in the absorbing layers do more arithmetic per cell, and memory domains are not
equally loaded).

Source: `docs/scaling/scaling_14255346.csv` (every run), `docs/scaling/scaling_14255346.json` (the summary), both
made by `scripts/figures.py scaling 14255346` from `artifacts/scaling/14255346/`. Earlier smoke job 14255170 on a
Xeon node: the kernel is vectorised (5.35e8 updates per second on one core, 1.53e8 with vectorisation off, 5.53e8
with `-ffast-math`, so strict arithmetic costs 3%).

Three further measurements (job 14259557, two nodes of the same type; `docs/cluster/scaling2_14259557.log`):

| 69-million-cell problem | packed into one memory domain | one process per memory domain |
|---|---|---|
| 2 processes | 2.35e9 | 2.73e9 |
| 4 processes | 2.66e9 | 5.06e9 |
| 8 processes | 2.53e9 | 8.47e9 |

- **Placement confirms the memory limit.** With one process per memory domain, 8 processes run 6.0 times faster
  than one, against 1.8 times when packed into a single domain.
- **Two nodes.** On 128 processes the 69-million-cell problem reaches 63 billion updates per second, 3.3 times the
  one-node figure: at 540,000 cells per process it is again partly in cache. The 164-million-cell problem reaches
  26.7 billion (1.65 times one node), and the weak-scaling series continues to 125 processes at 2.50e8 per
  process, 93% of the 64-process value. The same bytes come out on 128 processes across two nodes as on one
  process.
- **The faster kernel scales worse.** The first version of the solver ran the same series, before the review's
  fixes went in (job 14246622, short runs): 3.43e8 updates per second on one process and 14.0e9 on 64, a speed-up of 41. The
  current kernel is 4.1 times faster on one process and 1.35 times faster on 64, and its speed-up is 13: a slow
  kernel hides the memory limit and flatters the scaling curve.

## Results

### Scores on all 10,000 test digits

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/figures/finding_dark.png">
  <img src="docs/figures/finding_light.png" alt="For each block, the share of 10,000 unseen digits read correctly: what the cheap design model promised against what the full simulation measured">
</picture>

The solver is linear in the input, so one solve per input pixel (196) gives the detector fields of every digit,
with no sampling error. What remains is the solver's own error; "close calls" are digits whose top two detectors
differ by less than 0.006 of the detector light, and the column shows the score if every one of them went wrong
or right.

| block | second material | designed with | cheap model's own score | full simulation | if every close call went wrong / right | same answer | light on detectors: cheap → full |
|---|---|---|---|---|---|---|---|
| a0 | air | model A: air between thin masks, first implementation | 90.2% | **21.7%** | 19.7% to 32.1% | 22.4% | 10.4% → 7.0% |
| b_nlo1.00 | air | model B: polymer, first implementation | 88.0% | **68.6%** | 66.3% to 73.5% | 71.4% | 18.1% → 8.1% |
| b2_air | air | model B: polymer, side walls absorbing | 88.6% | **73.2%** | 70.2% to 78.1% | 75.4% | 13.3% → 7.9% |
| c32_air | air | model C: polymer, 3 × 3 samples per cell | 90.3% | **87.4%** | 85.9% to 89.5% | 93.8% | 8.8% → 9.9% |
| c32_air_s1 | air | model C again, from a different random start | 90.0% | **86.6%** | 85.5% to 88.7% | 93.0% | 9.0% → 9.7% |
| c34_air | air | model C with 4 sub-steps per layer instead of 2 | 91.0% | **86.3%** | 84.8% to 88.6% | 91.4% | 11.7% → 10.9% |
| c32_air_ft1 | air | c32_air after one correction round (124 cells changed) | 89.4% (corrected model) | **89.1%** | 87.7% to 90.8% | 94.4% | 8.7% → 10.0% |
| b_nlo1.40 | n = 1.40 | model B: polymer, first implementation | 91.2% | **90.0%** | 89.0% to 91.3% | 97.0% | 23.4% → 20.2% |
| c32_water | water, n = 1.33 | model C: polymer, 3 × 3 samples per cell | 91.7% | **91.5%** | 90.5% to 92.7% | 97.1% | 17.4% → 17.4% |

Source: `artifacts/scores/<block>_r6.json` (`python -m optical_classifier.basis score`), from cluster jobs 14246745,
14246746 and 14246747 (first version of the solver), and 14256700 (c32_air), 14256840 (b2_air), 14258694
(c32_water), 14259430 (c32_air_ft1), 14261471 (c32_air_s1) and 14261195 (c34_air) with the second version; all at
r = 6 with 90 settling periods. For
c32_air_ft1 the "same answer" and light columns compare with the uncorrected model C, whose own score for that
block, 90.1%, is what the chart shows. The sampling interval on each full-simulation score is ±0.9 points or less; the close-call
column is the larger uncertainty. Rebuilding 14
digits that were also simulated directly reproduces their detector shares to 0.00005
(`artifacts/scores/basis_vs_direct.json`).

For air pockets the ladder is 21.7%, 68.6%, 73.2%, 87.4%, 89.1%: the first three rungs each fix one thing in the
cheap model (the reference medium; the side walls of the gaps; the sampling of the cell edges, which came together
with two sub-steps per layer, a change the table below shows does not move the answers) and the last is a
correction round (below).

How much of this is luck? The refined-model block was trained twice, from two random starts, and scored 87.4%
and 86.6%: run-to-run variation is about a point. So the three big steps of the ladder are far outside it; the
variant with finer steps in the cheap model (86.3%) is not distinguishable from the two-sub-step design, and it
over-promised more (91.0%); and the 1.6 points gained by the correction round were measured once, on one block,
and are about twice the spread between the two seeds. All other blocks have one training run each.

### Which digits fail

One accuracy figure hides how the failed blocks fail. Share of each digit read correctly in the full simulation:

| block | all digits | 0 | 1 | 2 | 3 | 4 | 5 | 6 | 7 | 8 | 9 | answers given most and least often |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| a0 (air, model A) | **21.7%** | 0% | 67% | 3% | 0% | 78% | 19% | 0% | 5% | 28% | 12% | 1: 3,996 times; 0: 5 times |
| b_nlo1.00 (air, model B) | **68.6%** | 72% | 94% | 88% | 12% | 74% | 58% | 88% | 91% | 65% | 41% | 7: 1,916 times; 3: 126 times |
| b2_air (air, absorbing gaps) | **73.2%** | 80% | 97% | 75% | 53% | 58% | 87% | 91% | 77% | 33% | 78% | 1: 1,538 times; 8: 369 times |
| c32_air (air, refined model) | **87.4%** | 85% | 97% | 85% | 79% | 84% | 90% | 96% | 91% | 86% | 79% | 6: 1,202 times; 3: 854 times |
| c32_air_s1 (second random start) | **86.6%** | 97% | 97% | 90% | 85% | 84% | 88% | 94% | 76% | 60% | 93% | 9: 1,269 times; 8: 618 times |
| c34_air (4 sub-steps) | **86.3%** | 94% | 98% | 86% | 74% | 75% | 88% | 94% | 95% | 91% | 68% | 7: 1,373 times; 4: 760 times |
| c32_air_ft1 (corrected once) | **89.1%** | 95% | 93% | 87% | 88% | 92% | 86% | 91% | 88% | 85% | 85% | 2: 1,107 times; 5: 844 times |
| b_nlo1.40 (liquid, n = 1.40) | **90.0%** | 97% | 98% | 89% | 88% | 90% | 85% | 95% | 87% | 84% | 85% | 1: 1,154 times; 5: 847 times |
| c32_water (water) | **91.5%** | 97% | 98% | 88% | 90% | 91% | 87% | 95% | 93% | 89% | 84% | 1: 1,158 times; 5: 829 times |

Source: `artifacts/scores/per_class.json` (`scripts/per_class.py`, from the per-digit answers that the scorer
saves; it stops unless they reproduce the scores above).

- The block designed with model A does not misread at random. It answers 1 for 3,996 of the 10,000 digits, 8 for
  2,024, 4 for 1,789 and 5 for 1,578, and detector 0 is the answer five times: it has collapsed onto four detectors.
- The first polymer-model block reads threes 12% of the time, although its own design model reads them 84% of the
  time, and detector 3 is the answer for only 126 digits.
- Two random starts that differ by 0.8 points overall differ far more digit by digit: eights 86% against 60%,
  sevens 91% against 76%, nines 79% against 93%. The weak digit is already in the design: the second start's own
  model reads eights 74% of the time.
- The water-pocket block is weakest on nines (84%); no digit is below that.

### Which cheap model can be trusted

Each cheap model is asked to predict what the solver says about the same finished block, over all 10,000 digits.
For the air-pocket block b_nlo1.00 (full simulation: 68.6%, 8.1% of the light on the detectors):

| cheap model | same answer as the full simulation | accuracy it predicts | light it predicts | field overlap |
|---|---|---|---|---|
| A: air between thin masks, first implementation | 17.4% | 13.9% | 7.5% | 0.18 |
| A: air between thin masks | 15.7% | 13.4% | 6.1% | 0.23 |
| B: polymer, first implementation (light wraps around in the gaps) | 71.4% | 88.0% | 18.1% | 0.52 |
| B: polymer | 72.4% | 87.6% | 14.9% | 0.67 |
| B with 4 sub-steps per layer | 72.0% | 87.5% | 15.0% | 0.71 |
| B with 3 × 3 samples per cell | 88.0% | 73.2% | 5.1% | 0.89 |
| C: 3 × 3 samples per cell, 2 sub-steps | 87.1% | 75.8% | 7.6% | 0.92 |
| C: 3 × 3 samples per cell, 4 sub-steps | 85.7% | 77.1% | 9.0% | 0.92 |
| C: 3 × 3 samples per cell, 8 sub-steps | 84.8% | 77.7% | 9.7% | 0.91 |

Source: `artifacts/scores/model_agreement.json` (`scripts/model_agreement.py`), which also holds the same table
for a0 and b_nlo1.40. The solver's fields here are from its first version; the overlap column is a mean over the
first 2,000 test digits, the others cover all 10,000. Reading it:

- The reference medium decides whether the model is usable at all (A against B).
- Absorbing side walls in the gaps improve the predicted light (18.1% → 14.9%, against the solver's 8.1%) and the
  field (overlap 0.52 → 0.67); the decisions stay where they were.
- Resolving the sharp edges of the cells (3 × 3 samples) is what moves decisions: 72% to 88% agreement, and the
  predicted accuracy falls from 88% towards the true 69%.
- Finer steps along the beam alone do nothing, and with 3 × 3 samples more of them drift away from the solver
  (2, 4, 8 sub-steps: 87.1%, 85.7%, 84.8% agreement).
- None of these models contains reflections. For the low-contrast block every polymer model already agrees with
  the solver on 97% of digits.

### Does the cheap model point the same way as the solver?

The solver can also give the gradient of the design loss with respect to every block cell, by one extra backward
run in which the detectors radiate back into the block (the adjoint method, exact here because the discrete
operator is symmetric). Checked against brute force on a small air-pocket block, for 14 cells: for the ten
whose effect is at least a tenth of the largest, the backward-run gradient is within 1.5% of the derivative
measured by changing that one cell. For the four cells with gradients about 200 times smaller the two differ
(ratios 0.78 to 14), and there the brute-force value itself moves by up to 35% and once changes sign with the size
of the change (`artifacts/verify/gradient_check_r4.json`, `scripts/gradient_check.py`).

That makes it possible to ask whether a cheap model would push the design in the right direction. For the
air-pocket block b_nlo1.00 and two test digits at r = 6 (`artifacts/scores/gradient_agreement_b_nlo1.00.json`):

| cheap model | cosine with the solver's gradient, polymer cells | pocket cells | same sign among the 1,000 cells that matter most |
|---|---|---|---|
| B: polymer | 0.52, 0.44 | 0.23, 0.30 | 86%, 83% |
| C: 3 × 3 samples per cell, 2 sub-steps | 0.79, 0.87 | 0.54, 0.67 | 98%, 99% |
| C: 3 × 3 samples per cell, 4 sub-steps | 0.80, 0.87 | 0.56, 0.67 | 98%, 99% |

Two digits are a first look, not a measurement, but the picture agrees with the table above: the refined model
is a usable guide for design, and the solver's own gradient is there for the part it gets wrong.

### Correcting the cheap model with the solver

If the cheap model is right about how the field changes when the block changes, but off in the field itself,
the solver can supply the difference. One 196-solve sweep gives the solver's field for every input pixel of the
current block; training then continues with

    field(block) = cheap(block) + [solver(current block) - cheap(current block)],

which is the solver's answer for every digit at the current block and the cheap model's estimate of the change
away from it. Starting from c32_air (87.4%), 200 training steps changed about 120 of the 131,072 cells; the
corrected model predicted 89.4% and a fresh sweep of the new block measured 89.1%
(`artifacts/designs/c32_air_ft1_train.log`, `artifacts/scores/c32_air_ft1_r6.json`). A round costs one sweep,
about 2,700 service units and 75 minutes on the cluster, plus a few minutes of training on the laptop.

Two attempts at a second round were made on the laptop, and neither was worth a sweep. The same recipe run twice
as long was predicted, by the corrected model itself, to lose 0.6 points (`artifacts/designs/c32_air_ft2_train.log`).
A gentler one (a quarter of the learning rate, batches four times larger) was judged every 25 steps on 10,000
training digits that were kept out of training: it peaked after 25 steps, 0.05 points above where it started
(90.15% against 90.10%, 5 digits in 10,000), and fell after that (`artifacts/designs/c32_air_ft2b_train.log`).
So with this recipe one round is what the correction gives. That fits the numbers: after one round the block is
within 1.2 points of what its own design model promises, and two random starts differ by 0.8. One caution: the
decisions to run round one and to skip the first attempt at round two were made from predictions on the test
digits; only the gentler attempt used held-out digits, as a clean protocol should from the start.

### Where the light goes

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/figures/budget_dark.png">
  <img src="docs/figures/budget_light.png" alt="For each block, the share of the incoming light that reaches the detector plane, leaves through the sides, or is reflected back">
</picture>

| block | reflected | still in the box just behind the block | reaches the detector plane | lands on a detector | leaves through the sides |
|---|---|---|---|---|---|
| empty box | 0.0% | 91.3% | 83.3% | 25.6% | 16.7% |
| solid polymer block | 7.0% | 89.0% | 81.7% | 24.9% | 11.2% |
| b_nlo1.45 | 8.3% | 85.6% | 72.9% | 23.8% | 18.8% |
| b_nlo1.40 | 8.1% | 78.2% | 58.3% | 22.9% | 33.6% |
| b_nlo1.30 | 6.9% | 61.4% | 43.9% | 18.8% | 49.2% |
| b_nlo1.00 (air) | 10.3% | 39.1% | 26.1% | 8.5% | 63.6% |
| a0 (air) | 10.4% | 38.5% | 23.3% | 7.6% | 66.3% |
| c32_air (air) | 9.1% | 42.2% | 29.4% | 12.7% | 61.5% |
| c32_air_ft1 (air, corrected once) | 9.7% | 41.9% | 29.3% | 12.8% | 61.0% |
| c32_water (water) | 7.3% | 67.5% | 46.1% | 18.9% | 46.6% |

Source: `artifacts/scores/energy_budget.json` (`scripts/energy_budget.py`: one test digit, r = 6, the default
194 settling periods, second version of the solver). Reflection is 7 to 10% at every contrast, and 7% even for a
solid block with no pockets, so it is mostly the block's two flat faces. What grows with contrast is light
scattered out through the sides: two thirds of it for air pockets. So "the cheap model ignores reflections" is
not why it failed; and in a real finite block that sideways light would meet side walls, which neither model
contains.

For the water-pocket block the same handwritten 7 goes like this: 7% of the light is reflected, 68% is still in
the box just behind the block, and 46% reaches the detector plane, so the 12 wavelengths of air behind the block
cost another 21 points to the sides. 19% of the light sent in lands on a detector, and 46% of that is on
detector 7.

## The interactive page

![The page: a handwritten 0 goes in as light, flows through the block and lands on detector 0](docs/figures/page.png)

`page/` turns the results into one web page: draw a digit, press Run, and the full simulation's light carries it
through the water-pocket block (c32_water) to the ten detectors. The page also replays how the block was designed
(its 17 recorded design steps) and has a slider that cuts the block at any of its 32 layers and shows the light
reaching it. What it draws comes from the solver, not from a model made for the web:

- **The answer and the bars.** The block's 196 single-pixel solves, detector plane only, 16 bits per number,
  mixed according to the drawing. This is exact because the solver is linear in its input. Stored that way the
  fields still give the full simulation's answer on 10,000 of 10,000 test digits (`artifacts/page/build.json`).
- **The light in the scene.** The same mixing on 22 more planes from a second sweep of the same block that wrote
  every plane (job 14264762): planes 9, 11, ..., 39 (every wavelength inside the block), 41, and 44, 48, ..., 60
  (every 2 wavelengths behind it), 8 bits per number (field error per pixel and plane: median 1.7%, largest
  3.3%, `artifacts/page/build.json`). Plane 0 is computed from the drawing: it is the stencil without the detail
  too fine to travel, which is exactly what the solver launches. The detector planes of the second sweep are
  identical, bit for bit, to those of the first one (job 14258694).
- **How the light is drawn.** On each plane the page computes the light's energy current, Im(conj(u) ∇u), and
  about 900 lines follow it from the stencil to the detector plane, starting in proportion to the light in the
  stencil. These are flow lines of the wave solution, not geometric-optics rays, and a line's path between
  stored planes is interpolated. Each line's brightness is the energy flux there divided by the density of lines
  there, so together the lines carry the solver's light. In the air the flux is the exact forward flux of the
  field's plane-wave spectrum. Inside the block about a quarter of the light leaves through the sides (7% is
  reflected and 68% is left just behind the block, `artifacts/scores/energy_budget.json`), much of it at angles
  too steep for planes half a wavelength apart to follow, so there the flux follows that energy budget, falling
  evenly from what enters to what leaves. The lines' total light follows the budget only roughly, because the
  line density is itself an estimate: for test digit 0 it is 1.12 at the stencil, 0.51 at the back of the block
  and 0.36 at the detector plane, against 1, 0.68 and 0.46 in the solver (`artifacts/page/check.txt`).
- **The side view.** A mini-player in the scene's corner shows the other view, live; a tap swaps the two. Side-on,
  the scene is flat, with the beam axis stretched to fill a wide frame, and every line shows the light's wave crests, from the phase of the solver's field along it. In the air the
  field at any depth follows exactly from the nearest plane the page has (by its plane-wave spectrum); inside the
  block the phase is read on the stored planes, a wavelength apart, and in between advances with the local index
  along the line. The crests stand in neat rows before the block, break up inside it where the pockets scatter
  the light, and are drawn fainter where the crests of lines seen on top of each other no longer line up.

  ![The side view: the light of a handwritten 7 with its wave crests, from the digit through the block to the detector rows](docs/figures/page_side.jpg)

- **The detectors.** The plate's ten digits are drawn as light and glow with the light each one caught (its share of
  the detected light, from the 16-bit detector fields), so the winner lights up as the light arrives; the panel
  beside the scene shows the same plate as tiles with the shares in percent. A run narrates itself in the scene
  (the digit becomes light, the block bends it, it gathers on one detector).
- **The block.** The pockets are drawn as solid shapes (the faces between pocket and polymer cells); before a
  digit is run, a cut sweeps through the layers. The colours are those of the reference visualisation that
  inspired the page: its black, purple, red, orange, yellow and white ramp, shown the way that page shows it
  (brightened, then a filmic tone curve), which reads violet, magenta, gold and white.
- **Checks.** Driven in Chrome on both variants, at desktop and phone width, with reduced motion and without
  WebGL 2 (`page/check.py`, output in `artifacts/page/check.txt`). The page's own arithmetic gives the full
  simulation's answer on all 120 test digits it carries. On those 120, the light the flow lines carry onto the
  detectors picks the simulation's answer wherever its top two detectors differ by at least 3% of the detected
  light (104 digits; 116 of all 120 at desktop width, the four misses being near-ties 0.4 to 2.6% apart), and is
  spread over the ten detectors like the simulation's light (total-variation distance at most 0.106 at desktop
  width, 0.122 at phone width). On a 1366 x 768 screen the pad, Run and the answer are on the first screen. The side
  mini-player appears once there is light and swaps the views both ways, turning the scene by hand leaves the side
  view, and the expand button fills the window.
  Digits drawn with scripted mouse strokes are read (`artifacts/page/drawn.txt`).

The data are 22.0 MB (29.3 MB as base64 text in five files, for hosts that serve no binary files). To build the
page, fetch the second sweep's fields (418 MB, not in the repository) with
`scripts/pull_artifacts.sh path basisvol/c32_water_r6_s90`, or make them again with
`jobs/wave3d_basis.sbatch c32_water 6 90 1` (71 minutes on 32 cores, 2,500 service units), then:

```bash
export PYTHONPATH=$PWD/src
uv run --no-project --with numpy --with torch python page/build.py runs/design/c32_water \
    artifacts/scores/c32_water_r6.json artifacts/review/c32_water_r6_s90 --same-as artifacts/basis/c32_water_r6_s90
python3 -m http.server -d page/dist 8000          # open http://localhost:8000
uv run --no-project --with playwright python page/check.py http://localhost:8000/index.html /tmp/page-check
uv run --no-project --with playwright python page/check.py http://localhost:8000/optical-classifier-fullwave.html /tmp/page-check-text
uv run --no-project --with playwright python page/shots.py http://localhost:8000/index.html /tmp/page-shots 0 2 3 7
```

For the author's site, which is built with Obsidian Publish and serves only notes and images, `page/obsidian.py`
stores the page and its data as five PNG attachments (each a valid 1 × 1 image with the file's bytes after the IEND
chunk) and installs `page/obsidian_loader.js` into the site's `publish.js`. On a note containing
`<div class="sr-ocf"></div>` the loader fetches the page, hands it those bytes when it asks for its data files,
and runs it in a frame that grows to fit it. The note is the demo alone: on it the site's graph column steps aside,
the sheet takes the demo's black, and inside the frame only the scene and its controls are shown. It is live at
https://shresthrana.com/light. `page/obsidian_check.py` drives the loader in Chrome against a mock of a Publish
page, at desktop and phone width: the page's self-check agrees with the simulation on all 120 example digits, and
the layout and full screen behave (`artifacts/page/obsidian_check.txt`).

```bash
python3 page/obsidian.py page/dist "<vault>" --publish-js     # writes <vault>/assets/ocf-*.png, updates publish.js
uv run --no-project --with playwright python page/obsidian_check.py page/dist
```

## Reproduce

```bash
make -C solver                                    # needs an MPI compiler (mpicc)
export PYTHONPATH=$PWD/src
PY="uv run --no-project --with numpy --with torch --with scipy --with matplotlib python"
$PY -m optical_classifier.verify slab5 6 4              # one exact-answer check: case, resolution, processes
$PY -m optical_classifier.design runs/design/demo --nlo 1.0 --up 3 --sub 2 --soft-up 3 --soft-sub 2 --device mps
$PY -m optical_classifier.honesty runs/design/demo 6 0 2 4     # two digits through the full solver (about a minute each)
$PY scripts/report_tables.py                      # the tables above, from the committed result files
uv run --no-project --with pytest --with numpy --with pyyaml --with torch pytest tests -q
```

`data/` holds MNIST as raw bytes (`train_x28.u8`, `test_x28.u8`, `train_y.u8`, `test_y.u8`: 28 × 28 unsigned
bytes per image, one byte per label); it is not committed. MNIST is by LeCun, Cortes and Burges, CC BY-SA 3.0.
Versions used: torch 2.15.0, numpy 2.5.4, Open MPI 5.0.10 with Apple clang 21 on the laptop, gcc 13.3.0 with
Open MPI 5.0.5 on the cluster. Cluster jobs are in `jobs/wave3d_*.sbatch` and go through the kit's budget guard.

## How the work was checked

- The solver is compared with exact answers (above), and the test suite fails if its output changes with the
  number of processes or the way the block is cut.
- Every number in this file is produced by a committed script from a committed result file; the tables are
  printed by `scripts/report_tables.py`.
- After the first day's code, four independent reviewers attacked it (physics, parallel code and jobs, the
  analysis pipeline, the science and this report) and a second set tried to refute each finding. All 35 findings
  were confirmed (by the reviewers' own labels 1 critical, 14 major and 20 minor); they are in
  [docs/review/](docs/review/) and the fixes are listed in the changelog. The critical one: much of the first
  reported gap between cheap model and solver came from two artefacts of the cheap model's implementation. Among
  the major ones: the first cluster "bit-identical" check had compared files of zeros.

## Not done yet

- More than two seeds per design (every block but one was designed once), and the water block with a
  pocket-connectivity constraint.
- A repeat of the first three scores and of the model comparison with the second version of the solver, and a
  sweep at a finer grid (r = 8) or with full settling: every score here is r = 6 with 90 settling periods.
- A check of the solver against an exact answer on a block with sideways structure: all seven verification cases
  are uniform sideways, and carved blocks are checked only by comparing two resolutions.
- Putting the solver inside the design loop: the backward run exists and is verified; the training loop on the
  cluster does not exist yet.
- Polarised light; a connectivity constraint so that pockets can be emptied.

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
