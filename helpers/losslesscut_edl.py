"""Round-trip video-draft-studio EDL ranges through LosslessCut CSV.

LosslessCut can import/export CSV files with three columns:

    segment start, segment end, label

This helper lets video-draft-studio hand AI-selected cuts to LosslessCut for manual
review, then pull the adjusted CSV back into a normal EDL.

Usage:
    python helpers/losslesscut_edl.py export --edl edit/edl.json
    python helpers/losslesscut_edl.py import --edl edit/edl.json --csv edit/losslesscut_adjusted.csv
"""

from __future__ import annotations

import argparse
import csv
import json
import subprocess
import sys
from pathlib import Path
from typing import Any


def read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, data: dict[str, Any]) -> None:
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def label_for_range(index: int, item: dict[str, Any]) -> str:
    parts = [f"{index + 1:02d}"]
    if item.get("beat"):
        parts.append(str(item["beat"]))
    if item.get("quote"):
        parts.append(str(item["quote"]))
    elif item.get("reason"):
        parts.append(str(item["reason"]))
    return " | ".join(parts)


def source_names(edl: dict[str, Any]) -> list[str]:
    names = []
    for item in edl.get("ranges", []):
        name = item.get("source")
        if name and name not in names:
            names.append(name)
    return names


def choose_source(edl: dict[str, Any], requested: str | None) -> str:
    names = source_names(edl)
    if not names:
        sys.exit("EDL has no ranges")
    if requested:
        if requested not in names:
            sys.exit(f"source not found in EDL ranges: {requested}")
        return requested
    if len(names) > 1:
        sys.exit(
            "EDL has multiple sources. Pass --source. Sources: "
            + ", ".join(names)
        )
    return names[0]


def export_csv(edl_path: Path, out_path: Path | None, source: str | None, open_file: bool) -> Path:
    edl = read_json(edl_path)
    selected_source = choose_source(edl, source)
    out = out_path or (edl_path.parent / f"losslesscut_{selected_source}.csv")
    rows = []
    for idx, item in enumerate(edl.get("ranges", [])):
        if item.get("source") != selected_source:
            continue
        rows.append([
            f"{float(item['start']):.3f}",
            f"{float(item['end']):.3f}",
            label_for_range(idx, item),
        ])

    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", encoding="utf-8", newline="") as f:
        writer = csv.writer(f)
        writer.writerows(rows)

    print(f"exported {len(rows)} ranges for {selected_source} -> {out}")
    source_path = edl.get("sources", {}).get(selected_source)
    if source_path:
        print(f"open this source in LosslessCut: {source_path}")
    print("LosslessCut: File -> Import project -> CSV, then export CSV after manual edits.")

    if open_file:
        subprocess.run(["open", "-R", str(out)], check=False)
        if source_path:
            subprocess.run(["open", str(source_path)], check=False)

    return out


def parse_float(value: str, field: str, row_num: int) -> float:
    value = value.strip()
    if not value:
        if field == "start":
            return 0.0
        raise ValueError(f"row {row_num}: {field} is empty")
    return float(value)


def import_csv(
    edl_path: Path,
    csv_path: Path,
    out_path: Path | None,
    source: str | None,
) -> Path:
    edl = read_json(edl_path)
    selected_source = choose_source(edl, source)

    ranges: list[dict[str, Any]] = []
    with csv_path.open("r", encoding="utf-8-sig", newline="") as f:
        reader = csv.reader(f)
        for row_num, row in enumerate(reader, start=1):
            if not row or all(not col.strip() for col in row):
                continue
            if len(row) < 2:
                raise ValueError(f"row {row_num}: expected at least start,end")
            start = parse_float(row[0], "start", row_num)
            end = parse_float(row[1], "end", row_num)
            if end <= start:
                raise ValueError(f"row {row_num}: end must be greater than start")
            label = row[2].strip() if len(row) >= 3 else ""
            ranges.append({
                "source": selected_source,
                "start": round(start, 3),
                "end": round(end, 3),
                "beat": label,
                "quote": label,
                "reason": "Adjusted in LosslessCut and imported via losslesscut_edl.py",
            })

    new_edl = dict(edl)
    new_edl["ranges"] = ranges
    new_edl["subtitles"] = None
    new_edl["total_duration_s"] = round(sum(r["end"] - r["start"] for r in ranges), 3)
    new_edl["manual_review"] = {
        "tool": "LosslessCut",
        "csv": str(csv_path.resolve()),
        "source": selected_source,
    }

    out = out_path or (edl_path.parent / "edl_losslesscut_imported.json")
    write_json(out, new_edl)
    print(f"imported {len(ranges)} ranges from {csv_path} -> {out}")
    return out


def main() -> None:
    parser = argparse.ArgumentParser(description="Export/import LosslessCut CSV EDLs")
    sub = parser.add_subparsers(dest="command", required=True)

    exp = sub.add_parser("export", help="Export video-draft-studio EDL ranges as LosslessCut CSV")
    exp.add_argument("--edl", type=Path, required=True)
    exp.add_argument("--out", type=Path, default=None)
    exp.add_argument("--source", default=None)
    exp.add_argument("--open", action="store_true", help="Reveal CSV and open source video on macOS")

    imp = sub.add_parser("import", help="Import adjusted LosslessCut CSV back to video-draft-studio EDL")
    imp.add_argument("--edl", type=Path, required=True)
    imp.add_argument("--csv", type=Path, required=True)
    imp.add_argument("--out", type=Path, default=None)
    imp.add_argument("--source", default=None)

    args = parser.parse_args()
    if args.command == "export":
        export_csv(args.edl.resolve(), args.out.resolve() if args.out else None, args.source, args.open)
    elif args.command == "import":
        import_csv(
            args.edl.resolve(),
            args.csv.resolve(),
            args.out.resolve() if args.out else None,
            args.source,
        )


if __name__ == "__main__":
    main()
