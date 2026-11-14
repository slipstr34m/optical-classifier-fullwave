"""kit.gates and kit.publish: only a real, dated approval line passes a gate; a publish is a dry run
unless --go AND an approval; the upload uses a method the pinned hub has; the result is read back
anonymously and checked file by file; nothing that looks like a credential is published."""
import inspect
import json
from types import SimpleNamespace

import pytest

from kit import publish
from kit.gates import approvals, gate_approved
from kit.gates import main as gates_main

PLACEHOLDER = "__" + "HUMAN_NAME" + "__"     # spelled in pieces: bootstrap.sh fills the literal token
INSTRUCTIONS = """# Gate 6: publish
## How to approve
Append `APPROVED by Ada Lovelace <YYYY-MM-DD>` to this file, or say "approve" in chat.
NOT APPROVED yet
"""


def _gate(tmp_path, *lines):
    g = tmp_path / "GATE_6_publish.md"
    g.write_text(INSTRUCTIONS + "".join(line + "\n" for line in lines))
    return g


# ---------------------------------------------------------------- gates
def test_gate_needs_a_real_dated_approval_line(tmp_path):
    """HIGH (first project's review): the gate's own instructions satisfied a substring check."""
    g = _gate(tmp_path)
    assert not gate_approved(g)
    g.write_text(g.read_text() + "   APPROVED by Ada Lovelace 2026-12-09\n")
    assert not gate_approved(g)                                 # indented: not a line of its own
    g.write_text(g.read_text() + "APPROVED by Ada Lovelace 2026-12-09\n")
    assert gate_approved(g) and approvals(g) == [("Ada Lovelace", "2026-12-09")]


@pytest.mark.parametrize("line", [
    "Append `APPROVED by Ada Lovelace <YYYY-MM-DD>` to approve.",
    "APPROVED by <Name> <YYYY-MM-DD>",
    "APPROVED by Ada Lovelace <YYYY-MM-DD>",
    "APPROVED by Ada Lovelace YYYY-MM-DD",
    "  APPROVED by Ada Lovelace 2026-12-09",
    "\tAPPROVED by Ada Lovelace 2026-12-09",
    "> APPROVED by Ada Lovelace 2026-12-09",
    "- APPROVED by Ada Lovelace 2026-12-09",
    "`APPROVED by Ada Lovelace 2026-12-09`",
    "**APPROVED by Ada Lovelace 2026-12-09**",
    "<!-- APPROVED by Ada Lovelace 2026-12-09 -->",
    "APPROVED by Ada Lovelace 12/09/2026",
    "APPROVED by Ada Lovelace 2026-12-9",
    "APPROVED by Ada Lovelace 2026-13-45",
    "APPROVED by Ada Lovelace 2026-02-30",
    "APPROVED by Ada Lovelace 2026-12-09 once the typo is fixed",
    "APPROVED by Ada Lovelace on 2026-12-09?",
    "NOT APPROVED by Ada Lovelace 2026-12-09",
    "approved by Ada Lovelace 2026-12-09",
    "APPROVED by 2026-12-09",
    "APPROVED by Ada Lovelace",
    f"APPROVED by {PLACEHOLDER} 2026-12-09",
    "APPROVED by [Ada Lovelace] 2026-12-09",
])
def test_lines_that_are_not_an_approval(tmp_path, line):
    assert not gate_approved(_gate(tmp_path, line)), line


@pytest.mark.parametrize("line, who", [
    ("APPROVED by Ada Lovelace 2026-12-09", "Ada Lovelace"),
    ("APPROVED by Ada Lovelace 2026-12-09   ", "Ada Lovelace"),
    ("APPROVED by Ada  Lovelace 2026-12-09", "Ada Lovelace"),
    ("APPROVED by shresth 2026-12-09", "shresth"),
    ("APPROVED by Jean-Luc O'Neil Jr. 2026-12-09", "Jean-Luc O'Neil Jr."),
])
def test_lines_that_are_an_approval(tmp_path, line, who):
    g = _gate(tmp_path, line)
    assert gate_approved(g) and gate_approved(g, who)


def test_crlf_and_bom_files(tmp_path):
    g = tmp_path / "g.md"
    g.write_bytes("﻿APPROVED by Ada Lovelace 2026-12-09\r\nmore\r\n".encode("utf-8"))
    assert gate_approved(g)


def test_examples_in_code_fences_and_comments_do_not_count(tmp_path):
    g = _gate(tmp_path, "```", "APPROVED by Ada Lovelace 2026-12-09", "```",
              "~~~~", "APPROVED by Ada Lovelace 2026-12-10", "```", "a ``` line does not close a ~~~~ fence", "~~~~",
              "<!--", "APPROVED by Ada Lovelace 2026-12-11", "-->")
    assert not gate_approved(g)
    g.write_text(g.read_text() + "APPROVED by Ada Lovelace 2026-12-12\n")
    assert approvals(g) == [("Ada Lovelace", "2026-12-12")]


