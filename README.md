# Carved Light

**A block of clear plastic that reads handwriting with light, checked with a parallel full-wave simulation.**
USC CSCI 596 final project, Fall 2026. Status: in progress (see [CHANGELOG.md](CHANGELOG.md)).

![One handwritten 7 going through the block: full simulation above, cheap design model below](docs/figures/hero.png)

*A handwritten 7 is a stencil in a beam of light. The light crosses a block of polymer with air pockets carved
into it and lands mostly on detector 7. Top: the full simulation from this project. Bottom: the cheap model
the block was designed with. Both give the same answer, but the full simulation loses about half the light.*

## Abstract

**Problem.** A passive piece of plastic can classify images: carve the right pattern of air pockets into it and
light carrying a picture is bent onto the detector for the right answer, with no electronics doing the
recognising. Such blocks are designed with a cheap one-way model of light that carries the light forward layer
by layer and ignores reflections.

**However.** For pockets about the size of the wavelength, that shortcut is not trustworthy, and checking it
needs a full simulation of the wave through the whole volume: tens of millions of grid cells and thousands of
time steps per input.

**We find** (so far, on the laptop; cluster runs pending):
- The parallel solver written for this project matches exact answers to 0.3% (empty space) and 0.4% (a slab
  with internal reflections), where the one-way model is off by 26% on the same slab.
- A block designed with the usual one-way model (light assumed to travel in air between phase kicks) scores
  90.2% in that model and fails in the full simulation: both digits tested were misread.
- Changing one assumption in the cheap model, that light inside the block travels in polymer, gives blocks
  that the full simulation reads correctly on all six digits tested at every material contrast tried, although
  at full contrast (air pockets) about half the light is lost.

**So what.** The full solver is the referee that tells you which cheap design model to trust. Next: exact
full-simulation scores on all 10,000 test digits, scaling on the CARC cluster, and designs tuned with the full
solver in the loop.

## The device

| | |
|---|---|
| Input | 14 × 14 image (MNIST, 2 × 2 averaged), each pixel one wavelength wide, as a stencil in the beam |
| Block | 64 × 64 × 32 cells of half a wavelength (32 × 32 × 16 wavelengths); each cell polymer (n = 1.5) or a second material (air, n = 1, in the headline device) |
| Output | ten detectors, 4 wavelengths square, 12 wavelengths behind the block; the brightest is the answer |

The light is modelled as one colour without polarisation (the scalar wave equation). Vector light is future work.

## The solver (`solver/wave3d.c`)

- Scalar wave equation driven at one frequency until it settles; 4th-order finite differences in space,
  leapfrog in time; absorbing layers on all sides.
- The time step and the material coefficients are chosen so the numerical wavelength is exact along the grid
  axes in every material.
- MPI, 3-D domain decomposition, halo of two cells, six face exchanges per step. Results are bit-identical for
  any number of ranks (tested for 1 and 4).
- A sheet source launches exactly the input field of the cheap model, and the output is sampled on the cheap
  model's grid, so the two can be compared field for field.

### Verification

Error of the detector-plane field against the exact answer, by resolution (r = fine cells per half wavelength):

| case | r = 4 | r = 6 | r = 8 | one-way model |
|---|---|---|---|---|
| empty space | 3.3% | 0.65% | 0.26% | exact by construction |
| polymer slab, 3 wavelengths thick, reflections included | 5.5% | 1.2% | 0.39% | 26% |

Source: `artifacts/verify/*.verify.json` (`python -m carved_light.verify empty|slab <r>`). The error falls
roughly as the 4th power of the resolution, as the method predicts.

Convergence on a real device (design a0, one digit): r = 6 with default settling against r = 8 settled for 200
periods gives a field overlap of 0.996 and detector shares within 0.006. Source:
`artifacts/convergence/a0_digit0.json`.

## The honesty test

Each block was designed with a one-way model (1,400 steps, about 2.5 minutes on a laptop), then individual
unseen digits were run through the full solver at r = 6.

| design model | second material | one-way accuracy (10,000 digits) | full simulation, digits read correctly | field overlap | light on detectors: one-way → full |
|---|---|---|---|---|---|
| A: light travels in air | air (n = 1.0) | 90.2% | 0 of 2 | 0.14 | 12.9% → 7.6% |
| B: light travels in polymer | n = 1.45 | 84.5% | 6 of 6 | 0.92 | 24.8% → 23.0% |
| B | n = 1.40 | 91.2% | 6 of 6 | 0.83 | 23.4% → 20.1% |
| B | n = 1.30 | 92.0% | 6 of 6 | 0.74 | 25.6% → 17.0% |
| B | air (n = 1.0) | 88.0% | 6 of 6 | 0.52 | 18.2% → 8.4% |

Source: `artifacts/honesty/summary.json` (`scripts/honesty_table.py`), per-digit records in
`artifacts/honesty/*.jsonl`; the 0.14 overlap is from `artifacts/convergence/a0_digit0.json` inputs.
Six digits per design is a smoke test, not a score. The exact full-simulation accuracy on all 10,000 digits
comes from 196 solves, one per input pixel (the solver is linear in the input); that run is in progress.

## Reproduce

```bash
make -C solver                                   # needs an MPI compiler
export PYTHONPATH=$PWD/src
uv run --no-project --with numpy python -m carved_light.verify slab 8 8
uv run --no-project --with numpy --with torch python -m carved_light.design runs/design/b 1400 0 1.5 1.0
uv run --no-project --with numpy --with torch python -m carved_light.honesty runs/design/b 6 0 6 8
```

`data/` holds MNIST as raw bytes (`train_x28.u8`, `test_x28.u8`, `train_y.u8`, `test_y.u8`); it is not committed.
MNIST is by LeCun, Cortes and Burges, CC BY-SA 3.0.

## Not done yet

- Nothing has run on the CARC cluster. Scaling plots, cost per solve and the 196-solve sweeps are prepared
  (`jobs/wave3d_scaling.sbatch`, `jobs/wave3d_basis.sbatch`) but untested there.
- Exact full-simulation accuracy on 10,000 digits; several seeds per design.
- Designs improved with the full solver in the loop; vector (polarised) light.
- The interactive page fed by full-simulation fields.

Built on [carc-workflow-kit](https://github.com/slipstr34m/carc-workflow-kit). MIT licence.
