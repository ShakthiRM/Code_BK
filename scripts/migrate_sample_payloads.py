import argparse
import json
import os
from pathlib import Path
import sys
from typing import Iterable, List, Tuple
import xml.etree.ElementTree as ET
import zipfile

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from utils.utils_connections import get_sql_connection


WORKBOOK_HEADERS = ("TileName", "Task", "Sample Form Values")
XML_NS = {
    "main": "http://schemas.openxmlformats.org/spreadsheetml/2006/main",
    "pkgrel": "http://schemas.openxmlformats.org/package/2006/relationships",
}


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Migrate sample payloads from the workbook into a SQL table keyed by TileName and Task."
    )
    parser.add_argument(
        "--workbook",
        default="Sample Form Values - Task Input.xlsx",
        help="Path to the source XLSX workbook.",
    )
    parser.add_argument(
        "--table",
        default=os.getenv("PromptTable", "PromptTable_Staging"),
        help="Target SQL table name.",
    )
    parser.add_argument(
        "--schema",
        default="dbo",
        help="Target SQL schema name.",
    )
    parser.add_argument(
        "--column",
        default="sample_payload",
        help="Target column name for the sample payload JSON.",
    )
    parser.add_argument(
        "--load-local-settings",
        action="store_true",
        help="Load environment values from local.settings.json before connecting to SQL.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Validate and report updates without altering the database.",
    )
    return parser.parse_args()


def load_local_settings() -> None:
    settings_path = Path("local.settings.json")
    if not settings_path.exists():
        return

    settings = json.loads(settings_path.read_text())["Values"]
    for key, value in settings.items():
        if isinstance(value, str) and not value.startswith("@Microsoft.KeyVault("):
            os.environ.setdefault(key, value)


def _cell_value(cell: ET.Element, shared_strings: List[str]) -> str | None:
    cell_type = cell.attrib.get("t")
    value_elem = cell.find("main:v", XML_NS)
    if value_elem is None:
        inline_string = cell.find("main:is", XML_NS)
        if inline_string is None:
            return None
        return "".join(text.text or "" for text in inline_string.findall(".//main:t", XML_NS))

    raw_value = value_elem.text
    if cell_type == "s" and raw_value is not None:
        return shared_strings[int(raw_value)]
    return raw_value


def read_sparse_payload_rows(workbook_path: Path) -> List[Tuple[str, str, str]]:
    with zipfile.ZipFile(workbook_path) as workbook_zip:
        shared_strings: List[str] = []
        if "xl/sharedStrings.xml" in workbook_zip.namelist():
            root = ET.fromstring(workbook_zip.read("xl/sharedStrings.xml"))
            for string_item in root.findall("main:si", XML_NS):
                shared_strings.append(
                    "".join(text.text or "" for text in string_item.findall(".//main:t", XML_NS))
                )

        workbook_root = ET.fromstring(workbook_zip.read("xl/workbook.xml"))
        workbook_rels = ET.fromstring(workbook_zip.read("xl/_rels/workbook.xml.rels"))
        rel_map = {
            rel.attrib["Id"]: rel.attrib["Target"]
            for rel in workbook_rels.findall("pkgrel:Relationship", XML_NS)
        }

        first_sheet = workbook_root.find("main:sheets", XML_NS)[0]
        relationship_id = first_sheet.attrib[
            "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"
        ]
        worksheet_path = "xl/" + rel_map[relationship_id]
        worksheet_root = ET.fromstring(workbook_zip.read(worksheet_path))
        rows = worksheet_root.find("main:sheetData", XML_NS).findall("main:row", XML_NS)

    parsed_rows: List[List[str | None]] = []
    for row in rows:
        parsed_rows.append([_cell_value(cell, shared_strings) for cell in row.findall("main:c", XML_NS)])

    header = tuple(parsed_rows[0][:3]) if parsed_rows else ()
    if header != WORKBOOK_HEADERS:
        raise ValueError(f"Unexpected workbook headers: {header!r}")

    payload_rows: List[Tuple[str, str, str]] = []
    for row in parsed_rows[1:]:
        if len(row) < 3:
            continue
        tile_name = (row[0] or "").strip()
        task_name = (row[1] or "").strip()
        sample_payload = (row[2] or "").strip()
        if not tile_name or not task_name or not sample_payload:
            continue

        normalized_payload = json.dumps(json.loads(sample_payload), ensure_ascii=False)
        payload_rows.append((tile_name, task_name, normalized_payload))

    return payload_rows


