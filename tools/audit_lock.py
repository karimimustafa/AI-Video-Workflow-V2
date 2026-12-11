#!/usr/bin/env python
"""Security audit of pixi.lock (spec 003).

- Every package in the lock (conda and PyPI, all platforms) must carry a sha256 hash, except videoflow itself
  (a local editable path).
- Every PyPI package is checked against the PyPI advisory database with pip-audit, using exact versions and
  hashes from the lock (nothing is installed).
- Conda packages (Python, ffmpeg and their native libraries) are listed with versions; pip-audit cannot check
  them, so they are reviewed by hand when the lock changes.

Run: pixi run -e dev audit
"""
from __future__ import annotations

import subprocess  # nosec B404
import sys
import tempfile
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent


def load(path: Path = ROOT / "pixi.lock") -> list[dict]:
    return yaml.safe_load(path.read_text(encoding="utf-8"))["packages"]


def unhashed(packages: list[dict]) -> list[str]:
    out = []
    for p in packages:
        url = p.get("conda") or p.get("pypi", "")
        if not p.get("sha256") and not (str(url).startswith(".") or p.get("name") == "videoflow"):
            out.append(str(url))
    return out


def pypi_requirements(packages: list[dict]) -> str:
    lines = sorted({f"{p['name']}=={p['version']} --hash=sha256:{p['sha256']}"
                    for p in packages if "pypi" in p and p.get("sha256")})
    return "\n".join(lines) + "\n"


def main() -> int:
    packages = load()
    bad = unhashed(packages)
    for u in bad:
        print(f"no hash: {u}")
    with tempfile.TemporaryDirectory() as d:
        req = Path(d, "pypi.txt")
        req.write_text(pypi_requirements(packages), encoding="utf-8")
        n = sum(1 for _ in req.read_text().splitlines())
        print(f"pip-audit on {n} PyPI packages from pixi.lock")
        r = subprocess.run([sys.executable, "-m", "pip_audit", "-r", str(req), "--disable-pip", "--require-hashes",  # nosec B603
                            "--progress-spinner", "off"])
    conda = sorted({p["conda"].rsplit("/", 1)[-1] for p in packages if "conda" in p})
    print(f"{len(conda)} conda packages, all hashed: Python {[c for c in conda if c.startswith('python-3')]}, "
          f"ffmpeg {[c for c in conda if c.startswith('ffmpeg-')]}")
    return 1 if bad or r.returncode else 0


if __name__ == "__main__":
    sys.exit(main())
