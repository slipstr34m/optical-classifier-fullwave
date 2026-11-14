"""scripts/pull_artifacts.sh against stub ssh/rsync that act locally: paths with spaces survive (no eval),
gate mode keeps directory structure and contents, never collapses same-named files, resolves relative
entries against $KIT_CLUSTER_ARTIFACTS (jobs never write into the clone), and pulls nothing if a listed
path is missing."""
import os
import shutil
import stat
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _exec(p: Path, body: str):
    p.write_text(body)
    p.chmod(p.stat().st_mode | stat.S_IXUSR)


def _project(tmp_path):
    proj = tmp_path / "with space" / "demo"
    (proj / "scripts").mkdir(parents=True)
    for f in ("_kit_env.sh", "_cluster_ssh.sh", "pull_artifacts.sh"):
        shutil.copy(ROOT / "scripts" / f, proj / "scripts" / f)
    cluster = tmp_path / "cluster"
    (proj / "kit.env").write_text(
        "KIT_PROJECT=demo\nKIT_CLUSTER_HOST=fakehost\nKIT_CLUSTER_FQDN=localhost\nKIT_CLUSTER_USER=u\nKIT_ACCOUNT=acct\n"
        f"KIT_CLUSTER_PATH={cluster}/clone\nKIT_CLUSTER_ARTIFACTS={cluster}/artifacts\nKIT_CLUSTER_SCRATCH={cluster}/scratch\n")
    bins = tmp_path / "bin"
    bins.mkdir()
    log = tmp_path / "rsync_argv.txt"
    _exec(bins / "ssh", '#!/bin/bash\nfor last; do :; done\nexec bash -c "$last"\n')    # run the remote command here
    _exec(bins / "rsync", f'''#!/bin/bash
printf '%s\\n' "$@" >> "{log}"; echo "--" >> "{log}"
args=("$@"); n=${{#args[@]}}; src="${{args[$((n-2))]}}"; dst="${{args[$((n-1))]}}"; src="${{src#*:}}"
mkdir -p "$dst"   # rsync semantics: "dir/" copies the contents, "dir" or "file" copies the item into dst/
case "$src" in */) cp -RL "$src". "$dst";; *) cp -RL "$src" "$dst";; esac
''')
    env = dict(os.environ, PATH=f"{bins}:{os.environ['PATH']}")
    return proj, cluster, env, log


def _run(proj, env, *args):
    return subprocess.run(["bash", str(proj / "scripts" / "pull_artifacts.sh"), *args], capture_output=True, text=True,
                          env=env, cwd=proj)


def _tree(cluster):
    for rel, text in {"artifacts/a/elite/best.svg": "A", "artifacts/b/elite/best.svg": "B",
                      "artifacts/c/sheets/1.png": "one", "artifacts/c/sheets/2.png": "two",
                      "scratch/runs/7/sheet.png": "S", "clone/README.md": "clone"}.items():
        f = cluster / rel
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(text)


def test_all_mode_survives_a_space_in_the_laptop_path(tmp_path):
    proj, cluster, env, log = _project(tmp_path)
    _tree(cluster)
    p = _run(proj, env, "all")
    assert p.returncode == 0, p.stderr
    assert (proj / "artifacts" / "a" / "elite" / "best.svg").read_text() == "A"
    argv = log.read_text().splitlines()
    assert f"{proj}/artifacts/" in argv, "the destination reached rsync as ONE argument"
    assert any(a.startswith("ssh -o BatchMode=yes") for a in argv), "-e carries the BatchMode ssh"


def test_gate_mode_keeps_structure_contents_and_anchors(tmp_path):
    proj, cluster, env, _ = _project(tmp_path)
    _tree(cluster)
    (proj / "gates").mkdir()
    (proj / "gates" / "GATE_2.files").write_text(
        "# top drawings\na/elite/best.svg\nb/elite/best.svg\n\nc/sheets/\n"
        f"{cluster}/scratch/./runs/7/sheet.png\n")
    p = _run(proj, env, "gate", "2")
    assert p.returncode == 0, p.stderr
    out = proj / "artifacts" / "review" / "gate2"
    assert (out / "a" / "elite" / "best.svg").read_text() == "A"
    assert (out / "b" / "elite" / "best.svg").read_text() == "B", "same-named files must not collapse"
    assert sorted(x.name for x in (out / "c" / "sheets").iterdir()) == ["1.png", "2.png"], "directories come with contents"
    assert (out / "runs" / "7" / "sheet.png").read_text() == "S", "absolute entries keep the part below /./"
    assert not (out / "README.md").exists()


def test_gate_mode_pulls_nothing_if_a_path_is_missing(tmp_path):
    proj, cluster, env, log = _project(tmp_path)
    _tree(cluster)
    (proj / "gates").mkdir()
    (proj / "gates" / "GATE_3.files").write_text("a/elite/best.svg\nnot/there.svg\n")
    p = _run(proj, env, "gate", "3")
    assert p.returncode == 1 and "missing on the cluster" in p.stderr and "not/there.svg" in p.stderr
    assert not log.exists() or "best.svg" not in log.read_text()
    assert not (proj / "artifacts" / "review" / "gate3" / "a").exists()


def test_gate_mode_rejects_parent_references(tmp_path):
    proj, cluster, env, _ = _project(tmp_path)
    _tree(cluster)
    (proj / "gates").mkdir()
    (proj / "gates" / "GATE_4.files").write_text("../clone/README.md\n")
    p = _run(proj, env, "gate", "4")
    assert p.returncode == 2 and "bad entry" in p.stderr
