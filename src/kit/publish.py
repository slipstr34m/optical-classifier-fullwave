"""Publish an upload-ready folder as a Hugging Face dataset: from the LAPTOP, on the human's go, every time.

    python -m kit.publish --folder artifacts/hf_dataset --repo USER/NAME --gate gates/GATE_6_publish.md        # dry run
    python -m kit.publish --folder artifacts/hf_dataset --repo USER/NAME --gate gates/GATE_6_publish.md --go   # upload

The dry run (the default) lists the files and the total size: show them to the human before asking
for the go. --go uploads only when the gate file holds an approval line (kit.gates). It uses the
laptop's own `hf auth` login: the cluster never holds credentials, and this module never reads,
prints or writes a token. Then it verifies the result ANONYMOUSLY, as a reader would, and prints
the commit. huggingface_hub 2.3.0 has HfApi.upload_folder but no upload_large_folder (calling that
would crash at upload time); unchanged files are deduplicated server-side, so a re-upload sends only
what changed. Hidden files and directories are never uploaded, and a folder that looks like it holds
a credential is refused.
"""
from __future__ import annotations

import argparse
import json
import os
import re
from pathlib import Path

from kit.gates import gate_approved

IGNORE = [".*", "**/.*"]          # hidden files and directories stay local
SECRET_PATTERNS = {
    "Hugging Face token": re.compile(r"\bhf_[A-Za-z0-9]{30,}\b"),
    "GitHub token": re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{40,})\b"),
    "OpenAI/Anthropic-style key": re.compile(r"\bsk-(?:ant-|proj-)?(?=[A-Za-z0-9_-]*\d)[A-Za-z0-9_-]{32,}"),
    "Google API key": re.compile(r"\bAIza[0-9A-Za-z_-]{35}\b"),
    "private key": re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
}
TEXT_SUFFIXES = {".md", ".txt", ".json", ".jsonl", ".csv", ".tsv", ".yaml", ".yml", ".toml", ".cfg", ".ini",
                 ".py", ".sh", ".html", ".svg", ".log", ".env", ""}
SCAN_MAX_BYTES = 5_000_000


def file_list(folder: str | os.PathLike) -> tuple[list[tuple[str, int]], int]:
    """(relative path, size) of every file that would be uploaded, sorted, and their total size.
    Anything under a hidden name (a dotfile or a dot-directory) is skipped, as the upload skips it."""
    root = Path(folder)
    files = []
    for p in sorted(root.rglob("*")):
        rel = p.relative_to(root)
        if p.is_file() and not any(part.startswith(".") for part in rel.parts):
            files.append((rel.as_posix(), p.stat().st_size))
    return files, sum(s for _, s in files)


def secret_hits(folder: str | os.PathLike, files: list[tuple[str, int]]) -> list[str]:
    """Files that look like they hold a credential: key-like names, or token patterns in text files."""
    hits = []
    for rel, size in files:
        name = rel.rsplit("/", 1)[-1]
        if name.endswith((".key", ".pem")) or name in ("id_rsa", "id_ed25519", "credentials", "token"):
            hits.append(f"{rel} (key-like file name)")
            continue
        if Path(rel).suffix.lower() not in TEXT_SUFFIXES or size > SCAN_MAX_BYTES:
            continue
        text = (Path(folder) / rel).read_text(errors="ignore")
        hits += [f"{rel} ({what})" for what, pat in SECRET_PATTERNS.items() if pat.search(text)]
    return hits


def report(files: list[tuple[str, int]], total: int, repo: str, max_list: int = 200) -> None:
    for rel, size in files[:max_list] if max_list > 0 else files:
        print(f"  {size:>12,d}  {rel}")
    if 0 < max_list < len(files):
        print(f"  ... and {len(files) - max_list} more files (--max-list 0 lists them all)")
    by_dir: dict[str, list[int]] = {}
    for rel, size in files:
        d = rel.split("/", 1)[0] if "/" in rel else "."
        n_s = by_dir.setdefault(d, [0, 0])
        n_s[0] += 1
        n_s[1] += size
    for d, (n, s) in sorted(by_dir.items()):
        print(f"  {d + '/':24s} {n:7d} files {s / 1e6:12.1f} MB")
    print(f"TOTAL {len(files)} files, {total / 1e6:.1f} MB -> hf://datasets/{repo}")


