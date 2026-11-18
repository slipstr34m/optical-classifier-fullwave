"""Project tests: the cheap one-way models, the scorer, and the full-wave solver against exact answers.

Each solver test compares real (non-zero) data.  They are skipped when solver/wave3d has not been built
(make -C solver) or there is no mpirun.
"""
import dataclasses
import json
import os
import shutil
import subprocess

import numpy as np
import pytest

from optical_classifier import oneway as ow
from optical_classifier import verify

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WAVE3D = os.path.join(ROOT, "solver", "wave3d")
needs_solver = pytest.mark.skipif(not (os.path.exists(WAVE3D) and shutil.which("mpirun")), reason="build solver/wave3d first (make -C solver)")
SMALL_POCKETS = ow.Geometry(n=40, s=6, gap_in=4, gap_out=8, pixn=6, pixsize=2, det=4, rows=())


def solve(tmp_path, tag, g, solid, ranks=4, r=4, amp=None, extra=()):
    """Run the solver on a block and return the field on every coarse plane."""
    dev, pre = str(tmp_path / (tag + ".dev")), str(tmp_path / tag)
    ow.write_device(dev, g, solid)
    cmd = ["mpirun", "--oversubscribe", "-np", str(ranks), WAVE3D, "--dev", dev, "--out", pre, "--r", str(r), "--nlow", str(g.n_lo), *extra]
    if amp is not None:
        amp.astype(np.float32).tofile(pre + ".amp")
        cmd += ["--amp", pre + ".amp"]
    subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL)
    return ow.read_field(pre + ".field"), pre


def pocket_block(g, seed=0, air=0.12):
    rng = np.random.default_rng(seed)
    return (rng.random((g.s, g.n, g.n)) > air).astype(np.uint8)


def some_input(g, seed=1):
    rng = np.random.default_rng(seed)
    return ow.embed(g, (rng.random((1, g.pixn * g.pixn)) > 0.5).astype(float))[0]


def overlap(a, b):
    return float(abs(np.vdot(a, b)) / np.linalg.norm(a) / np.linalg.norm(b))


# ---------------------------------------------------------------- the cheap models

def test_models_agree_for_light_going_straight_ahead():
    g = ow.Geometry(n=32, s=4, gap_in=2, gap_out=2, pixn=14, pixsize=1, det=4, rows=ow.SMALL.rows)
    amp = np.ones((1, g.n, g.n))
    solid = np.ones((g.s, g.n, g.n), dtype=np.uint8)
    a = ow.forward(g, amp, solid, ow.THIN_MASK_AIR)[0][12:20, 12:20]
    b = ow.forward(g, amp, solid, ow.POLYMER)[0][12:20, 12:20]
    assert np.allclose(a, b, atol=2e-2)            # equal up to ripples from the absorbing edges


def test_the_fine_model_reduces_to_the_coarse_one_for_a_smooth_uniform_case():
    g = dataclasses.replace(ow.SMALL, s=4, gap_in=2, gap_out=2)
    y, x = np.mgrid[0:g.n, 0:g.n]
    amp = np.exp(-((x - 32.0) ** 2 + (y - 30.0) ** 2) / (2 * 4.0 ** 2))[None]
    solid = np.ones((g.s, g.n, g.n), dtype=np.uint8)
    coarse = ow.forward(g, amp, solid, ow.POLYMER)[0]
    fine = ow.forward(g, amp, solid, ow.POLYMER_FINE)[0]
    assert np.linalg.norm(fine - coarse) / np.linalg.norm(coarse) < 0.02


