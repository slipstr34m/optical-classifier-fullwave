"""Design a block with a cheap one-way model (gradient descent in PyTorch), starting from solid polymer.

  python -m carved_light.design <out dir> [--steps 1400] [--seed 0] [--nlo 1.0] [--background 1.5]
                                [--up 1 --sub 1] [--soft-up 1 --soft-sub 1] [--batch 64] [--hard-batch 64]
                                [--legacy-gaps] [--device cpu|mps]

The first 70% of the steps let a cell be partly polymer (soft), with the sharpness ramped up; the last 30% train
the exact two-material block (hard).  --soft-up/--soft-sub choose the one-way model used in the soft phase and
--up/--sub the model used in the hard phase and for the final score, so most of the training can run on the
coarse model and only the end on the fine one.

Writes <out>/device.bin (for solver/wave3d), solid.npy, design.json, snaps.npy + snaps.json (training replay),
pred_oneway.npy and train.log, whose last line is the model's own score for the finished block.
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


def detector_powers(g: ow.Geometry, model: ow.Model, c: dict, amp: torch.Tensor, rho: torch.Tensor, save_memory: bool = False) -> torch.Tensor:
    """The same model as oneway.forward, differentiable in rho (s, n, n) = the polymer fraction of every cell.
    Returns detector powers (k, 10) for amplitudes (k, n, n)."""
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
    e = e[:, up // 2::up, up // 2::up]
    return torch.einsum("nij,cij->nc", e.real ** 2 + e.imag ** 2, c["d"])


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
    torch.manual_seed(a.seed)
    torch.set_num_threads(6)
    dev = a.device
    consts = {m: constants(g, m, dev) for m in {soft_model, hard_model}}
    theta = torch.nn.Parameter(0.5 + 0.02 * torch.randn(g.s, g.n, g.n))      # solid, featureless polymer
    opt = torch.optim.Adam([theta], lr=0.05, eps=1e-4)                       # large eps: cells that barely matter stay put
    k1 = torch.tensor([0.25, 0.5, 0.25])
    kern = (k1[:, None, None] * k1[None, :, None] * k1[None, None, :])[None, None]

    def density(beta, hard):
        b = torch.nn.functional.conv3d(theta[None, None], kern, padding=1)[0, 0]
        soft = torch.sigmoid(beta * b)
        return soft + ((b > 0).float() - soft).detach() if hard else soft

    soft_steps = int(a.steps * 0.7)
    snap_at = sorted({0, 25, 50, 100, *range(200, a.steps, 100)})
    snaps, info, accs = [], [], []
    rng = np.random.default_rng(a.seed)
    t0 = time.time()
    say("geometry %s" % (g,))
    say("soft phase: %d steps with model %s, batch %d ; hard phase: %d steps with model %s, batch %d ; seed %d ; torch %s numpy %s" % (
        soft_steps, soft_model.name, a.batch, a.steps - soft_steps, hard_model.name, a.hard_batch or a.batch, a.seed, torch.__version__, np.__version__))
    for i in range(a.steps):
        hard = i >= soft_steps
        model = hard_model if hard else soft_model
        batch = (a.hard_batch or a.batch) if hard else a.batch
        idx = rng.integers(0, len(ytr), batch)
        beta = 48.0 if hard else 2.0 * 24 ** (i / soft_steps)
        amp = torch.tensor(ow.embed(g, xtr[idx]).astype(np.float32))
        rho = density(beta, hard)
        p = detector_powers(g, model, consts[model], amp.to(dev), rho.to(dev), save_memory=model.up > 1).cpu()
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
    snaps.append(np.packbits(solid.reshape(-1)))
    info.append([a.steps, round(100 * float(np.mean(accs[-25:])), 1)])
    np.save(os.path.join(a.out, "solid.npy"), solid)
    np.save(os.path.join(a.out, "snaps.npy"), np.stack(snaps))
    json.dump(info, open(os.path.join(a.out, "snaps.json"), "w"))
    json.dump({"n_lo": g.n_lo, "n_hi": g.n_hi, "steps": a.steps, "seed": a.seed, "batch": a.batch, "hard_batch": a.hard_batch or a.batch,
               "model": dataclasses.asdict(hard_model), "soft_model": dataclasses.asdict(soft_model),
               "torch": torch.__version__, "numpy": np.__version__}, open(os.path.join(a.out, "design.json"), "w"), indent=1)
    ow.write_device(os.path.join(a.out, "device.bin"), g, solid)
    res = score_from_basis(g, pixel_basis(g, solid, hard_model), xte, yte)
    np.save(os.path.join(a.out, "pred_oneway.npy"), res["pred"].astype(np.uint8))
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
