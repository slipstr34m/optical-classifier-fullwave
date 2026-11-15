"""Design a block with the cheap one-way model (gradient descent in PyTorch), starting from solid polymer.

Run: python -m carved_light.design <out dir> [steps] [seed] [background index: 1.0 = model A, 1.5 = model B] [index of the 0-cells: 1.0 = air]
Writes <out>/device.bin (for solver/wave3d), solid.npy, snaps.npy + snaps.json (training replay), train.log.
The last line of train.log is the one-way model's own score for the finished polymer-or-air block.
"""
from __future__ import annotations

import dataclasses
import json
import os
import sys
import time

import numpy as np
import torch

from . import oneway as ow

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def load(g: ow.Geometry, split: str):
    x = np.fromfile(os.path.join(ROOT, "data", split + "_x28.u8"), dtype=np.uint8).reshape(-1, 28, 28).astype(np.float32) / 255
    if g.pixn == 14:
        x = x.reshape(-1, 14, 2, 14, 2).mean((2, 4))
    y = np.fromfile(os.path.join(ROOT, "data", split + "_y.u8"), dtype=np.uint8).astype(np.int64)
    return x.reshape(len(y), -1), y


def main(out: str, steps: int = 1400, seed: int = 0, background: float = 1.0, n_lo: float = 1.0, g: ow.Geometry = ow.SMALL) -> None:
    g = dataclasses.replace(g, n_lo=n_lo)
    os.makedirs(out, exist_ok=True)
    log = open(os.path.join(out, "train.log"), "w")

    def say(msg):
        print(msg, flush=True)
        log.write(msg + "\n")
        log.flush()

    xtr, ytr = load(g, "train")
    xte, yte = load(g, "test")
    torch.manual_seed(seed)
    torch.set_num_threads(6)
    hdz = torch.tensor(ow.transfer(g.n, ow.PITCH, background).astype(np.complex64))
    hin = torch.tensor(ow.transfer(g.n, ow.PITCH * g.gap_in).astype(np.complex64))
    hout = torch.tensor(ow.transfer(g.n, ow.PITCH * g.gap_out).astype(np.complex64))
    w = torch.tensor(ow.window(g.n).astype(np.float32))
    d = torch.tensor(ow.det_masks(g).astype(np.float32))
    theta = torch.nn.Parameter(0.5 + 0.02 * torch.randn(g.s, g.n, g.n))      # solid, featureless polymer
    opt = torch.optim.Adam([theta], lr=0.05, eps=1e-4)                       # large eps: cells that barely matter stay put
    k1 = torch.tensor([0.25, 0.5, 0.25])
    kern = (k1[:, None, None] * k1[None, :, None] * k1[None, None, :])[None, None]

    def density(beta, hard):
        b = torch.nn.functional.conv3d(theta[None, None], kern, padding=1)[0, 0]
        soft = torch.sigmoid(beta * b)
        return soft + ((b > 0).float() - soft).detach() if hard else soft

    def run(amp, rho):
        e = torch.fft.ifft2(torch.fft.fft2(amp.to(torch.complex64)) * hin) * w
        ph = torch.exp(2j * np.pi * ow.PITCH * ((g.n_lo - background) + (g.n_hi - g.n_lo) * rho))
        for s in range(g.s):
            e = torch.fft.ifft2(torch.fft.fft2(e * ph[s]) * hdz) * w
        e = torch.fft.ifft2(torch.fft.fft2(e) * hout)
        return torch.einsum("nij,cij->nc", e.real ** 2 + e.imag ** 2, d)

    soft_steps = int(steps * 0.7)
    snap_at = sorted({0, 25, 50, 100, *range(200, steps, 100)})
    snaps, info, accs = [], [], []
    rng = np.random.default_rng(seed)
    t0 = time.time()
    say("geometry %s ; %d trainable cells ; %d steps of 64 digits ; seed %d ; background index %.2f" % (g, g.s * g.n * g.n, steps, seed, background))
    for i in range(steps):
        idx = rng.integers(0, len(ytr), 64)
        hard = i >= soft_steps
        beta = 48.0 if hard else 2.0 * 24 ** (i / soft_steps)
        amp = torch.tensor(ow.embed(g, xtr[idx]).astype(np.float32))
        p = run(amp, density(beta, hard))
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
        if i % 50 == 0:
            say("step %4d beta %5.1f %s loss %.4f recent acc %.3f light on detectors %.3f (%.0f s)" % (
                i, beta, "hard" if hard else "soft", loss.item(), np.mean(accs[-25:]), (p.sum(1) / tot).mean().item(), time.time() - t0))
    solid = (density(48.0, True).detach().numpy() > 0.5).astype(np.uint8)
    snaps.append(np.packbits(solid.reshape(-1)))
    info.append([steps, round(100 * float(np.mean(accs[-25:])), 1)])
    np.save(os.path.join(out, "solid.npy"), solid)
    np.save(os.path.join(out, "snaps.npy"), np.stack(snaps))
    json.dump(info, open(os.path.join(out, "snaps.json"), "w"))
    json.dump({"background": background, "n_lo": g.n_lo, "n_hi": g.n_hi, "steps": steps, "seed": seed}, open(os.path.join(out, "design.json"), "w"))
    ow.write_device(os.path.join(out, "device.bin"), g, solid)
    pred, eff = [], []
    for b in range(0, len(yte), 500):
        amp = ow.embed(g, xte[b:b + 500])
        p = ow.powers(g, ow.forward(g, amp, solid, background=background))
        pred.append(p.argmax(1))
        eff.append(p.sum(1) / (amp ** 2).sum((1, 2)))
    pred = np.concatenate(pred)
    np.save(os.path.join(out, "pred_oneway.npy"), pred.astype(np.uint8))
    say("FINAL one-way model, polymer-or-air block, 10000 unseen digits: accuracy %.4f ; light reaching a detector %.4f ; polymer fill %.4f ; %.0f s"
        % ((pred == yte).mean(), np.concatenate(eff).mean(), solid.mean(), time.time() - t0))


if __name__ == "__main__":
    main(sys.argv[1], int(sys.argv[2]) if len(sys.argv) > 2 else 1400, int(sys.argv[3]) if len(sys.argv) > 3 else 0,
         float(sys.argv[4]) if len(sys.argv) > 4 else 1.0, float(sys.argv[5]) if len(sys.argv) > 5 else 1.0)
