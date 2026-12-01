#!/usr/bin/env python3
"""Refresh graphify-out/ at the start of a conversation.

Runs the offline `graphify update .`. Graphify refuses to write a smaller graph when it cannot account for every
lost node, and then refuses again on each later run; one node is enough. Only then is the graph rebuilt with
`--force`, and the result is kept only if every file that still exists and had nodes before still has some.
Otherwise the previous outputs are put back. No semantic backend or database is used.
"""

from __future__ import annotations

import argparse
import contextlib
import importlib
import json
import os
import re
import shutil
import subprocess
import sys
from collections.abc import Callable, Iterator
from pathlib import Path

# The documented command must not leave local import caches behind.
sys.dont_write_bytecode = True

ROOT = Path(__file__).resolve().parents[1]
BACKUP_NAME = ".refresh-backup"
LOCK_NAME = ".refresh.lock"
# The files an update writes. Graphify's own cache and dated backup folders are left alone.
OUTPUTS = (
    "graph.json", "GRAPH_REPORT.md", "graph.html", "manifest.json", ".graphify_analysis.json",
    ".graphify_build_state.json", ".graphify_labels.json", ".graphify_labels.json.sig",
    ".graphify_labels.pending.json", ".graphify_root",
)
TIMEOUT_SECONDS = 1800
# Graphify 0.9.106 wording. Any other message is not forced.
_SMALLER_RE = re.compile(r"new graph has \d+ nodes but existing graph\.json has \d+\. Refusing to overwrite")


@contextlib.contextmanager
def exclusive_lock(path: Path) -> Iterator[bool]:
    """True while this process is the only refresh; the system drops the lock if the process dies."""
    descriptor = os.open(path, os.O_RDWR | os.O_CREAT, 0o600)
    held = False
    try:
        with contextlib.suppress(OSError):
            if os.name == "nt":
                msvcrt = importlib.import_module("msvcrt")
                msvcrt.locking(descriptor, msvcrt.LK_NBLCK, 1)
            else:
                fcntl = importlib.import_module("fcntl")
                fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
            held = True
        yield held
    finally:
        if held and os.name == "nt":
            with contextlib.suppress(OSError):
                os.lseek(descriptor, 0, os.SEEK_SET)
                msvcrt = importlib.import_module("msvcrt")
                msvcrt.locking(descriptor, msvcrt.LK_UNLCK, 1)
        os.close(descriptor)


def run_update(root: Path, force: bool) -> tuple[int, str]:
    """One `graphify update .` in `root`: its exit status and everything it printed."""
    # An inherited GRAPHIFY_FORCE would force the first run and skip the check below.
    environment = {key: value for key, value in os.environ.items() if key != "GRAPHIFY_FORCE"}
    environment["PYTHONIOENCODING"] = "utf-8"
    command = [shutil.which("graphify") or "graphify", "update", ".", *(["--force"] if force else [])]
    try:
        done = subprocess.run(
            command, cwd=root, env=environment, capture_output=True, text=True, encoding="utf-8",
            errors="replace", timeout=TIMEOUT_SECONDS, check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return 1, f"{exc}\n"
    return done.returncode, done.stdout + done.stderr


def _ascii(text: str) -> str:
    return text.encode("ascii", "backslashreplace").decode("ascii")


def _tail(output: str) -> str:
    lines = [line.strip() for line in output.splitlines() if line.strip()]
    return "\n".join(f"  {_ascii(line)[:300]}" for line in lines[-3:])


def _read_nodes(graph: Path) -> list[dict] | None:
    try:
        nodes = json.loads(graph.read_text(encoding="utf-8"))["nodes"]
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return nodes if isinstance(nodes, list) and all(isinstance(node, dict) for node in nodes) else None


def _source_files(nodes: list[dict]) -> set[str]:
    return {str(node["source_file"]) for node in nodes if node.get("source_file")}


def _save(out: Path) -> None:
    """Copy the outputs aside; the backup folder appears only once it is complete."""
    staging = out / f"{BACKUP_NAME}.tmp"
    shutil.rmtree(staging, ignore_errors=True)
    staging.mkdir()
    for name in OUTPUTS:
        if (out / name).is_file():
            shutil.copy2(out / name, staging / name)
    os.replace(staging, out / BACKUP_NAME)


def _restore(out: Path) -> None:
    backup = out / BACKUP_NAME
    for name in OUTPUTS:
        if (backup / name).is_file():
            staged = out / f"{name}.restore"
            shutil.copy2(backup / name, staged)
            os.replace(staged, out / name)
        else:
            (out / name).unlink(missing_ok=True)
    shutil.rmtree(backup)


def _forced_refresh(root: Path, update: Callable[[Path, bool], tuple[int, str]], say: Callable[[str], None]) -> int:
    out = root / "graphify-out"
    old = _read_nodes(out / "graph.json")
    if old is None:
        say("Cannot read graphify-out/graph.json, so the refused update was not forced.")
        return 1
    _save(out)
    keep = False
    try:
        code, output = update(root, True)
        new = _read_nodes(out / "graph.json")
        if code or not new:
            say(f"The forced graph update failed (exit {code}); the old graph was restored.\n{_tail(output)}")
            return 1
        emptied = sorted(name for name in _source_files(old) - _source_files(new) if (root / name).is_file())
        if emptied:
            listed = "\n".join(f"  {_ascii(name)}" for name in emptied[:10])
            say(
                f"The forced graph has no nodes left for {len(emptied)} file(s) that still exist, so the old graph "
                f"was restored. Check that they can be read and are still meant to be indexed:\n{listed}"
            )
            return 1
        keep = True
    finally:
        if keep:
            shutil.rmtree(out / BACKUP_NAME)
        else:
            _restore(out)
    remaining = {node.get("id") for node in new}
    semantic = sum(
        1 for node in old
        if node.get("_origin") == "semantic" and node.get("id") not in remaining
        and node.get("source_file") and (root / str(node["source_file"])).is_file()
    )
    say(
        "NOTICE: Graphify refused the smaller graph, so it was rebuilt with --force: "
        f"nodes {len(old)} -> {len(new)}; {semantic} semantic node(s) of existing files are gone."
    )
    return 0


def refresh(root: Path, update: Callable[[Path, bool], tuple[int, str]], say: Callable[[str], None]) -> int:
    """0 when the graph is refreshed or there is nothing to do, 1 when the old graph was left in place."""
    out = root / "graphify-out"
    if not (out / "graph.json").is_file() and not (out / BACKUP_NAME).is_dir():
        say("No graphify-out/graph.json, so there is nothing to refresh.")
        return 0
    with exclusive_lock(out / LOCK_NAME) as held:
        if not held:
            say("A graph refresh is already running; skipped.")
            return 0
        if (out / BACKUP_NAME).is_dir():
            _restore(out)
            say("Restored the graph that an interrupted refresh had left unchecked.")
        code, output = update(root, False)
        if code == 0:
            return 0
        # A refusal that names lost semantic nodes protects work that cost model calls: leave it to a person.
        if not _SMALLER_RE.search(output) or "saved semantic" in output:
            say(f"The graph update failed (exit {code}) and was not forced.\n{_tail(output)}")
            return 1
        return _forced_refresh(root, update, say)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--root", type=Path, default=ROOT, help="repository that holds graphify-out/")
    args = parser.parse_args(argv)
    if shutil.which("graphify") is None:
        print("graphify is not installed; skipped.")
        return 0
    return refresh(args.root.resolve(), run_update, print)


if __name__ == "__main__":
    raise SystemExit(main())