def test_a_named_approver_must_match(tmp_path):
    g = _gate(tmp_path, "APPROVED by Ada Lovelace 2026-12-09")
    assert gate_approved(g, "Ada Lovelace") and gate_approved(g, " Ada   Lovelace ")
    assert not gate_approved(g, "Grace Hopper") and not gate_approved(g, "Ada")
    assert not gate_approved(tmp_path / "missing.md")


def test_gates_cli(tmp_path, capsys):
    g = _gate(tmp_path)
    assert gates_main([str(g)]) == 1 and "NOT approved" in capsys.readouterr().out
    g.write_text(g.read_text() + "APPROVED by Ada Lovelace 2026-12-09\n")
    assert gates_main([str(g), "--name", "Ada Lovelace"]) == 0
    assert "Ada Lovelace 2026-12-09" in capsys.readouterr().out
    assert gates_main([str(g), "--name", "Grace Hopper"]) == 1


# ---------------------------------------------------------------- publish
FILES = ["README.md", "svg/a.svg"]


@pytest.fixture
def dataset(tmp_path):
    f = tmp_path / "hf_dataset"
    (f / "svg").mkdir(parents=True)
    (f / "svg" / "a.svg").write_text("<svg/>")
    (f / "README.md").write_text("card")
    (f / ".hidden").write_text("x")
    (f / ".cache" / "huggingface").mkdir(parents=True)
    (f / ".cache" / "huggingface" / "upload.lock").write_text("x")
    return f


@pytest.fixture
def hub(monkeypatch):
    """Replaces huggingface_hub.HfApi with a recorder: nothing leaves the laptop."""
    hf = pytest.importorskip("huggingface_hub")
    rec = SimpleNamespace(calls=[], siblings=list(FILES), private=False)

    class FakeHfApi:
        def __init__(self, token=None, **kw):
            rec.calls.append(("init", token))
            self.token = token

        def create_repo(self, repo_id, **kw):
            rec.calls.append(("create_repo", repo_id, kw))

        def upload_folder(self, **kw):
            rec.calls.append(("upload_folder", kw))
            return SimpleNamespace(oid="c0ffee", commit_url="https://huggingface.co/datasets/x/y/commit/c0ffee")

        def dataset_info(self, repo_id, **kw):
            rec.calls.append(("dataset_info", repo_id, self.token, kw))
            return SimpleNamespace(sha="c0ffee", private=rec.private,
                                   siblings=[SimpleNamespace(rfilename=f) for f in rec.siblings])

    monkeypatch.setattr(hf, "HfApi", FakeHfApi)
    return rec


def _args(dataset, gate, *extra):
    return ["--folder", str(dataset), "--repo", "x/y", "--gate", str(gate), *extra]


def test_dry_run_lists_files_and_size_and_uploads_nothing(dataset, tmp_path, hub, capsys):
    files, total = publish.file_list(dataset)
    assert [rel for rel, _ in files] == FILES and total == len("card") + len("<svg/>")
    assert publish.main(_args(dataset, tmp_path / "g.md")) == 0
    out = capsys.readouterr().out
    assert "dry run" in out and "svg/a.svg" in out and "README.md" in out and "TOTAL 2 files" in out
    assert ".hidden" not in out and "upload.lock" not in out
    assert hub.calls == []


def test_go_without_an_approval_line_is_refused(dataset, tmp_path, hub, capsys):
    gate = _gate(tmp_path)                                         # instructions only
    assert publish.main(_args(dataset, gate, "--go")) == 1
    assert "REFUSED" in capsys.readouterr().out and hub.calls == []
    gate.write_text(gate.read_text() + "APPROVED by Ada Lovelace 2026-12-09\n")
    assert publish.main(_args(dataset, gate, "--go", "--approver", "Grace Hopper")) == 1
    assert hub.calls == []


def test_go_with_approval_uploads_with_upload_folder_and_verifies_anonymously(dataset, tmp_path, hub, capsys):
    gate = _gate(tmp_path, "APPROVED by Ada Lovelace 2026-12-09")
    assert publish.main(_args(dataset, gate, "--go", "--approver", "Ada Lovelace")) == 0
    assert [c[0] for c in hub.calls] == ["init", "create_repo", "upload_folder", "init", "dataset_info"]
    assert hub.calls[0][1] is None                                 # the laptop's own login; no token passed in
    create = hub.calls[1][2]
    assert create["repo_type"] == "dataset" and create["exist_ok"] is True and create["private"] is False
    up = hub.calls[2][1]
    assert up["repo_id"] == "x/y" and up["repo_type"] == "dataset" and up["folder_path"] == str(dataset)
    assert ".*" in up["ignore_patterns"] and "**/.*" in up["ignore_patterns"]
    assert hub.calls[3][1] is False and hub.calls[4][2] is False and hub.calls[4][3]["token"] is False   # anonymous
    out = capsys.readouterr().out
    rec = json.loads(next(line for line in out.splitlines() if line.startswith("{")))
    assert rec["sha"] == "c0ffee" and rec["commit"] == "c0ffee" and rec["missing"] == 0 and rec["method"] == "upload_folder"
    assert "verified anonymously" in out


