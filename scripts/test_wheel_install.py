"""Build and install the FAHRPC wheel into a fresh temporary venv."""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main() -> None:
    uv = shutil.which("uv")
    if uv is None:
        raise SystemExit("uv is required on PATH")

    run([uv, "build"])

    wheels = sorted((ROOT / "dist").glob("fahrpc-*.whl"))
    if not wheels:
        raise SystemExit("No wheel found in dist/")
    wheel = wheels[-1]

    with tempfile.TemporaryDirectory() as tmp:
        venv = Path(tmp) / "venv"
        run([uv, "venv", str(venv)])

        python = _venv_python(venv)
        fahrpc = _venv_script(venv, "fahrpc")

        run([uv, "pip", "install", "--link-mode=copy", "--python", str(python), str(wheel)])
        run([str(python), "-c", "import fahrpc; import fahrpc.cli"])
        run([str(fahrpc), "--version"])


def run(args: list[str]) -> None:
    subprocess.run(args, cwd=ROOT, check=True)


def _venv_python(venv: Path) -> Path:
    if os.name == "nt":
        return venv / "Scripts" / "python.exe"
    return venv / "bin" / "python"


def _venv_script(venv: Path, name: str) -> Path:
    if os.name == "nt":
        return venv / "Scripts" / f"{name}.exe"
    return venv / "bin" / name


if __name__ == "__main__":
    main()
