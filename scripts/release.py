"""Release in one step: check dev, merge it into main, move prod to main. See docs/WORKFLOW.md.

python scripts/release.py          release
python scripts/release.py --dry    check and show what would move, push nothing
"""

from __future__ import annotations

import subprocess
import sys
import tempfile

REMOTE = "origin"
CHECK = ["scripts/check.sh"]
PRODS = ["guild-prod", "exchange-prod", "hotel-prod"]
CHANGELOG = ""


def git(*args: str, cwd: str | None = None) -> str:
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()


def is_ancestor(old: str, new: str) -> bool:
    return subprocess.run(["git", "merge-base", "--is-ancestor", old, new]).returncode == 0


def stop(reason: str) -> None:
    sys.exit(f"RESULT FAIL: {reason}. Nothing was pushed.")


def why_cannot_release(release: str) -> str:
    for prod in PRODS:
        if not is_ancestor(f"{REMOTE}/{prod}", release):
            return f"{prod} holds commits main does not"
    if CHANGELOG and subprocess.run(["git", "diff", "--quiet", f"{REMOTE}/{PRODS[0]}", release, "--", CHANGELOG]).returncode == 0:
        return f"{CHANGELOG} has no entry for this release; write it on dev first"
    return ""


def build_release(tree: str) -> str:
    """The commit main will move to: dev itself when main is behind it, else a merge of dev into main."""
    git("worktree", "add", "--detach", tree, f"{REMOTE}/main")
    if is_ancestor(f"{REMOTE}/main", f"{REMOTE}/dev"):
        git("checkout", "--detach", f"{REMOTE}/dev", cwd=tree)
    elif subprocess.run(["git", "merge", "-q", "--no-ff", "-m", "Release: dev into main", f"{REMOTE}/dev"], cwd=tree).returncode:
        stop("dev does not merge cleanly into main")
    return git("rev-parse", "HEAD", cwd=tree)


def main() -> None:
    dry = "--dry" in sys.argv
    refs = [f"+refs/heads/{b}:refs/remotes/{REMOTE}/{b}" for b in ["dev", "main", *PRODS]]
    git("fetch", "-q", REMOTE, *refs)
    tree = tempfile.mkdtemp(prefix="release-")
    try:
        release = build_release(tree)
        if all(git("rev-parse", f"{REMOTE}/{b}") == release for b in ["main", *PRODS]):
            print("RESULT PASS: prod already has dev. Nothing to release.")
            return
        reason = why_cannot_release(release)
        if reason:
            stop(reason)
        if subprocess.run(CHECK, cwd=tree).returncode:
            stop("the check failed")
        moving = git("log", "--oneline", "--no-merges", f"{REMOTE}/{PRODS[0]}..{release}")
        print(f"Releasing {release[:7]}:\n{moving}")
        if dry:
            print("RESULT PASS: dry run, nothing pushed.")
            return
        targets = [f"{release}:refs/heads/{b}" for b in ["main", *PRODS]]
        git("push", "--atomic", REMOTE, *targets)
        if is_ancestor(f"{REMOTE}/dev", release):
            subprocess.run(["git", "push", "-q", REMOTE, f"{release}:refs/heads/dev"])
        print(f"RESULT PASS: main and {', '.join(PRODS)} are at {release[:7]}.")
    finally:
        subprocess.run(["git", "worktree", "remove", "--force", tree], capture_output=True)


if __name__ == "__main__":
    main()
