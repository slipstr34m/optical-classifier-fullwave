"""Project tests: the one-way model's basic properties, and the full-wave solver against exact answers."""
import filecmp
import os
import shutil
import subprocess

import numpy as np
import pytest

from carved_light import oneway as ow

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WAVE3D = os.path.join(ROOT, "solver", "wave3d")
needs_solver = pytest.mark.skipif(not (os.path.exists(WAVE3D) and shutil.which("mpirun")), reason="build solver/wave3d first (make -C solver)")


def test_models_agree_for_light_going_straight_ahead():
    g = ow.Geometry(n=32, s=4, gap_in=2, gap_out=2, pixn=14, pixsize=1, det=4, rows=ow.SMALL.rows)
    amp = np.ones((1, g.n, g.n))
    solid = np.ones((g.s, g.n, g.n), dtype=np.uint8)
    a = ow.forward(g, amp, solid, background=1.0)[0][12:20, 12:20]
    b = ow.forward(g, amp, solid, background=ow.N_POLY)[0][12:20, 12:20]
    assert np.allclose(a, b, atol=2e-2)            # equal up to ripples from the absorbing edges


def test_empty_block_conserves_power_away_from_edges():
    g = ow.Geometry(n=64, s=4, gap_in=2, gap_out=2, pixn=14, pixsize=2, det=8, rows=ow.SMALL.rows)
    y, x = np.mgrid[0:g.n, 0:g.n]
    amp = np.exp(-((x - 32.0) ** 2 + (y - 32.0) ** 2) / (2 * 4.0 ** 2))[None]
    out = ow.forward(g, amp, np.zeros((g.s, g.n, g.n), dtype=np.uint8))
    assert abs((np.abs(out) ** 2).sum() / (amp ** 2).sum() - 1) < 1e-3


def test_device_file_round_trip(tmp_path):
    g = ow.SMALL
    solid = (np.random.default_rng(0).random((g.s, g.n, g.n)) > 0.5).astype(np.uint8)
    p = tmp_path / "d.bin"
    ow.write_device(str(p), g, solid)
    raw = p.read_bytes()
    assert np.frombuffer(raw[:16], dtype="<i4").tolist() == [g.n, g.s, g.gap_in, g.gap_out]
    assert np.array_equal(np.unpackbits(np.frombuffer(raw[16:], dtype=np.uint8))[:solid.size].reshape(solid.shape), solid)


@needs_solver
def test_solver_matches_exact_answers_and_is_identical_across_rank_counts(tmp_path, monkeypatch):
    from carved_light import verify
    monkeypatch.setattr(verify, "ROOT", str(tmp_path))
    os.makedirs(tmp_path / "solver")
    os.symlink(WAVE3D, tmp_path / "solver" / "wave3d")
    res = verify.run("empty", r=4, ranks=4)
    assert res["error_detector_plane"] < 0.05
    one = tmp_path / "runs" / "verify" / "empty.r4.field"
    shutil.copy(one, tmp_path / "four_ranks.field")
    verify.run("empty", r=4, ranks=1)
    assert filecmp.cmp(one, tmp_path / "four_ranks.field", shallow=False)      # bit-identical for 1 and 4 ranks
    slab = verify.run("slab", r=4, ranks=4)
    assert slab["error_detector_plane"] < 0.08
    assert slab["oneway_model_error_same_case"] > 2 * slab["error_detector_plane"]