def test_files_missing_on_the_hub_fail_verification(dataset, tmp_path, hub, capsys):
    hub.siblings = ["README.md"]
    gate = _gate(tmp_path, "APPROVED by Ada Lovelace 2026-12-09")
    assert publish.main(_args(dataset, gate, "--go")) == 1
    assert "NOT VERIFIED" in capsys.readouterr().out


def test_a_failed_anonymous_read_back_is_not_verified(dataset, tmp_path, hub, monkeypatch, capsys):
    def refuse(repo):
        raise RuntimeError("401 Unauthorized")

    monkeypatch.setattr(publish, "_anonymous_info", refuse)
    gate = _gate(tmp_path, "APPROVED by Ada Lovelace 2026-12-09")
    assert publish.main(_args(dataset, gate, "--go")) == 1
    assert "reading it back anonymously failed" in capsys.readouterr().out


def test_a_private_dataset_is_read_back_with_the_login(dataset, tmp_path, hub, capsys):
    hub.private = True
    gate = _gate(tmp_path, "APPROVED by Ada Lovelace 2026-12-09")
    assert publish.main(_args(dataset, gate, "--go", "--private")) == 0
    assert [c[0] for c in hub.calls] == ["init", "create_repo", "upload_folder", "dataset_info"]
    assert hub.calls[1][2]["private"] is True and hub.calls[3][2] is None
    assert "verified with your login" in capsys.readouterr().out


def test_a_folder_that_holds_a_credential_is_refused(dataset, tmp_path, hub, capsys):
    (dataset / "notes.md").write_text("token: hf_" + "a" * 34 + "\n")
    (dataset / "deploy.key").write_text("x")
    gate = _gate(tmp_path, "APPROVED by Ada Lovelace 2026-12-09")
    for extra in ([], ["--go"]):
        assert publish.main(_args(dataset, gate, *extra)) == 2
    out = capsys.readouterr().out
    assert "notes.md (Hugging Face token)" in out and "deploy.key (key-like file name)" in out
    assert hub.calls == []


@pytest.mark.parametrize("text", ["sk-learn is a library", "see hf_dataset_card.md", "mask-image: none",
                                  "risk-free-and-fully-reproducible-results-for-everyone", "ghp_short"])
def test_ordinary_text_is_not_a_credential(tmp_path, text):
    f = tmp_path / "d"
    f.mkdir()
    (f / "README.md").write_text(text)
    assert publish.secret_hits(f, publish.file_list(f)[0]) == []


def test_nothing_to_publish(tmp_path, capsys):
    assert publish.main(_args(tmp_path / "nope", tmp_path / "g.md")) == 2
    (tmp_path / "empty").mkdir()
    assert publish.main(_args(tmp_path / "empty", tmp_path / "g.md")) == 2


def test_long_lists_are_truncated_unless_asked(tmp_path, capsys):
    f = tmp_path / "d"
    (f / "svg").mkdir(parents=True)
    for i in range(5):
        (f / "svg" / f"{i}.svg").write_text("<svg/>")
    assert publish.main(_args(f, tmp_path / "g.md", "--max-list", "2")) == 0
    assert "... and 3 more files" in capsys.readouterr().out
    assert publish.main(_args(f, tmp_path / "g.md", "--max-list", "0")) == 0
    out = capsys.readouterr().out
    assert all(f"svg/{i}.svg" in out for i in range(5)) and "more files" not in out


def test_uploader_prefers_upload_folder_and_falls_back_cleanly():
    both = SimpleNamespace(upload_folder=lambda **k: "f", upload_large_folder=lambda **k: "l")
    assert publish._uploader(both)[0] == "upload_folder"
    assert publish._uploader(SimpleNamespace(upload_large_folder=lambda **k: "l"))[0] == "upload_large_folder"
    with pytest.raises(RuntimeError, match="neither upload_folder nor upload_large_folder"):
        publish._uploader(SimpleNamespace())


def test_the_upload_uses_a_method_the_pinned_hub_has():
    """HIGH (first project's review): upload_large_folder does not exist in huggingface_hub 2.3.0."""
    hf = pytest.importorskip("huggingface_hub")
    for name in ("upload_folder", "create_repo", "dataset_info"):
        assert hasattr(hf.HfApi, name), name
    assert "api.upload_large_folder(" not in inspect.getsource(publish)