def test_empty_gaps_match_open_space_once_the_side_walls_absorb():
    """Regression for the wrap-around artefact: with no block, the one-way model must agree with exact propagation
    in open space on the detector cells; the first implementation let light re-enter from the opposite side."""
    g = dataclasses.replace(ow.SMALL, n_lo=1.0)
    amp = some_input(dataclasses.replace(g, pixn=14))
    solid = np.zeros((g.s, g.n, g.n), dtype=np.uint8)
    exact, _ = verify.exact_planes(g, amp, [0] * g.s, pad=8)
    det = ow.det_masks(g).sum(0) > 0
    err = lambda m: float(np.linalg.norm(ow.forward(g, amp[None], solid, m)[0][det] - exact[-1][det]) / np.linalg.norm(exact[-1][det]))
    fixed, first = err(ow.Model(1.0, True)), err(ow.Model(1.0, False))
    assert fixed < 0.05 and first > 2 * fixed


def test_device_file_round_trip(tmp_path):
    g = ow.SMALL
    solid = pocket_block(g)
    p = tmp_path / "d.bin"
    ow.write_device(str(p), g, solid)
    raw = p.read_bytes()
    assert np.frombuffer(raw[:16], dtype="<i4").tolist() == [g.n, g.s, g.gap_in, g.gap_out]
    assert np.array_equal(np.unpackbits(np.frombuffer(raw[16:], dtype=np.uint8))[:solid.size].reshape(solid.shape), solid)


def test_trained_model_is_the_evaluated_model():
    torch = pytest.importorskip("torch")
    from optical_classifier.design import constants, detector_powers
    g = dataclasses.replace(ow.SMALL, s=6, n_lo=1.3)
    solid = pocket_block(g, air=0.3)
    amp = np.stack([some_input(g, 1), some_input(g, 2)])
    for model in (ow.Model(1.0, False), ow.POLYMER, ow.Model(1.5, True, 3, 2)):
        ref = ow.powers(g, ow.forward(g, amp, solid, model))
        got = detector_powers(g, model, constants(g, model), torch.tensor(amp.astype(np.float32)), torch.tensor(solid.astype(np.float32)),
                              save_memory=model.up > 1).numpy()
        assert np.abs(got / ref - 1).max() < 1e-3, model.name


def test_scoring_from_single_pixel_fields_equals_scoring_each_image():
    pytest.importorskip("torch")
    from optical_classifier.design import pixel_basis, score_from_basis
    g = dataclasses.replace(ow.SMALL, s=4, gap_in=2, gap_out=6)
    solid = pocket_block(g, air=0.3)
    rng = np.random.default_rng(3)
    x, y = rng.random((40, g.pixn * g.pixn)), rng.integers(0, 10, 40)
    res = score_from_basis(g, pixel_basis(g, solid, ow.POLYMER), x, y)
    direct = ow.powers(g, ow.forward(g, ow.embed(g, x), solid, ow.POLYMER))
    assert np.allclose(res["powers"], direct, rtol=1e-9)
    assert np.array_equal(res["pred"], direct.argmax(1))
    assert abs(res["accuracy"] - float((direct.argmax(1) == y).mean())) < 1e-12


def test_committed_result_files_are_strict_json():
    for sub in ("honesty", "scores", "verify", "convergence"):
        folder = os.path.join(ROOT, "artifacts", sub)
        for name in sorted(os.listdir(folder)) if os.path.isdir(folder) else []:
            if name.endswith(".json"):
                json.loads(open(os.path.join(folder, name)).read(), parse_constant=lambda c: pytest.fail("%s holds %s" % (name, c)))


# ---------------------------------------------------------------- the full-wave solver

