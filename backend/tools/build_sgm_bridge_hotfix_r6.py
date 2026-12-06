"""Arma el hotfix r6 del puente sin secretos ni estado local."""

from __future__ import annotations

import hashlib
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile


BACKEND = Path(__file__).resolve().parents[1]
OUTPUT = BACKEND.parent / "pdd-sgm-bridge-hotfix-r6.zip"
FILES = (
    "pdd_backend/jobs/sgm_bridge.py",
    "pdd_backend/flows/sgm_bridge.py",
    "tools/sgm_bridge_preflight_runtime.py",
    "tools/sgm_bridge_rpc_runtime_probe.py",
    "tools/install_sgm_bridge_hotfix.ps1",
    "prefect.dmz-bridge.yaml",
    "prefect.prod.yaml",
    ".env.sgm-bridge-prod.example",
)


def main() -> None:
    for relative in FILES:
        if not (BACKEND / relative).is_file():
            raise FileNotFoundError(BACKEND / relative)
    with ZipFile(OUTPUT, "w", compression=ZIP_DEFLATED) as archive:
        for relative in FILES:
            archive.write(BACKEND / relative, relative)
    digest = hashlib.sha256(OUTPUT.read_bytes()).hexdigest()
    OUTPUT.with_suffix(OUTPUT.suffix + ".sha256").write_text(
        f"{digest}  {OUTPUT.name}\n", encoding="ascii", newline="\n"
    )
    print(f"{OUTPUT.name} SHA256={digest} files={len(FILES)}")


if __name__ == "__main__":
    main()
