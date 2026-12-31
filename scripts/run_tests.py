#!/usr/bin/env python3
"""Cross-platform test runner: builds the CWA cps stub, validates providers, and runs pytest."""

import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def build_stub(out_dir: Path) -> None:
    cps_dir = out_dir / "cps"
    services_dir = cps_dir / "services"
    services_dir.mkdir(parents=True, exist_ok=True)
    (services_dir / "__init__.py").write_text("", encoding="utf-8")
    (cps_dir / "constants.py").write_text(
        'import os\n'
        'STATIC_DIR = os.path.join(os.path.dirname(__file__), "static")\n'
        'USER_AGENT = "Calibre-Web-Automated"\n',
        encoding="utf-8",
    )
    (cps_dir / "__init__.py").write_text(
        "from . import constants  # noqa: F401\n",
        encoding="utf-8",
    )
    sdk_cps = ROOT / "scripts" / "sdk" / "cps"
    for src in sdk_cps.rglob("*.py"):
        rel = src.relative_to(sdk_cps)
        dst = cps_dir / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)


def main() -> int:
    with tempfile.TemporaryDirectory(prefix="cwa_stub_") as tmp:
        stub_dir = Path(tmp)
        build_stub(stub_dir)

        env = os.environ.copy()
        env["PYTHONPATH"] = str(stub_dir)

        check = subprocess.run(
            [sys.executable, str(ROOT / "scripts" / "build_index.py"), "--check"],
            cwd=str(ROOT),
            env=env,
        )
        if check.returncode != 0:
            return check.returncode

        providers_dir = ROOT / "providers"
        for entry in sorted(providers_dir.iterdir()):
            if not entry.is_dir():
                continue
            test_env = os.environ.copy()
            test_env["PYTHONPATH"] = f"{stub_dir}{os.pathsep}{entry}"
            print(f"Running tests for {entry.name}...")
            res = subprocess.run(
                [sys.executable, "-m", "pytest", "-q", str(entry)],
                cwd=str(ROOT),
                env=test_env,
            )
            if res.returncode != 0:
                return res.returncode

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
