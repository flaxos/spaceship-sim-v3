"""Stdlib-Only OOXML (.xlsx) Exporter for the ShipOS STE-300 Review Workbook.

Generates a clean multi-sheet Excel workbook directly from the normative JSON
files in `data/copy/` with zero third-party dependencies (`openpyxl`/`pandas`
not required), so Flax can review and sign off vocabulary, deprecated terms,
story proposals, franchise display mappings, and exceptions in Excel while
Git tracks the diffable JSON sources of truth.

Usage:
    python3 -m tools.export_ste300_xlsx --out build/ste300_review_workbook.xlsx
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape
import zipfile

ROOT = Path(__file__).resolve().parents[1]
COPY_DIR = ROOT / "data" / "copy"
DEFAULT_OUT = ROOT / "build" / "ste300_review_workbook.xlsx"


def _col_letter(idx: int) -> str:
    """Convert 1-based column index to Excel letters (1->A, 27->AA)."""
    out: list[str] = []
    n = idx
    while n > 0:
        n, rem = divmod(n - 1, 26)
        out.append(chr(65 + rem))
    return "".join(reversed(out))


def _sheet_xml(rows: list[list[Any]], col_widths: list[int] | None = None) -> str:
    parts: list[str] = [
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>',
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">',
    ]
    if col_widths:
        parts.append("<cols>")
        for i, w in enumerate(col_widths, 1):
            parts.append(f'<col min="{i}" max="{i}" width="{w}" customWidth="1"/>')
        parts.append("</cols>")
    parts.append("<sheetData>")
    for r_idx, row in enumerate(rows, 1):
        style_attr = ' s="1"' if r_idx == 1 else ""
        parts.append(f'<row r="{r_idx}">')
        for c_idx, val in enumerate(row, 1):
            ref = f"{_col_letter(c_idx)}{r_idx}"
            if isinstance(val, (int, float)) and not isinstance(val, bool):
                parts.append(f'<c r="{ref}"{style_attr}><v>{val}</v></c>')
            else:
                txt = escape(str(val if val is not None else ""))
                parts.append(f'<c r="{ref}" t="inlineStr"{style_attr}><is><t xml:space="preserve">{txt}</t></is></c>')
        parts.append("</row>")
    parts.append("</sheetData></worksheet>")
    return "".join(parts)


def _write_xlsx(out_path: Path, sheets: list[tuple[str, list[list[Any]], list[int]]]) -> int:
    out_path.parent.mkdir(parents=True, exist_ok=True)

    content_types = [
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>',
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">',
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>',
        '<Default Extension="xml" ContentType="application/xml"/>',
        '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>',
        '<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>',
    ]
    wb_sheets = []
    wb_rels = [
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>',
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">',
        '<Relationship Id="rIdStyle" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>',
    ]

    for idx, (name, _, _) in enumerate(sheets, 1):
        safe_name = escape(name[:31])
        content_types.append(
            f'<Override PartName="/xl/worksheets/sheet{idx}.xml" '
            'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
        )
        wb_sheets.append(f'<sheet name="{safe_name}" sheetId="{idx}" r:id="rId{idx}"/>')
        wb_rels.append(
            f'<Relationship Id="rId{idx}" '
            'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" '
            f'Target="worksheets/sheet{idx}.xml"/>'
        )

    content_types.append("</Types>")
    wb_rels.append("</Relationships>")

    root_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>'
        "</Relationships>"
    )
    workbook_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
        f'<sheets>{"".join(wb_sheets)}</sheets></workbook>'
    )
    styles_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        '<fonts count="2">'
        '<font><sz val="11"/><name val="Calibri"/></font>'
        '<font><b/><sz val="11"/><color rgb="FFFFFFFF"/><name val="Calibri"/></font>'
        "</fonts>"
        '<fills count="3">'
        '<fill><patternFill patternType="none"/></fill>'
        '<fill><patternFill patternType="gray125"/></fill>'
        '<fill><patternFill patternType="solid"><fgColor rgb="FF172531"/></patternFill></fill>'
        "</fills>"
        '<borders count="1"><border><left/><right/><top/><bottom/><diagonal/></border></borders>'
        '<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>'
        '<cellXfs count="2">'
        '<xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/>'
        '<xf numFmtId="0" fontId="1" fillId="2" borderId="0" xfId="0" applyFont="1" applyFill="1"/>'
        "</cellXfs>"
        "</styleSheet>"
    )

    with zipfile.ZipFile(out_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", "".join(content_types))
        zf.writestr("_rels/.rels", root_rels)
        zf.writestr("xl/workbook.xml", workbook_xml)
        zf.writestr("xl/_rels/workbook.xml.rels", "".join(wb_rels))
        zf.writestr("xl/styles.xml", styles_xml)
        for idx, (_, rows, widths) in enumerate(sheets, 1):
            zf.writestr(f"xl/worksheets/sheet{idx}.xml", _sheet_xml(rows, widths))

    return out_path.stat().st_size


def export_workbook(out_path: Path = DEFAULT_OUT, copy_dir: Path = COPY_DIR) -> dict[str, Any]:
    bank_raw = (copy_dir / "ste300_bank.json").read_bytes()
    bank = json.loads(bank_raw.decode("utf-8"))
    additions = json.loads((copy_dir / "ste300_living_sol_additions.json").read_text(encoding="utf-8"))
    story = json.loads((copy_dir / "ste300_story_proposals.json").read_text(encoding="utf-8"))
    exceptions = json.loads((copy_dir / "ste300_exceptions.json").read_text(encoding="utf-8"))
    migrations = json.loads((copy_dir / "ste300_migration_map.json").read_text(encoding="utf-8"))

    # Sheet 1: Summary
    cat_counts: dict[str, int] = {}
    deprecated_rows: list[list[Any]] = [
        ["Deprecated_Term", "Approved_Replacement", "Term_ID", "Category", "Source_Bank", "Example"]
    ]
    for src_name, pack in (("STE-300 v1.0.0", bank), ("Living Sol Extension", additions)):
        for r in pack["terms"]:
            if src_name == "STE-300 v1.0.0":
                cat_counts[r["category"]] = cat_counts.get(r["category"], 0) + 1
            for dep in r.get("deprecated", []):
                deprecated_rows.append([dep, r["term"], r["id"], r["category"], src_name, r["example"]])

    summary_rows: list[list[Any]] = [
        ["Metric", "Value", "Notes"],
        ["STE-300 Bank Version", bank["version"], f"SHA-256: {hashlib.sha256(bank_raw).hexdigest()}"],
        ["Approved STE-300 Terms", len(bank["terms"]), "Normative operational English bank"],
        ["Living Sol A10.1 Additions", len(additions["terms"]), "Domain terms for A6-A9 mechanics & original lore"],
        ["Deprecated Mappings", len(deprecated_rows) - 1, "24 STE-300 + Living Sol franchise display replacements"],
        ["Excluded Story Proposals", len(story["terms"]), "proposal-only; review in Story_Proposals_12 tab for A10.5"],
        ["Ceres Pilot Migrations", len(migrations["ceres_pilot_migrations"]), "1:1 control copy + consequence contracts"],
        ["Franchise Display Migrations", len(migrations["franchise_display_migrations"]), "Display-only; wire/save IDs stay immutable"],
        ["Dated Exceptions", len(exceptions["exceptions"]), "Advanced view frames, SI/chemical units, immutable IDs"],
        ["", "", ""],
        ["STE-300 Category", "Count", ""],
    ]
    for cat, cnt in sorted(cat_counts.items()):
        summary_rows.append([cat, cnt, ""])

    # Sheet 2: Approved_1680
    approved_rows: list[list[Any]] = [
        ["ID", "Term", "Category", "POS", "Meaning", "Forms", "Aliases", "Deprecated", "Scope", "Example", "Source"]
    ]
    for r in bank["terms"]:
        approved_rows.append([
            r["id"], r["term"], r["category"], r["pos"], r["meaning"],
            ", ".join(r["forms"]), ", ".join(r["aliases"]), ", ".join(r["deprecated"]),
            r["scope"], r["example"], r["source"],
        ])

    # Sheet 3: LivingSol_Additions
    add_rows: list[list[Any]] = [
        ["ID", "Term", "Category", "POS", "Meaning", "Forms", "Deprecated", "Scope", "Example", "Review_Status"]
    ]
    for r in additions["terms"]:
        add_rows.append([
            r["id"], r["term"], r["category"], r["pos"], r["meaning"],
            ", ".join(r["forms"]), ", ".join(r["deprecated"]), r["scope"], r["example"], "Approved (A10.1)",
        ])

    # Sheet 4: Story_Proposals_12
    story_rows: list[list[Any]] = [
        ["ID", "Proposed_Name", "Meaning", "Example", "Current_Status", "Flax_A10_5_Decision"]
    ]
    for r in story["terms"]:
        decision = "Approved for Tycho display (Wick Yard)" if r["id"] == "S3-FICTION-009" else "Pending Flax review"
        story_rows.append([r["id"], r["term"], r["meaning"], r["example"], "proposal-only (excluded from operational)", decision])

    # Sheet 5: Migration_and_Exceptions
    mig_rows: list[list[Any]] = [
        ["Kind", "Key_or_ID", "Legacy_or_Token", "Approved_Display_or_Rationale", "Term_IDs_or_Surfaces", "Immutable_IDs_or_Notes"]
    ]
    for row in migrations["ceres_pilot_migrations"]:
        mig_rows.append([
            "Ceres Pilot", row["key"], row["old_display"], row["approved_display"],
            ", ".join(row["term_ids"]), row["notes"],
        ])
    for row in migrations["franchise_display_migrations"]:
        mig_rows.append([
            "Franchise Display", row["status"], row["legacy_display"], row["approved_display"],
            ", ".join(row["term_ids"]), "Immutable IDs: " + (", ".join(row["immutable_wire_ids"]) or "none"),
        ])
    for exc in exceptions["exceptions"]:
        mig_rows.append([
            "Exception", exc["id"], exc["token"], exc["rationale"],
            ", ".join(exc["surfaces"]), f"Owner: {exc['owner']} · Review: {exc['review_date']}",
        ])

    sheets = [
        ("Summary", summary_rows, [30, 18, 60]),
        ("Approved_1680", approved_rows, [18, 22, 14, 14, 48, 26, 20, 22, 26, 44, 8]),
        ("LivingSol_Additions", add_rows, [20, 22, 14, 14, 52, 26, 22, 28, 44, 18]),
        ("Deprecated_24", deprecated_rows, [24, 24, 20, 14, 20, 44]),
        ("Story_Proposals_12", story_rows, [18, 20, 48, 36, 36, 34]),
        ("Migration_and_Exceptions", mig_rows, [18, 24, 34, 44, 32, 52]),
    ]
    size = _write_xlsx(out_path, sheets)
    return {"path": str(out_path), "bytes": size, "sheets": [s[0] for s in sheets]}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Export ShipOS STE-300 Excel review workbook (stdlib-only)")
    parser.add_argument("--out", default=str(DEFAULT_OUT), help="Output .xlsx path")
    args = parser.parse_args(argv)
    res = export_workbook(Path(args.out))
    print(f"Exported {res['path']} ({res['bytes']} B, {len(res['sheets'])} sheets: {', '.join(res['sheets'])})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