def ensure_required_columns(cursor, schema_name: str, table_name: str, payload_column: str, dry_run: bool) -> None:
    cursor.execute(
        """
        SELECT COLUMN_NAME
        FROM INFORMATION_SCHEMA.COLUMNS
        WHERE TABLE_SCHEMA = ? AND TABLE_NAME = ?
        ORDER BY ORDINAL_POSITION
        """,
        schema_name,
        table_name,
    )
    columns = [row[0] for row in cursor.fetchall()]
    if not columns:
        raise ValueError(f"Table [{schema_name}].[{table_name}] was not found.")

    required_columns = {"TileName", "Task"}
    if not required_columns.issubset(columns):
        raise ValueError(
            f"Table [{schema_name}].[{table_name}] does not contain the required keys {sorted(required_columns)}. "
            f"Available columns: {columns}"
        )

    if payload_column in columns:
        return

    if dry_run:
        print(f"DRY RUN: would add column [{payload_column}] NVARCHAR(MAX) to [{schema_name}].[{table_name}]")
        return

    cursor.execute(f"ALTER TABLE [{schema_name}].[{table_name}] ADD [{payload_column}] NVARCHAR(MAX) NULL")
    print(f"Added column [{payload_column}] to [{schema_name}].[{table_name}]")


def update_payloads(cursor, schema_name: str, table_name: str, payload_column: str, rows: Iterable[Tuple[str, str, str]], dry_run: bool) -> Tuple[int, List[Tuple[str, str]]]:
    updated_rows = 0
    missing_matches: List[Tuple[str, str]] = []

    for tile_name, task_name, payload in rows:
        cursor.execute(
            f"SELECT COUNT(*) FROM [{schema_name}].[{table_name}] WHERE TileName = ? AND Task = ?",
            tile_name,
            task_name,
        )
        match_count = cursor.fetchone()[0]

        if match_count == 0:
            missing_matches.append((tile_name, task_name))
            continue

        if dry_run:
            print(f"DRY RUN: would update {match_count} row(s) for TileName={tile_name!r}, Task={task_name!r}")
            updated_rows += match_count
            continue

        cursor.execute(
            f"UPDATE [{schema_name}].[{table_name}] SET [{payload_column}] = ? WHERE TileName = ? AND Task = ?",
            payload,
            tile_name,
            task_name,
        )
        updated_rows += cursor.rowcount

    return updated_rows, missing_matches


def main() -> int:
    args = parse_args()
    if args.load_local_settings:
        load_local_settings()

    workbook_path = Path(args.workbook)
    if not workbook_path.exists():
        raise FileNotFoundError(f"Workbook not found: {workbook_path}")

    payload_rows = read_sparse_payload_rows(workbook_path)
    print(f"Loaded {len(payload_rows)} payload row(s) from workbook")

    connection = get_sql_connection()
    cursor = connection.cursor()
    try:
        ensure_required_columns(cursor, args.schema, args.table, args.column, args.dry_run)
        updated_rows, missing_matches = update_payloads(
            cursor,
            args.schema,
            args.table,
            args.column,
            payload_rows,
            args.dry_run,
        )
        if args.dry_run:
            connection.rollback()
        else:
            connection.commit()

        print(f"Updated {updated_rows} row(s) in [{args.schema}].[{args.table}]")
        if missing_matches:
            print("Missing matches:")
            for tile_name, task_name in missing_matches:
                print(f"- TileName={tile_name!r}, Task={task_name!r}")
        return 0
    finally:
        cursor.close()
        connection.close()


if __name__ == "__main__":
    raise SystemExit(main())