@needs_solver
def test_solver_matches_exact_answers_in_front_of_inside_and_behind_a_slab(tmp_path, monkeypatch):
    """The plane inside and the plane in front are the regression for the half-cell offset of the block in z
    (they were 50% and 14% off at r = 4 before it was fixed; the detector plane alone cannot see it)."""
    monkeypatch.setattr(verify, "ROOT", str(tmp_path))
    os.makedirs(tmp_path / "solver")
    os.symlink(WAVE3D, tmp_path / "solver" / "wave3d")
    empty = verify.run("empty", r=4, ranks=4, pad=8)
    assert empty["error_detector_plane"] < 0.05 and empty["error_plane_0_vs_launched_field"] < 0.02
    slab = verify.run("slab5", r=4, ranks=4, pad=8)
    assert slab["error_detector_plane"] < 0.08
    # at r = 4 the reflection of a polymer/air face is 17% too strong (2nd-order interface error), which shows in front
    assert slab["error_plane_in_front"] < 0.12 and slab["error_plane_inside"] < 0.12
    assert slab["oneway_model_A_air_error_detector_plane"] > 2 * slab["error_detector_plane"]
    low = verify.run("slab_low", r=4, ranks=4, pad=8)          # the second material goes through --nlow
    assert low["error_detector_plane"] < 0.08 and low["error_plane_inside"] < 0.12


@needs_solver
def test_solver_output_is_identical_for_every_way_of_cutting_an_odd_sized_block(tmp_path):
    """9 coarse cells at r = 4 is 36 fine cells: split in x it gives widths (18, 12, 9) that are not multiples of the
    vector width, which is where a build with -ffast-math produced different last bits."""
    g = ow.Geometry(n=9, s=3, gap_in=2, gap_out=3, pixn=14, pixsize=2, det=2, rows=())
    solid = pocket_block(g, air=0.4)
    amp = np.random.default_rng(1).random((g.n, g.n))
    one, _ = solve(tmp_path, "np1", g, solid, ranks=1, amp=amp)
    assert np.count_nonzero(one) > 0.9 * one.size
    for ranks, dims in ((8, "0,0,0"), (4, "1,1,4"), (3, "1,1,3"), (4, "2,2,1"), (6, "0,0,0")):
        _, pre = solve(tmp_path, "np%d_%s" % (ranks, dims.replace(",", "")), g, solid, ranks=ranks, amp=amp, extra=("--dims", dims))
        assert open(pre + ".field", "rb").read() == open(str(tmp_path / "np1.field"), "rb").read(), (ranks, dims)


@needs_solver
def test_solver_is_linear_and_pixel_input_equals_the_same_image_from_a_file(tmp_path):
    g = SMALL_POCKETS
    solid = pocket_block(g)
    px = ["--pixn", str(g.pixn), "--pixsize", str(g.pixsize), "--volume", "0"]
    a, _ = solve(tmp_path, "p7", g, solid, extra=("--pixel", "7", *px))
    b, _ = solve(tmp_path, "p22", g, solid, extra=("--pixel", "22", *px))
    eye = np.eye(g.pixn * g.pixn)
    same, _ = solve(tmp_path, "a7", g, solid, amp=ow.embed(g, eye[7:8])[0], extra=("--volume", "0"))
    both, _ = solve(tmp_path, "a7_22", g, solid, amp=ow.embed(g, eye[7:8] + 0.5 * eye[22:23])[0], extra=("--volume", "0"))
    assert np.abs(a).max() > 0
    assert np.array_equal(a, same)
    assert np.linalg.norm(both - (a + 0.5 * b)) / np.linalg.norm(both) < 1e-4


@needs_solver
def test_solver_and_fine_one_way_model_agree_on_a_block_with_air_pockets_only_in_the_right_orientation(tmp_path):
    """Guards the conventions the two codes share (axis order, layer order, where a sample sits) and the fix for the
    cheap model's lateral sampling: with 3 x 3 samples per cell it must track the solver on an air-pocket block."""
    g = SMALL_POCKETS
    solid = pocket_block(g)
    amp = some_input(g)
    full, _ = solve(tmp_path, "pockets", g, solid, amp=amp, extra=("--volume", "0"))
    c = slice(10, g.n - 10)
    score = lambda s, m=ow.Model(1.5, True, 3, 2): overlap(ow.forward(g, amp[None], s, m)[0][c, c], full[-1][c, c])
    right = score(solid)
    assert right > 0.93
    assert right > score(solid, ow.POLYMER) + 0.02               # resolving the cell edges matters
    for wrong in (solid.transpose(0, 2, 1), solid[:, :, ::-1], solid[::-1]):
        assert score(np.ascontiguousarray(wrong)) < right - 0.1


