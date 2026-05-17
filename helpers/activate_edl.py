#!/usr/bin/env python3
"""Activate an EDL for rendering.

Creates/updates `<edit>/edl_active.json` as the single render contract. Before
switching, the previous active EDL is archived to `<edit>/edl_history/`.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import sys
from pathlib import Path


def next_history_path(history_dir: Path) -> Path:
    history_dir.mkdir(parents=True, exist_ok=True)
    versions: list[int] = []
    for item in history_dir.glob("edl_v*.json"):
        match = re.fullmatch(r"edl_v(\d+)\.json", item.name)
        if match:
            versions.append(int(match.group(1)))
    return history_dir / f"edl_v{(max(versions) + 1) if versions else 1}.json"


def archive(path: Path, history_dir: Path) -> Path | None:
    if not path.exists():
        return None
    resolved = path.resolve()
    if not resolved.exists():
        return None
    dest = next_history_path(history_dir)
    shutil.copy2(resolved, dest)
    return dest


def activate(edit_dir: Path, source: Path, copy: bool) -> dict[str, str | None]:
    edit_dir.mkdir(parents=True, exist_ok=True)
    source = (edit_dir / source).resolve() if not source.is_absolute() else source.resolve()
    if not source.exists():
        raise SystemExit(f"EDL source not found: {source}")

    active = edit_dir / "edl_active.json"
    archived = archive(active, edit_dir / "edl_history")
    active.unlink(missing_ok=True)

    mode = "copy"
    if not copy:
        try:
            active.symlink_to(os.path.relpath(source, active.parent))
            mode = "symlink"
        except OSError:
            shutil.copy2(source, active)
    else:
        shutil.copy2(source, active)

    return {
        "edit_dir": str(edit_dir),
        "active": str(active),
        "source": str(source),
        "mode": mode,
        "archived_previous": str(archived) if archived else None,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Set edit/edl_active.json")
    parser.add_argument("--edit-dir", required=True, type=Path, help="Edit directory")
    parser.add_argument(
        "--source",
        type=Path,
        default=Path("edl_confirmed.json"),
        help="Source EDL path, absolute or relative to edit dir",
    )
    parser.add_argument("--copy", action="store_true", help="Copy instead of symlink")
    args = parser.parse_args()

    result = activate(args.edit_dir.expanduser().resolve(), args.source, args.copy)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