def _api():
    """The laptop's authenticated client (`hf auth login` stores the token; we never touch it)."""
    from huggingface_hub import HfApi
    return HfApi()


def _anonymous_info(repo: str):
    """The dataset as an anonymous reader sees it (token=False: no credential is sent)."""
    from huggingface_hub import HfApi
    return HfApi(token=False).dataset_info(repo, token=False)


def _uploader(api) -> tuple[str, object]:
    """HfApi.upload_folder (present in the pinned hub 2.3.0); upload_large_folder only where a hub
    lacks upload_folder; a clear error, not an AttributeError, when neither exists."""
    for name in ("upload_folder", "upload_large_folder"):
        fn = getattr(api, name, None)
        if callable(fn):
            return name, fn
    try:
        from huggingface_hub import __version__ as version
    except ImportError:
        version = "(not installed)"
    raise RuntimeError(f"huggingface_hub {version} has neither upload_folder nor upload_large_folder")


def publish(folder: Path, repo: str, gate: Path, go: bool = False, approver: str | None = None,
            private: bool = False, message: str | None = None, max_list: int = 200) -> int:
    if not folder.is_dir():
        print(f"no folder {folder}: build the upload-ready folder first")
        return 2
    files, total = file_list(folder)
    if not files:
        print(f"{folder} has no files to publish")
        return 2
    report(files, total, repo, max_list)
    hits = secret_hits(folder, files)
    if hits:
        print("REFUSED: these files look like they hold credentials; remove them before publishing:")
        for h in hits:
            print(f"  {h}")
        return 2
    if not go:
        print(f"dry run: nothing uploaded. Show this list to the human; after an approval line in {gate}, add --go")
        return 0
    if not gate_approved(gate, approver):
        who = f" by {approver}" if approver else ""
        print(f"REFUSED: {gate} has no approval line{who} (a line of its own: APPROVED by <Name> <YYYY-MM-DD>)")
        return 1
    api = _api()
    api.create_repo(repo, repo_type="dataset", exist_ok=True, private=private)
    name, upload = _uploader(api)
    if name == "upload_folder":
        commit = upload(repo_id=repo, repo_type="dataset", folder_path=str(folder), ignore_patterns=IGNORE,
                        commit_message=message or f"{repo}: dataset build")
    else:
        commit = upload(repo_id=repo, repo_type="dataset", folder_path=str(folder), ignore_patterns=IGNORE)
    try:   # a private dataset refuses anonymous readers by design: read it back with the login instead
        info = api.dataset_info(repo) if private else _anonymous_info(repo)
    except Exception as e:  # noqa: BLE001 - any failure to read it back means "not verified"
        print(f"uploaded, but reading it back {'with your login' if private else 'anonymously'} failed: "
              f"{type(e).__name__}: {e}. Is the dataset private? (pass --private to verify with your login)")
        return 1
    remote = {s.rfilename for s in (getattr(info, "siblings", None) or [])}
    missing = [rel for rel, _ in files if rel not in remote]
    print(json.dumps({"repo": repo, "sha": info.sha, "private": getattr(info, "private", None), "method": name,
                      "commit": getattr(commit, "oid", None), "files": len(files), "missing": len(missing)}))
    if missing:
        print("NOT VERIFIED: missing on the Hub: " + ", ".join(missing[:20]) + (" ..." if len(missing) > 20 else ""))
        return 1
    print(f"verified {'with your login' if private else 'anonymously'}: record sha {info.sha} in the MANIFEST and CHANGELOG")
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="publish a folder as a Hugging Face dataset (dry run unless --go)")
    ap.add_argument("--folder", type=Path, required=True)
    ap.add_argument("--repo", required=True, help="USER/NAME on the Hub")
    ap.add_argument("--gate", type=Path, required=True, help="the publish gate file that must hold an approval line")
    ap.add_argument("--go", action="store_true", help="really upload (needs the approval line)")
    ap.add_argument("--approver", default=None, help="require the approval line to name this person")
    ap.add_argument("--private", action="store_true", help="create the dataset private (verified with your login)")
    ap.add_argument("--message", default=None, help="commit message")
    ap.add_argument("--max-list", type=int, default=200, help="files to list (0 = all)")
    a = ap.parse_args(argv)
    return publish(a.folder, a.repo, a.gate, a.go, a.approver, a.private, a.message, a.max_list)


if __name__ == "__main__":
    raise SystemExit(main())