@needs_solver
def test_backward_run_gives_the_same_gradient_as_changing_one_cell_at_a_time(tmp_path):
    """The gradient of the design loss with respect to every cell costs one backward run; for three cells it is
    compared with the brute-force derivative (that cell's polymer fraction lowered by 10 and 20 steps of 1/255)."""
    g = ow.Geometry(n=40, s=6, gap_in=4, gap_out=8, pixn=6, pixsize=2, det=4, rows=((14, (12, 20, 28)), (20, (11, 17, 23, 29)), (26, (12, 20, 28))))
    solid = pocket_block(g).astype(np.float32)
    amp = some_input(g)
    masks = ow.det_masks(g)
    detmap = np.full((g.n, g.n), 255, dtype=np.uint8)
    for c in range(10):
        detmap[masks[c] > 0] = c
    detmap.tofile(str(tmp_path / "det.u8"))
    ow.write_device(str(tmp_path / "block.dev"), g, solid)
    amp.astype(np.float32).tofile(str(tmp_path / "in.amp"))

    def run(tag, rho, grad):
        pre = str(tmp_path / tag)
        rho.astype(np.float32).tofile(pre + ".rho")
        cmd = ["mpirun", "--oversubscribe", "-np", "4", WAVE3D, "--dev", str(tmp_path / "block.dev"), "--rho", pre + ".rho", "--amp", str(tmp_path / "in.amp"),
               "--out", pre, "--r", "4", "--volume", "0", "--detmap", str(tmp_path / "det.u8"), "--label", "3"] + (["--grad", "1"] if grad else [])
        subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL)
        return json.load(open(pre + ".json"))

    base = run("base", solid, True)
    p = np.array(base["detector_powers"])
    z = 20 * p / p.sum()
    assert abs(base["loss"] - (-(z[3] - np.log(np.exp(z).sum())) - 0.2 * np.log(p.sum() / (amp ** 2).sum() + 1e-6))) < 1e-6
    grad = np.fromfile(str(tmp_path / "base.grad"), dtype=np.float32).reshape(solid.shape)
    polymer = np.argwhere(solid > 0.5)
    order = np.argsort(-np.abs(grad[solid > 0.5]))
    for idx in (tuple(polymer[order[0]]), tuple(polymer[order[2]]), tuple(polymer[order[5]])):
        f = [base["loss"]]
        for step in (10 / 255, 20 / 255):
            rho = solid.copy()
            rho[idx] -= step
            f.append(run("fd", rho, False)["loss"])
        fd = -(-3 * f[0] + 4 * f[1] - f[2]) / (2 * 10 / 255)
        assert abs(grad[idx] / fd - 1) < 0.05, (idx, float(grad[idx]), fd)


@pytest.mark.skipif(not os.path.exists(os.path.join(ROOT, "data", "train_x28.u8")), reason="needs MNIST in data/")
def test_the_block_that_is_kept_is_the_one_that_did_best_on_digits_kept_out_of_training(tmp_path, capsys):
    import re

    from optical_classifier import design
    first, nxt = str(tmp_path / "first"), str(tmp_path / "next")
    design.main([first, "--steps", "3", "--batch", "8"])
    with pytest.raises(SystemExit):
        design.main([nxt, "--steps", "2", "--batch", "8", "--init", first, "--eval-every", "1"])     # nothing held out
    design.main([nxt, "--steps", "4", "--batch", "8", "--init", first, "--lr", "0.2", "--holdout", "500", "--eval-every", "2"])
    capsys.readouterr()
    meta = json.load(open(os.path.join(nxt, "design.json")))
    checks = [(int(s), float(a)) for s, a in re.findall(r"validation at step +(\d+): ([0-9.]+) on 500 held-out", open(os.path.join(nxt, "train.log")).read())]
    assert [s for s, _ in checks] == [0, 2, 4] and meta["holdout"] == 500
    best = max(a for _, a in checks)
    assert abs(meta["validation_accuracy_kept"] - best) < 5e-5 and abs(meta["validation_accuracy_first_check"] - checks[0][1]) < 5e-5
    assert meta["kept_step"] == next(s for s, a in checks if a == best)                # the first of equals
    g, model = design.read_design(nxt)
    x, y = design.load(g, "train")
    kept = design.score_from_basis(g, design.pixel_basis(g, np.load(os.path.join(nxt, "solid.npy")), model), x[-500:], y[-500:])
    assert abs(kept["accuracy"] - best) < 5e-5                                         # solid.npy is that block


