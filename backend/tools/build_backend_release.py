"""Build a backend ZIP for deploy_backend.sh without local environment files."""

from __future__ import annotations

import hashlib
import re
import tomllib
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo


BACKEND = Path(__file__).resolve().parents[1]
VERSION = tomllib.loads((BACKEND / "pyproject.toml").read_text(encoding="utf-8"))[
    "project"
]["version"]
PACKAGE_VERSION = re.search(
    r'^__version__ = "([^"]+)"$',
    (BACKEND / "pdd_backend" / "__init__.py").read_text(encoding="utf-8"),
    re.MULTILINE,
)
if PACKAGE_VERSION is None or PACKAGE_VERSION.group(1) != VERSION:
    raise SystemExit("Package and project versions differ")

ROOT_FILES = {
    "pyproject.toml", "README.md", "prefect.yaml", "prefect.prod.yaml",
    "prefect.dmz-bridge.yaml", "prefect-worker-activar.sh",
    "prefect-worker-pdd.service", "prefect-worker-pdd-desa.service",
}
DIRECTORY_SUFFIXES = {
    "pdd_backend": {".py", ".sql", ".json", ".yaml", ".yml"},
    "contracts": {".sql", ".json", ".yaml", ".yml", ".md"},
    "tests": {".py", ".json", ".yaml", ".yml"},
    "tools": {".py", ".sh", ".ps1"},
}


def release_files() -> list[Path]:
    files = [BACKEND / name for name in ROOT_FILES]
    files.extend(BACKEND.glob(".env.*.example"))
    for dirname, suffixes in DIRECTORY_SUFFIXES.items():
        for path in (BACKEND / dirname).rglob("*"):
            if path.is_file() and path.suffix in suffixes:
                files.append(path)
    files = sorted(set(files), key=lambda path: path.relative_to(BACKEND).as_posix())
    for path in files:
        if not path.is_file() or path.is_symlink():
            raise SystemExit(f"Missing or symlinked release file: {path}")
        relative = path.relative_to(BACKEND)
        if any(part.startswith(".") for part in relative.parts[:-1]):
            raise SystemExit(f"Hidden release directory: {relative}")
    required = {
        "pyproject.toml", "prefect.yaml", "prefect.prod.yaml",
        "tools/deploy_backend.sh", "pdd_backend/__init__.py",
        "pdd_backend/jobs/daily_decas.py",
    }
    names = {path.relative_to(BACKEND).as_posix() for path in files}
    if not required <= names:
        raise SystemExit(f"Missing release files: {sorted(required - names)}")
    return files


def main() -> None:
    files = release_files()
    output = BACKEND.parent / f"pdd-backend-{VERSION}.zip"
    if output.exists():
        raise SystemExit(f"Release already exists: {output}")
    with ZipFile(output, "w", compression=ZIP_DEFLATED) as archive:
        for path in files:
            relative = path.relative_to(BACKEND).as_posix()
            info = ZipInfo(relative, date_time=(1980, 1, 1, 0, 0, 0))
            info.compress_type = ZIP_DEFLATED
            info.external_attr = (0o100755 if path.suffix == ".sh" else 0o100644) << 16
            payload = path.read_bytes()
            if path.suffix == ".sh":
                payload = payload.replace(b"\r\n", b"\n")
            archive.writestr(info, payload)
    digest = hashlib.sha256(output.read_bytes()).hexdigest()
    checksum = output.with_suffix(output.suffix + ".sha256")
    checksum.write_text(f"{digest}  {output.name}\n", encoding="ascii", newline="\n")
    print(f"{output.name} SHA256={digest} files={len(files)}")


if __name__ == "__main__":
    main()
