"""Design a block with a cheap one-way model (gradient descent in PyTorch), starting from solid polymer.

  python -m optical_classifier.design <out dir> [--steps 1400] [--seed 0] [--nlo 1.0] [--background 1.5]
                                [--up 1 --sub 1] [--soft-up 1 --soft-sub 1] [--batch 64] [--hard-batch 0]
                                [--legacy-gaps] [--device cpu|mps]
                                [--init <design dir> [--correct <dir of full-wave pixel fields of that design>] [--lr 0.05]]
                                [--holdout 0 --eval-every 0]
  (the values shown are the defaults; --hard-batch 0 means the same as --batch)

The first int(0.7 x steps) steps (979 of 1,400) let a cell be partly polymer (soft), with the sharpness ramped
up; the rest (421) train the exact two-material block (hard).  --soft-up/--soft-sub choose the one-way model used
in the soft phase and --up/--sub the model used in the hard phase and for the final score, so most of the training
could run on the coarse model and only the end on the fine one (the recorded designs use the same model in both).

With --init the run continues from a finished block instead of solid polymer, and trains the two-material block
directly (no soft phase).  With --correct as well, the cheap model is corrected by the full-wave solver: the
solver's field for every input pixel of the starting block is known (a 196-solve sweep), and the cheap model is
only trusted for how the field CHANGES when the block changes,
    field(block) = cheap(block) + [full-wave(start) - cheap(start)].
At the starting block this is the full-wave answer for every digit; a new sweep after some steps re-anchors it.

With --holdout N the last N training digits are never trained on, and with --eval-every K the block is scored on
them every K steps; the block that is written out is the best one on those held-out digits.  Decisions about a
design (which step to keep, whether a correction round is worth a cluster sweep) are made on these digits; the
10,000 test digits are only reported.

Writes <out>/device.bin (for solver/wave3d), solid.npy, theta.npy, design.json, snaps.npy + snaps.json (training
replay), pred_oneway.npy and train.log, whose last line is the model's own score for the finished block.
"""
from __future__ import annotations

import argparse
import dataclasses
import json
import os
import time

import numpy as np
import torch
from torch.utils.checkpoint import checkpoint

from . import oneway as ow

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def load(g: ow.Geometry, split: str):
    x = np.fromfile(os.path.join(ROOT, "data", split + "_x28.u8"), dtype=np.uint8).reshape(-1, 28, 28).astype(np.float32) / 255
    if g.pixn == 14:
        x = x.reshape(-1, 14, 2, 14, 2).mean((2, 4))
    y = np.fromfile(os.path.join(ROOT, "data", split + "_y.u8"), dtype=np.uint8).astype(np.int64)
    return x.reshape(len(y), -1), y


def constants(g: ow.Geometry, model: ow.Model, device: str = "cpu") -> dict:
    """The fixed arrays of the one-way model as single-precision tensors."""
    nf, pf = g.n * model.up, ow.PITCH / model.up
    c = {"hair": ow.transfer(nf, ow.PITCH, 1.0, pf).astype(np.complex64),
         "hblk": ow.transfer(nf, ow.PITCH / model.sub, model.background, pf).astype(np.complex64),
         "w": ow.window(g.n, model.up).astype(np.float32),
         "d": ow.det_masks(g).astype(np.float32),
         "shift": ow.upsample_spectrum_phase(g.n, model.up).astype(np.complex64)}
    return {k: torch.tensor(v, device=device) for k, v in c.items()}


def detector_powers(g: ow.Geometry, model: ow.Model, c: dict, amp: torch.Tensor, rho: torch.Tensor, save_memory: bool = False,
                    offset: torch.Tensor | None = None) -> torch.Tensor:
    """Detector powers (k, 10) for amplitudes (k, n, n); offset (k, n, n) is added to the detector-plane field first."""
    e = detector_field(g, model, c, amp, rho, save_memory)
    if offset is not None:
        e = e + offset
    return torch.einsum("nij,cij->nc", e.real ** 2 + e.imag ** 2, c["d"])


