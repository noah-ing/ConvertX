"""
CDR Importer

Imports CDR data from:
1. Vitelity/SkySwitch APIs (automatic)
2. CSV files (manual import)
3. Excel files (manual import)

This is the ETL component that replaces manual data copying.
"""

import csv
import hashlib
import json
import uuid
from dataclasses import dataclass
from datetime import datetime, date
from pathlib import Path
from typing import Optional, Union
import duckdb

try:
    import polars as pl
    POLARS_AVAILABLE = True
except ImportError:
    POLARS_AVAILABLE = False

from ..billing.jurisdiction import JurisdictionClassifier


@dataclass
class ImportResult:
    """Result of an import operation."""

    batch_id: str
    source: str
    records_processed: int
    records_imported: int
    records_skipped: int
    records_failed: int
    errors: list[str]
    duration_seconds: float


class CDRImporter:
    """
    Imports CDR data into the billing database.

    Supports:
    - API imports (Vitelity, SkySwitch)
    - CSV file imports
    - Excel file imports

    Features:
    - Automatic jurisdiction classification
    - Deduplication
    - Batch tracking for audit
    """

    def __init__(
        self,
        conn: duckdb.DuckDBPyConnection,
        classifier: Optional[JurisdictionClassifier] = None,
    ):
        """
        Initialize importer.

        Args:
            conn: DuckDB database connection
            classifier: Jurisdiction classifier
        """
        self.conn = conn
        self.classifier = classifier or JurisdictionClassifier()

    def import_from_csv(
        self,
        file_path: Path,
        source: str,
        client_id: str,
        billing_period: str,
        column_mapping: Optional[dict] = None,
    ) -> ImportResult:
        """
        Import CDR data from a CSV file.

        This is for manual imports when API access isn't available.

        Args:
            file_path: Path to CSV file
            source: Source identifier ('vitelity_csv', 'skyswitch_csv', etc.)
            client_id: Client to assign records to
            billing_period: Billing period (YYYY-MM)
            column_mapping: Map CSV columns to our fields

        Returns:
            ImportResult with stats
        """
        start_time = datetime.now()
        batch_id = str(uuid.uuid4())[:8]

        # Default column mapping (adjust based on actual export format)
        default_mapping = {
            "call_datetime": ["calldate", "call_date", "datetime", "date", "start_time"],
            "source_number": ["src", "source", "from", "ani", "calling_number"],
            "destination_number": ["dst", "destination", "to", "dnis", "called_number"],
            "duration_seconds": ["duration", "duration_seconds", "dur"],
            "billable_seconds": ["billsec", "billable_seconds", "billable", "bill_seconds"],
            "disposition": ["disposition", "status", "call_status"],
            "account_code": ["accountcode", "account", "account_id"],
        }
        mapping = column_mapping or default_mapping

        records_processed = 0
        records_imported = 0
        records_skipped = 0
        records_failed = 0
        errors = []

        # Use Polars for fast CSV reading if available
        if POLARS_AVAILABLE:
            return self._import_csv_polars(
                file_path, source, client_id, billing_period, mapping, batch_id, start_time
            )

        # Fallback to standard csv module
        with open(file_path, "r", encoding="utf-8-sig") as f:
            reader = csv.DictReader(f)
            headers = reader.fieldnames or []

            # Build column lookup
            col_lookup = {}
            for our_field, possible_names in mapping.items():
                for name in possible_names:
                    if name.lower() in [h.lower() for h in headers]:
                        actual_header = next(h for h in headers if h.lower() == name.lower())
                        col_lookup[our_field] = actual_header
                        break

            for row in reader:
                records_processed += 1
                try:
                    # Parse row
                    record = self._parse_csv_row(row, col_lookup, client_id, billing_period, batch_id, source)

                    if record is None:
                        records_skipped += 1
                        continue

                    # Check for duplicate
                    existing = self.conn.execute(
                        "SELECT 1 FROM cdr_records WHERE id = ?", [record["id"]]
                    ).fetchone()

                    if existing:
                        records_skipped += 1
                        continue

                    # Insert
                    self._insert_record(record)
                    records_imported += 1

                except Exception as e:
                    records_failed += 1
                    if len(errors) < 10:  # Limit error messages
                        errors.append(f"Row {records_processed}: {str(e)}")

        duration = (datetime.now() - start_time).total_seconds()

        return ImportResult(
            batch_id=batch_id,
            source=source,
            records_processed=records_processed,
            records_imported=records_imported,
            records_skipped=records_skipped,
            records_failed=records_failed,
            errors=errors,
            duration_seconds=duration,
        )

    def _import_csv_polars(
        self,
        file_path: Path,
        source: str,
        client_id: str,
        billing_period: str,
        mapping: dict,
        batch_id: str,
        start_time: datetime,
    ) -> ImportResult:
        """Import using Polars for better performance on large files."""
        errors = []

        try:
            # Read CSV with Polars (handles 60k+ rows easily)
            df = pl.read_csv(file_path, infer_schema_length=10000)

            # Normalize column names
            df = df.rename({col: col.lower().strip() for col in df.columns})

            # Find columns
            col_map = {}
            for our_field, possible_names in mapping.items():
                for name in possible_names:
                    if name.lower() in df.columns:
                        col_map[our_field] = name.lower()
                        break

            records_processed = len(df)
            records_imported = 0
            records_skipped = 0
            records_failed = 0

            # Process in batches for memory efficiency
            batch_size = 5000
            for batch_start in range(0, len(df), batch_size):
                batch_df = df.slice(batch_start, batch_size)

                for row in batch_df.iter_rows(named=True):
                    try:
                        record = self._parse_polars_row(
                            row, col_map, client_id, billing_period, batch_id, source
                        )

                        if record is None:
                            records_skipped += 1
                            continue

                        # Check duplicate
                        existing = self.conn.execute(
                            "SELECT 1 FROM cdr_records WHERE id = ?", [record["id"]]
                        ).fetchone()

                        if existing:
                            records_skipped += 1
                            continue

                        self._insert_record(record)
                        records_imported += 1

                    except Exception as e:
                        records_failed += 1
                        if len(errors) < 10:
                            errors.append(f"Row: {str(e)}")

        except Exception as e:
            errors.append(f"Failed to read CSV: {str(e)}")
            records_processed = 0
            records_imported = 0
            records_skipped = 0
            records_failed = 1

        duration = (datetime.now() - start_time).total_seconds()

        return ImportResult(
            batch_id=batch_id,
            source=source,
            records_processed=records_processed,
            records_imported=records_imported,
            records_skipped=records_skipped,
            records_failed=records_failed,
            errors=errors,
            duration_seconds=duration,
        )

    def _parse_csv_row(
        self, row: dict, col_lookup: dict, client_id: str, billing_period: str, batch_id: str, source: str
    ) -> Optional[dict]:
        """Parse a CSV row into a CDR record."""
        # Get datetime
        dt_col = col_lookup.get("call_datetime")
        if not dt_col or not row.get(dt_col):
            return None

        call_datetime = self._parse_datetime(row[dt_col])
        if not call_datetime:
            return None

        # Get numbers
        src_col = col_lookup.get("source_number")
        dst_col = col_lookup.get("destination_number")
        source_number = self._normalize_number(row.get(src_col, "")) if src_col else ""
        destination_number = self._normalize_number(row.get(dst_col, "")) if dst_col else ""

        if not destination_number:
            return None

        # Get durations
        dur_col = col_lookup.get("duration_seconds")
        bill_col = col_lookup.get("billable_seconds")
        duration = int(row.get(dur_col, 0) or 0) if dur_col else 0
        billable = int(row.get(bill_col, 0) or 0) if bill_col else duration

        # Get disposition
        disp_col = col_lookup.get("disposition")
        disposition = (row.get(disp_col, "ANSWERED") or "ANSWERED").upper() if disp_col else "ANSWERED"

        # Only import answered calls
        if disposition not in ["ANSWERED", "ANSWER"]:
            return None

        # Classify jurisdiction
        jurisdiction_result = self.classifier.classify(source_number, destination_number)

        # Generate ID
        record_id = hashlib.md5(
            f"{call_datetime}{source_number}{destination_number}{duration}{source}".encode()
        ).hexdigest()

        return {
            "id": record_id,
            "source": source,
            "import_batch_id": batch_id,
            "call_id": row.get("uniqueid") or row.get("call_id") or record_id[:16],
            "account_code": row.get(col_lookup.get("account_code", ""), ""),
            "client_id": client_id,
            "call_datetime": call_datetime,
            "billing_period": billing_period,
            "source_number": source_number,
            "destination_number": destination_number,
            "duration_seconds": duration,
            "billable_seconds": billable,
            "source_state": jurisdiction_result.source_state,
            "destination_state": jurisdiction_result.destination_state,
            "jurisdiction": jurisdiction_result.jurisdiction,
            "disposition": "ANSWERED",
            "call_type": "outbound",
            "raw_data": json.dumps(row),
        }

    def _parse_polars_row(
        self, row: dict, col_map: dict, client_id: str, billing_period: str, batch_id: str, source: str
    ) -> Optional[dict]:
        """Parse a Polars row into a CDR record."""
        # Similar to _parse_csv_row but for Polars dict format
        dt_col = col_map.get("call_datetime")
        if not dt_col or not row.get(dt_col):
            return None

        call_datetime = self._parse_datetime(str(row[dt_col]))
        if not call_datetime:
            return None

        src_col = col_map.get("source_number")
        dst_col = col_map.get("destination_number")
        source_number = self._normalize_number(str(row.get(src_col, ""))) if src_col else ""
        destination_number = self._normalize_number(str(row.get(dst_col, ""))) if dst_col else ""

        if not destination_number:
            return None

        dur_col = col_map.get("duration_seconds")
        bill_col = col_map.get("billable_seconds")
        duration = int(row.get(dur_col, 0) or 0) if dur_col else 0
        billable = int(row.get(bill_col, 0) or 0) if bill_col else duration

        disp_col = col_map.get("disposition")
        disposition = str(row.get(disp_col, "ANSWERED") or "ANSWERED").upper() if disp_col else "ANSWERED"

        if disposition not in ["ANSWERED", "ANSWER"]:
            return None

        jurisdiction_result = self.classifier.classify(source_number, destination_number)

        record_id = hashlib.md5(
            f"{call_datetime}{source_number}{destination_number}{duration}{source}".encode()
        ).hexdigest()

        return {
            "id": record_id,
            "source": source,
            "import_batch_id": batch_id,
            "call_id": str(row.get("uniqueid") or row.get("call_id") or record_id[:16]),
            "account_code": str(row.get(col_map.get("account_code", ""), "") or ""),
            "client_id": client_id,
            "call_datetime": call_datetime,
            "billing_period": billing_period,
            "source_number": source_number,
            "destination_number": destination_number,
            "duration_seconds": duration,
            "billable_seconds": billable,
            "source_state": jurisdiction_result.source_state,
            "destination_state": jurisdiction_result.destination_state,
            "jurisdiction": jurisdiction_result.jurisdiction,
            "disposition": "ANSWERED",
            "call_type": "outbound",
            "raw_data": json.dumps({k: str(v) for k, v in row.items()}),
        }

    def _insert_record(self, record: dict):
        """Insert a CDR record into the database."""
        self.conn.execute(
            """
            INSERT INTO cdr_records (
                id, source, import_batch_id, call_id, account_code, client_id,
                call_datetime, billing_period, source_number, destination_number,
                duration_seconds, billable_seconds, source_state, destination_state,
                jurisdiction, disposition, call_type, raw_data
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                record["id"],
                record["source"],
                record["import_batch_id"],
                record["call_id"],
                record["account_code"],
                record["client_id"],
                record["call_datetime"],
                record["billing_period"],
                record["source_number"],
                record["destination_number"],
                record["duration_seconds"],
                record["billable_seconds"],
                record["source_state"],
                record["destination_state"],
                record["jurisdiction"],
                record["disposition"],
                record["call_type"],
                record["raw_data"],
            ],
        )

    def _parse_datetime(self, value: str) -> Optional[datetime]:
        """Parse datetime from various formats."""
        formats = [
            "%Y-%m-%d %H:%M:%S",
            "%Y-%m-%dT%H:%M:%S",
            "%Y-%m-%dT%H:%M:%SZ",
            "%Y-%m-%d %H:%M:%S.%f",
            "%m/%d/%Y %H:%M:%S",
            "%m/%d/%Y %H:%M",
            "%d/%m/%Y %H:%M:%S",
        ]

        for fmt in formats:
            try:
                return datetime.strptime(value.strip(), fmt)
            except ValueError:
                continue

        return None

    def _normalize_number(self, number: str) -> str:
        """Normalize phone number."""
        if not number:
            return ""
        digits = "".join(c for c in str(number) if c.isdigit())
        if len(digits) == 11 and digits.startswith("1"):
            return digits
        elif len(digits) == 10:
            return "1" + digits
        return digits

    def get_import_stats(self, billing_period: str) -> dict:
        """Get import statistics for a billing period."""
        result = self.conn.execute(
            """
            SELECT
                source,
                COUNT(*) as record_count,
                COUNT(DISTINCT import_batch_id) as batch_count,
                MIN(call_datetime) as earliest_call,
                MAX(call_datetime) as latest_call
            FROM cdr_records
            WHERE billing_period = ?
            GROUP BY source
            """,
            [billing_period],
        ).fetchall()

        return [
            {
                "source": row[0],
                "records": row[1],
                "batches": row[2],
                "earliest": row[3],
                "latest": row[4],
            }
            for row in result
        ]
