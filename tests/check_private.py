#!/usr/bin/env python3
"""Fail if a tracked file looks like it carries someone's private details: home-network
addresses, home folder paths, email addresses or tailnet names. Examples in the docs use
placeholders (your-pi.local, your-tailnet.ts.net) and documentation addresses (192.0.2.x).

  python3 tests/check_private.py      (CI runs it on every push)
"""
import re
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
CHECKS = [
    ("home-network address", re.compile(r"\b(?:10\.\d{1,3}|172\.(?:1[6-9]|2\d|3[01])|192\.168)\.\d{1,3}\.\d{1,3}\b")),
    ("home folder path", re.compile(r"/(?:Users|home)/(?!pi\b|runner\b|USER\b|you\b|your)[A-Za-z][\w.-]*")),
    ("email address", re.compile(r"\b[\w.+-]+@(?!users\.noreply\.github\.com|anthropic\.com|example\.|your-)[\w-]+(?:\.[\w-]+)*\.(?!local\b)[a-z]{2,}\b")),
    ("tailnet name", re.compile(r"\b(?!your)[\w-]+\.(?!your)[\w-]+\.ts\.net\b")),
]


def main():
    files = subprocess.run(["git", "ls-files"], cwd=REPO, capture_output=True, text=True, check=True).stdout.split()
    problems = []
    for name in files:
        path = REPO / name
        if path.suffix in (".png", ".jpg", ".gif", ".ico") or not path.is_file():
            continue
        for n, line in enumerate(path.read_text(errors="replace").splitlines(), 1):
            for label, rx in CHECKS:
                for m in rx.finditer(line):
                    problems.append(f"{name}:{n}: {label}: {m.group(0)}")
    if problems:
        print("Possible private details:\n  " + "\n  ".join(problems))
        print("\nReplace them with placeholders, or adjust tests/check_private.py if they're meant to be there.")
        return 1
    print(f"No private details found in {len(files)} files.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
