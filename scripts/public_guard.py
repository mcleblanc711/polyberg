"""Reject sensitive changes without echoing their contents."""

import os
import re
import subprocess
import sys


def git(*args):
    return subprocess.check_output(["git", *args])


def check(base, head):
    args = [base, head] if head else ["--cached"]
    paths = git("diff", "--no-renames", "--diff-filter=ACMRT", "--name-only", "-z", *args)
    for path in paths.split(b"\0"):
        if re.search(
            rb"(?i)(^(context|reports|live|data|journal|snapshots|design/screenshots)/|watchlist|\.local\.|\.sqlite|\.db$|(^|/)[^/]*\.env$|\.pem$|desk_key|\.jsonl$)",
            path,
        ):
            raise SystemExit("Private or mutable path blocked")
    patch = git("diff", "--no-renames", "--no-ext-diff", "-U0", *args)
    if re.search(
        rb"(?im)^\+.*(?:0x[a-f0-9]{40}\b|github_pat_\w{20}|gh[pousr]_\w{20}"
        rb"|-----BEGIN [A-Z ]*PRIVATE KEY|proxy_wallet[\x22']?\s*[:=]\s*[\x22']?0x)",
        patch,
    ):
        raise SystemExit("Possible credential or wallet blocked")


if __name__ == "__main__":
    if sys.argv[1] == "staged":
        check(None, None)
    else:
        ranges = (
            [(os.environ.get("BASE_SHA") or "origin/main") + "..HEAD"]
            if sys.argv[1] == "ci"
            else []
        )
        for line in [] if ranges else sys.stdin:
            _, new, _, old = line.split()
            if int(new, 16):
                ranges.append((old if int(old, 16) else "origin/main") + ".." + new)
        for span in ranges:
            if span.startswith("0" * 40):
                span = "HEAD^..HEAD"
            for sha in git("rev-list", span).decode().splitlines():
                check(sha + "^", sha)
