#!/usr/bin/env python3
"""Restore an archived EDL version.

Copies `<edit>/edl_history/edl_vN.json` back to `<edit>/edl.json` and activates
it for `render.py <edit_dir>`.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import sys
from pathlib import Path


def list_versions(edit_dir: Path) -> list[dict[str, str | int]]:
    out: list[dict[str, str | int]] = []
    for item in sorted((edit_dir / "edl_history").glob("edl_v*.json")):
        match = re.fullmatch(r"edl_v(\d+)\.json", item.name)
        if match:
            out.append({"version": int(match.group(1)), "path": str(item)})
    return out


def archive_current(edit_dir: Path) -> Path | None:
    current = edit_dir / "edl.json"
    if not current.exists():
        return None
    versions = list_versions(edit_dir)
    next_version = (max(int(item["version"]) for item in versions) + 1) if versions else 1
    dest = edit_dir / "edl_history" / f"edl_v{next_version}.json"
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(current, dest)
    return dest


def activate_current(edit_dir: Path) -> str:
    active = edit_dir / "edl_active.json"
    active.unlink(missing_ok=True)
    try:
        active.symlink_to(os.path.relpath(edit_dir / "edl.json", active.parent))
        return "symlink"
    except OSError:
        shutil.copy2(edit_dir / "edl.json", active)
        return "copy"


def restore(edit_dir: Path, version: int) -> dict[str, str | int | None]:
    source = edit_dir / "edl_history" / f"edl_v{version}.json"
    if not source.exists():
        available = ", ".join(str(item["version"]) for item in list_versions(edit_dir)) or "none"
        raise SystemExit(f"EDL version {version} not found. Available: {available}")
    archived = archive_current(edit_dir)
    dest = edit_dir / "edl.json"
    shutil.copy2(source, dest)
    mode = activate_current(edit_dir)
    return {
        "edit_dir": str(edit_dir),
        "restored_version": version,
        "source": str(source),
        "edl": str(dest),
        "active": str(edit_dir / "edl_active.json"),
        "active_mode": mode,
        "archived_current_before_restore": str(archived) if archived else None,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Restore edit/edl_history/edl_vN.json")
    parser.add_argument("--edit-dir", required=True, type=Path, help="Edit directory")
    parser.add_argument("--version", type=int, help="Version number to restore")
    parser.add_argument("--list", action="store_true", help="List archived versions")
    args = parser.parse_args()

    edit_dir = args.edit_dir.expanduser().resolve()
    if args.list:
        print(json.dumps(list_versions(edit_dir), ensure_ascii=False, indent=2))
        return 0
    if args.version is None:
        raise SystemExit("Provide --version N or --list")
    print(json.dumps(restore(edit_dir, args.version), ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