def detector_field(g: ow.Geometry, model: ow.Model, c: dict, amp: torch.Tensor, rho: torch.Tensor, save_memory: bool = False) -> torch.Tensor:
    """The same model as oneway.forward, differentiable in rho (s, n, n) = the polymer fraction of every cell.
    Returns the detector-plane field (k, n, n) for amplitudes (k, n, n)."""
    up, sub, n = model.up, model.sub, g.n
    e = amp.to(torch.complex64)
    if up > 1:                                                    # band-limited interpolation onto the fine grid
        spec = torch.fft.fft2(e) * c["shift"]
        big = torch.zeros((e.shape[0], n * up, n * up), dtype=torch.complex64, device=e.device)
        h = n // 2
        big[:, :h, :h] = spec[:, :h, :h]
        big[:, :h, -h:] = spec[:, :h, -h:]
        big[:, -h:, :h] = spec[:, -h:, :h]
        big[:, -h:, -h:] = spec[:, -h:, -h:]
        e = torch.fft.ifft2(big) * (up * up)
    for i in range(g.gap_in):
        e = torch.fft.ifft2(torch.fft.fft2(e) * c["hair"])
        if model.gap_window or i == g.gap_in - 1:
            e = e * c["w"]
    phase = 2 * np.pi * (ow.PITCH / sub) * ((g.n_lo - model.background) + (g.n_hi - g.n_lo) * rho)

    def layer(e, ph):
        k = torch.exp(1j * ph)
        if up > 1:
            k = k.repeat_interleave(up, 0).repeat_interleave(up, 1)
        for _ in range(sub):
            e = torch.fft.ifft2(torch.fft.fft2(e * k) * c["hblk"])
        return e * c["w"]

    for s in range(g.s):
        e = checkpoint(layer, e, phase[s], use_reentrant=False) if save_memory else layer(e, phase[s])
    for _ in range(g.gap_out):
        e = torch.fft.ifft2(torch.fft.fft2(e) * c["hair"])
        if model.gap_window:
            e = e * c["w"]
    return e[:, up // 2::up, up // 2::up]


def pixel_basis(g: ow.Geometry, solid: np.ndarray, model: ow.Model, chunk: int = 28) -> np.ndarray:
    """Detector-plane field of every single input pixel, (pixn^2, n*n).  The model is linear in the input, so
    these give the field of any image: field = image @ basis."""
    npix = g.pixn * g.pixn
    eye = np.eye(npix)
    return np.concatenate([ow.forward(g, ow.embed(g, eye[i:i + chunk]), solid, model).reshape(-1, g.n * g.n) for i in range(0, npix, chunk)])


def score_from_basis(g: ow.Geometry, basis: np.ndarray, x: np.ndarray, y: np.ndarray) -> dict:
    p = (np.abs(x.astype(np.complex128) @ basis) ** 2) @ ow.det_masks(g).reshape(10, -1).T
    pred = p.argmax(1)
    light = p.sum(1) / (ow.embed(g, x) ** 2).sum((1, 2))
    top2 = np.sort(p / p.sum(1, keepdims=True), 1)[:, -2:]
    return {"pred": pred, "accuracy": float((pred == y).mean()), "light_on_detectors": float(light.mean()), "powers": p,
            "margin": top2[:, 1] - top2[:, 0]}


def theta_from_solid(solid: np.ndarray, kern: torch.Tensor, margin: float = 0.15, steps: int = 400) -> torch.Tensor:
    """Latent values whose blurred version has the sign pattern of a finished block, each cell `margin` from the
    threshold: the starting point for continuing to train that block."""
    want = torch.tensor(solid.astype(np.float32)) * 2 - 1
    theta = torch.nn.Parameter(want.clone())
    opt = torch.optim.Adam([theta], lr=0.05)
    for _ in range(steps):
        b = torch.nn.functional.conv3d(theta[None, None], kern, padding=1)[0, 0]
        loss = torch.relu(margin - want * b).sum()
        if loss.item() == 0:
            break
        opt.zero_grad()
        loss.backward()
        opt.step()
    b = torch.nn.functional.conv3d(theta[None, None], kern, padding=1)[0, 0]
    if not bool(((b > 0).float() == torch.tensor(solid.astype(np.float32))).all()):
        raise SystemExit("could not reproduce the starting block from latent values")
    return theta.detach()


def main(argv=None) -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("out")
    ap.add_argument("--steps", type=int, default=1400)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--nlo", type=float, default=1.0)
    ap.add_argument("--background", type=float, default=ow.N_POLY)
    ap.add_argument("--up", type=int, default=1)
    ap.add_argument("--sub", type=int, default=1)
    ap.add_argument("--soft-up", type=int, default=1)
    ap.add_argument("--soft-sub", type=int, default=1)
    ap.add_argument("--batch", type=int, default=64)
    ap.add_argument("--hard-batch", type=int, default=0)
    ap.add_argument("--legacy-gaps", action="store_true", help="first implementation: no absorbing side walls in the air gaps")
    ap.add_argument("--device", default="cpu")
    ap.add_argument("--init", default="", help="continue from this finished design (hard phase only)")
    ap.add_argument("--correct", default="", help="directory with the solver's pixNNN.field files for the --init design")
    ap.add_argument("--lr", type=float, default=0.05)
    ap.add_argument("--holdout", type=int, default=0, help="keep the last N training digits out of training, for validation")
    ap.add_argument("--eval-every", type=int, default=0, help="score on the held-out digits every K steps and keep the best block")
    a = ap.parse_args(argv)
    g = dataclasses.replace(ow.SMALL, n_lo=a.nlo)
    hard_model = ow.Model(a.background, not a.legacy_gaps, a.up, a.sub)
    soft_model = ow.Model(a.background, not a.legacy_gaps, a.soft_up, a.soft_sub)
    os.makedirs(a.out, exist_ok=True)
    log = open(os.path.join(a.out, "train.log"), "w")

    def say(msg):
        print(msg, flush=True)
        log.write(msg + "\n")
        log.flush()

    xtr, ytr = load(g, "train")
    xte, yte = load(g, "test")
    xval, yval = xtr[len(ytr) - a.holdout:], ytr[len(ytr) - a.holdout:]
    xtr, ytr = xtr[:len(ytr) - a.holdout], ytr[:len(ytr) - a.holdout]
    if a.eval_every and not a.holdout:
        raise SystemExit("--eval-every needs --holdout")
    torch.manual_seed(a.seed)
    torch.set_num_threads(6)
    dev = a.device
    consts = {m: constants(g, m, dev) for m in {soft_model, hard_model}}
    k1 = torch.tensor([0.25, 0.5, 0.25])
    kern = (k1[:, None, None] * k1[None, :, None] * k1[None, None, :])[None, None]
    delta, solid0 = None, None
    if a.init:
        solid0 = np.load(os.path.join(a.init, "solid.npy"))
        tfile = os.path.join(a.init, "theta.npy")
        theta = torch.nn.Parameter(torch.tensor(np.load(tfile)) if os.path.exists(tfile) else theta_from_solid(solid0, kern))
        if a.correct:                                                        # full-wave minus cheap, for every input pixel
            npix = g.pixn * g.pixn
            full = np.stack([ow.read_field(os.path.join(a.correct, "pix%03d.field" % q))[-1] for q in range(npix)]).reshape(npix, -1)
            delta = (full - pixel_basis(g, solid0, hard_model)).astype(np.complex64)
    else:
        theta = torch.nn.Parameter(0.5 + 0.02 * torch.randn(g.s, g.n, g.n))  # solid polymer once thresholded
    opt = torch.optim.Adam([theta], lr=a.lr, eps=1e-4)                       # large eps: cells that barely matter stay put

    def density(beta, hard):
        b = torch.nn.functional.conv3d(theta[None, None], kern, padding=1)[0, 0]
        soft = torch.sigmoid(beta * b)
        return soft + ((b > 0).float() - soft).detach() if hard else soft

    soft_steps = 0 if a.init else int(a.steps * 0.7)
    tdelta = torch.tensor(delta, device=dev) if delta is not None else None
    best = {"acc": -1.0}

    def validate(step):
        """Score the current two-material block on the held-out digits; remember it if it is the best so far."""
        with torch.no_grad():
            now = (density(48.0, True).numpy() > 0.5).astype(np.uint8)
        b = pixel_basis(g, now, hard_model)
        acc = score_from_basis(g, b + delta if delta is not None else b, xval, yval)["accuracy"]
        better = acc > best["acc"]
        if better:
            best.update(acc=acc, step=step, solid=now, theta=theta.detach().clone())
        if "start" not in best:
            best["start"] = acc
        say("validation at step %4d: %.4f on %d held-out digits%s" % (step, acc, len(yval), " (best so far)" if better else ""))
    snap_at = sorted({0, 25, 50, 100, *range(200, a.steps, 100)})
    snaps, info, accs = [], [], []
    rng = np.random.default_rng(a.seed)
    t0 = time.time()
    say("geometry %s" % (g,))
    if a.init:
        say("continuing from %s%s ; learning rate %g" % (a.init, " ; cheap model corrected by the full-wave fields in " + a.correct if a.correct else "", a.lr))
    say("soft phase: %d steps with model %s, batch %d ; hard phase: %d steps with model %s, batch %d ; seed %d ; torch %s numpy %s" % (
        soft_steps, soft_model.name, a.batch, a.steps - soft_steps, hard_model.name, a.hard_batch or a.batch, a.seed, torch.__version__, np.__version__))
    for i in range(a.steps):
        hard = i >= soft_steps
        if a.eval_every and hard and (i - soft_steps) % a.eval_every == 0:
            validate(i)
        model = hard_model if hard else soft_model
        batch = (a.hard_batch or a.batch) if hard else a.batch
        idx = rng.integers(0, len(ytr), batch)
        beta = 48.0 if hard else 2.0 * 24 ** (i / soft_steps)
        amp = torch.tensor(ow.embed(g, xtr[idx]).astype(np.float32))
        rho = density(beta, hard)
        off = None
        if tdelta is not None:                                               # the correction for these digits: image @ (full - cheap)
            off = (torch.tensor(xtr[idx], device=dev).to(torch.complex64) @ tdelta).reshape(batch, g.n, g.n)
        p = detector_powers(g, model, consts[model], amp.to(dev), rho.to(dev), save_memory=model.up > 1, offset=off).cpu()
        tot = (amp ** 2).sum((1, 2))
        share = p / (p.sum(1, keepdim=True) + 1e-12)
        loss = torch.nn.functional.cross_entropy(20 * share, torch.tensor(ytr[idx])) - 0.2 * torch.log(p.sum(1) / tot + 1e-6).mean()
        accs.append(float((p.argmax(1).numpy() == ytr[idx]).mean()))
        if i in snap_at:
            with torch.no_grad():
                snaps.append(np.packbits((density(beta, True).numpy() > 0.5).reshape(-1)))
            info.append([i, round(100 * float(np.mean(accs[-25:])), 1)])
        opt.zero_grad()
        loss.backward()
        opt.step()
        if i % 50 == 0 or (hard and i % 10 == 0 and hard_model.up > 1):
            say("step %4d beta %5.1f %s loss %.4f recent acc %.3f light on detectors %.3f (%.0f s)" % (
                i, beta, "hard" if hard else "soft", loss.item(), np.mean(accs[-25:]), (p.sum(1) / tot).mean().item(), time.time() - t0))
    solid = (density(48.0, True).detach().numpy() > 0.5).astype(np.uint8)
    final_theta = theta.detach()
    if a.eval_every:                                                         # keep the block that did best on the held-out digits
        validate(a.steps)
        solid, final_theta = best["solid"], best["theta"]
        say("kept the block of step %d: %.4f on the held-out digits (%.4f at the first check)" % (best["step"], best["acc"], best["start"]))
    snaps.append(np.packbits(solid.reshape(-1)))
    info.append([a.steps, round(100 * float(np.mean(accs[-25:])), 1)])
    np.save(os.path.join(a.out, "solid.npy"), solid)
    np.save(os.path.join(a.out, "theta.npy"), final_theta.numpy())
    np.save(os.path.join(a.out, "snaps.npy"), np.stack(snaps))
    json.dump(info, open(os.path.join(a.out, "snaps.json"), "w"))
    json.dump({"n_lo": g.n_lo, "n_hi": g.n_hi, "steps": a.steps, "seed": a.seed, "batch": a.batch, "hard_batch": a.hard_batch or a.batch,
               "model": dataclasses.asdict(hard_model), "soft_model": dataclasses.asdict(soft_model), "init": a.init, "correction": a.correct,
               "learning_rate": a.lr, "cells_changed_from_init": float((solid != solid0).mean()) if solid0 is not None else None,
               "holdout": a.holdout, "kept_step": best.get("step"), "validation_accuracy_kept": best.get("acc") if a.eval_every else None,
               "validation_accuracy_first_check": best.get("start"),
               "torch": torch.__version__, "numpy": np.__version__}, open(os.path.join(a.out, "design.json"), "w"), indent=1)
    ow.write_device(os.path.join(a.out, "device.bin"), g, solid)
    basis = pixel_basis(g, solid, hard_model)
    res = score_from_basis(g, basis, xte, yte)
    np.save(os.path.join(a.out, "pred_oneway.npy"), res["pred"].astype(np.uint8))
    if delta is not None:
        before = score_from_basis(g, pixel_basis(g, solid0, hard_model) + delta, xte, yte)
        after = score_from_basis(g, basis + delta, xte, yte)
        say("CORRECTED model (cheap change on top of the full-wave fields of the starting block): accuracy %.4f at the start (the full-wave score) "
            "-> %.4f predicted now ; light %.4f -> %.4f ; cells changed %.4f"
            % (before["accuracy"], after["accuracy"], before["light_on_detectors"], after["light_on_detectors"], float((solid != solid0).mean())))
    say("FINAL one-way model %s, two-material block, 10000 unseen digits: accuracy %.4f ; light reaching a detector %.4f ; polymer fill %.4f ; %.0f s"
        % (hard_model.name, res["accuracy"], res["light_on_detectors"], solid.mean(), time.time() - t0))


def read_design(design: str) -> tuple[ow.Geometry, ow.Model]:
    """Geometry and one-way model of a design directory (handles the first designs, which stored fewer facts)."""
    meta = json.load(open(os.path.join(design, "design.json")))
    g = dataclasses.replace(ow.SMALL, n_lo=meta["n_lo"])
    if "model" in meta:
        return g, ow.Model(**meta["model"])
    return g, ow.Model(background=meta["background"], gap_window=False)


if __name__ == "__main__":
    main()