def page_build():
    import importlib.util
    spec = importlib.util.spec_from_file_location("page_build", os.path.join(ROOT, "page", "build.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_fields_stored_for_the_page_keep_their_values():
    quantise = page_build().quantise
    rng = np.random.default_rng(0)
    a = (rng.standard_normal((5, 300)) + 1j * rng.standard_normal((5, 300))) * rng.uniform(1e-3, 10, (5, 1))
    a[3] = 0                                                       # a pixel that sends no light anywhere
    for bits, top in ((16, 32767), (8, 127)):
        q, scale = quantise(a, bits)
        back = (q[..., 0] + 1j * q[..., 1]) * scale[:, None]
        assert q.shape == (5, 300, 2) and q.dtype.itemsize == bits // 8 and np.abs(q).max() == top
        assert (np.abs(back - a).max(1) <= scale * 0.7072).all() and scale[3] == 0 and not q[3].any()
    b = a.reshape(5, 3, 100)                                       # one scale per pixel and plane
    q, scale = quantise(b, 8)
    assert scale.shape == (5, 3) and (np.abs(q).max((2, 3))[[0, 1, 2, 4]] == 127).all()


def test_every_blank_in_the_page_template_is_filled_by_the_build():
    import re
    blanks = set(re.findall(r"__[A-Z]+__", open(os.path.join(ROOT, "page", "template.html"), encoding="utf-8").read()))
    filled = set(re.findall(r'"(__[A-Z]+__)"', open(os.path.join(ROOT, "page", "build.py")).read()))
    assert blanks == filled and len(blanks) > 5


def test_the_page_stores_planes_inside_and_behind_the_block_but_not_its_faces():
    from types import SimpleNamespace
    p = page_build().stored_planes(SimpleNamespace(gap_in=8, s=32, m=64))
    assert p == list(range(9, 40, 2)) + [41, 44, 48, 52, 56, 60]
    assert 8 not in p and 40 not in p and p == sorted(set(p)) and 0 < p[0] and p[-1] < 64


def test_page_data_as_text_decodes_back_to_the_same_bytes():
    import base64
    b = page_build()
    small = bytes(range(256)) * 10
    assert list(b.text_chunks("det", small)) == ["det.txt"]
    big = os.urandom(b.TEXT_CHUNK // 4 * 3 * 2 + 1000)                 # just over two files' worth
    chunks = b.text_chunks("planes", big)
    assert list(chunks) == ["planes.0.txt", "planes.1.txt", "planes.2.txt"]
    assert all(len(c) <= b.TEXT_CHUNK + 1 for c in chunks.values())
    assert b"".join(base64.b64decode(c.strip()) for c in chunks.values()) == big      # each file decodes alone


def test_the_page_for_a_web_server_has_one_charset_and_one_viewport():
    import re
    b = page_build()
    t = open(os.path.join(ROOT, "page", "template.html"), encoding="utf-8").read()
    assert t.startswith('<meta charset="utf-8">')                    # within the first 1024 bytes of the text variant
    page = b.standalone(t)
    assert page.startswith("<!doctype html>") and page.count("<meta charset") == 1 and len(re.findall(r'name="viewport"', page)) == 1
    assert page.index("</head>") < page.index("<main>")


def test_a_rebuild_removes_only_data_files_of_earlier_builds():
    import re
    pat = page_build().OLD_FILES
    for f in ("det.bin", "planes.bin", "planes.0.txt", "planes.12.txt", "vol.txt", "vol.bin", "block.txt"):
        assert re.fullmatch(pat, f)
    for f in ("index.html", "build.json", "optical-classifier-fullwave.html", "det.json", "planes.0.txt.bak"):
        assert not re.fullmatch(pat, f)


def page_obsidian():
    import importlib.util
    spec = importlib.util.spec_from_file_location("page_obsidian", os.path.join(ROOT, "page", "obsidian.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_files_packed_for_obsidian_are_images_that_give_back_every_byte(tmp_path):
    import struct
    import zlib
    o = page_obsidian()
    head = o.png_1x1()
    assert head[:8] == b"\x89PNG\r\n\x1a\n" and head.count(b"IEND") == 1 and head.endswith(b"IEND\xaeB`\x82")
    pos = 8
    while pos < len(head):                                          # every chunk's CRC is right, so viewers accept it
        n, kind = struct.unpack(">I4s", head[pos:pos + 8])
        assert struct.unpack(">I", head[pos + 8 + n:pos + 12 + n])[0] == zlib.crc32(kind + head[pos + 8:pos + 8 + n]) & 0xFFFFFFFF
        pos += 12 + n
    for data in (b"", b"IEND" * 3 + os.urandom(5000), os.urandom(70000)):   # payload text that looks like a chunk is kept
        assert o.unwrap(o.wrap(data)) == data
    with pytest.raises(ValueError):
        o.unwrap(b"not a png" * 1000)
    dist = tmp_path / "dist"
    dist.mkdir()
    parts = {"index.html": b"<!doctype html><head></head>", "det.bin": os.urandom(999), "block.bin": os.urandom(33), "planes.bin": os.urandom(4001)}
    for name, data in parts.items():
        (dist / name).write_bytes(data)
    packed = o.pack(str(dist))
    assert o.unwrap(packed["ocf-page.png"]) == parts["index.html"] and o.unwrap(packed["ocf-det.png"]) == parts["det.bin"]
    assert o.unwrap(packed["ocf-planes-1.png"]) + o.unwrap(packed["ocf-planes-2.png"]) == parts["planes.bin"]


def test_the_obsidian_loader_asks_for_exactly_the_packed_files_and_the_pages_data_names():
    import re
    o = page_obsidian()
    js = open(o.LOADER, encoding="utf-8").read()
    assert o.loader_names(js) == {"ocf-page.png", "ocf-det.png", "ocf-block.png", "ocf-planes-1.png", "ocf-planes-2.png"}
    files = re.search(r"var OCF_FILES = \{(.*?)\};", js, re.S).group(1)
    assert set(re.findall(r"'([a-z]+\.bin)'", files)) == {"det.bin", "block.bin", "planes.bin"}   # what build.py names them
    assert re.findall(r"'(planes\.bin)': \['assets/ocf-planes-1\.png', 'assets/ocf-planes-2\.png'\]", files)   # halves in order
    assert js.strip().startswith(o.BEGIN) and js.strip().endswith(o.END)


def test_installing_the_obsidian_loader_replaces_only_the_marked_block():
    o = page_obsidian()
    loader = open(o.LOADER, encoding="utf-8").read()
    site = "(function () {\n  var a = 1;\n  /* >>> LIGHT DEMO */\n  /* <<< LIGHT DEMO */\n  setupOcf();\n})();\n"
    once = o.install_loader(site, loader)
    assert once.startswith("(function () {\n  var a = 1;\n  /* >>> LIGHT DEMO") and once.endswith("/* <<< LIGHT DEMO */\n  setupOcf();\n})();\n")
    assert o.install_loader(once, loader) == once and once.count(o.BEGIN) == 1
    with pytest.raises(SystemExit):
        o.install_loader("(function () {})();", loader)
