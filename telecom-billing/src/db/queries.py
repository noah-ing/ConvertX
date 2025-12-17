"""
Analytical queries for telecom billing.

These queries replicate the pivot table calculations from the Excel spreadsheet,
but run in milliseconds instead of minutes.
"""

import duckdb
from dataclasses import dataclass
from decimal import Decimal
from typing import Optional


@dataclass
class BillingSummary:
    """Summary of billing for a client/period."""

    client_id: str
    billing_period: str

    # Call counts
    total_calls: int
    interstate_calls: int
    intrastate_calls: int
    international_calls: int
    toll_free_calls: int

    # Minutes
    total_minutes: Decimal
    interstate_minutes: Decimal
    intrastate_minutes: Decimal
    international_minutes: Decimal
    toll_free_minutes: Decimal

    # THE KEY RATIO - this is what drives billing
    interstate_ratio: Decimal
    intrastate_ratio: Decimal

    # Charges
    interstate_charges: Decimal
    intrastate_charges: Decimal
    international_charges: Decimal
    toll_free_charges: Decimal
    total_charges: Decimal


class CDRQueries:
    """
    Analytical queries that replace Excel pivot tables.

    Each method corresponds to a calculation your client currently
    does manually in their 32-tab spreadsheet.
    """

    def __init__(self, conn: duckdb.DuckDBPyConnection):
        self.conn = conn

    def get_billing_summary(
        self, client_id: str, billing_period: str
    ) -> Optional[BillingSummary]:
        """
        Get complete billing summary for a client/period.

        This single query replaces multiple Excel pivot tables:
        - Total minutes by jurisdiction
        - Call counts by type
        - Interstate/Intrastate ratio calculation
        """
        result = self.conn.execute(
            """
            SELECT
                client_id,
                billing_period,

                -- Call counts
                COUNT(*) as total_calls,
                COUNT(*) FILTER (WHERE jurisdiction = 'interstate') as interstate_calls,
                COUNT(*) FILTER (WHERE jurisdiction = 'intrastate') as intrastate_calls,
                COUNT(*) FILTER (WHERE jurisdiction = 'international') as international_calls,
                COUNT(*) FILTER (WHERE jurisdiction = 'toll_free') as toll_free_calls,

                -- Minutes (billable_seconds / 60)
                ROUND(SUM(billable_seconds) / 60.0, 2) as total_minutes,
                ROUND(SUM(billable_seconds) FILTER (WHERE jurisdiction = 'interstate') / 60.0, 2) as interstate_minutes,
                ROUND(SUM(billable_seconds) FILTER (WHERE jurisdiction = 'intrastate') / 60.0, 2) as intrastate_minutes,
                ROUND(SUM(billable_seconds) FILTER (WHERE jurisdiction = 'international') / 60.0, 2) as international_minutes,
                ROUND(SUM(billable_seconds) FILTER (WHERE jurisdiction = 'toll_free') / 60.0, 2) as toll_free_minutes

            FROM cdr_records
            WHERE client_id = ?
              AND billing_period = ?
              AND disposition = 'ANSWERED'
            GROUP BY client_id, billing_period
            """,
            [client_id, billing_period],
        ).fetchone()

        if not result:
            return None

        # Calculate ratios
        total_jurisdictional = (result[7] or 0) + (result[8] or 0)  # interstate + intrastate
        if total_jurisdictional > 0:
            interstate_ratio = Decimal(str(result[7] or 0)) / Decimal(str(total_jurisdictional))
            intrastate_ratio = Decimal(str(result[8] or 0)) / Decimal(str(total_jurisdictional))
        else:
            interstate_ratio = Decimal("0")
            intrastate_ratio = Decimal("0")

        return BillingSummary(
            client_id=result[0],
            billing_period=result[1],
            total_calls=result[2],
            interstate_calls=result[3] or 0,
            intrastate_calls=result[4] or 0,
            international_calls=result[5] or 0,
            toll_free_calls=result[6] or 0,
            total_minutes=Decimal(str(result[7] or 0)),
            interstate_minutes=Decimal(str(result[8] or 0)),
            intrastate_minutes=Decimal(str(result[9] or 0)),
            international_minutes=Decimal(str(result[10] or 0)),
            toll_free_minutes=Decimal(str(result[11] or 0)),
            interstate_ratio=interstate_ratio,
            intrastate_ratio=intrastate_ratio,
            # Charges will be calculated by rating engine
            interstate_charges=Decimal("0"),
            intrastate_charges=Decimal("0"),
            international_charges=Decimal("0"),
            toll_free_charges=Decimal("0"),
            total_charges=Decimal("0"),
        )

    def get_daily_breakdown(self, client_id: str, billing_period: str) -> list[dict]:
        """
        Daily call volume breakdown - useful for spotting anomalies.
        """
        results = self.conn.execute(
            """
            SELECT
                DATE_TRUNC('day', call_datetime) as call_date,
                COUNT(*) as total_calls,
                ROUND(SUM(billable_seconds) / 60.0, 2) as total_minutes,
                COUNT(*) FILTER (WHERE jurisdiction = 'interstate') as interstate_calls,
                COUNT(*) FILTER (WHERE jurisdiction = 'intrastate') as intrastate_calls,
                ROUND(SUM(billable_seconds) FILTER (WHERE jurisdiction = 'interstate') / 60.0, 2) as interstate_min,
                ROUND(SUM(billable_seconds) FILTER (WHERE jurisdiction = 'intrastate') / 60.0, 2) as intrastate_min
            FROM cdr_records
            WHERE client_id = ?
              AND billing_period = ?
              AND disposition = 'ANSWERED'
            GROUP BY DATE_TRUNC('day', call_datetime)
            ORDER BY call_date
            """,
            [client_id, billing_period],
        ).fetchall()

        return [
            {
                "date": row[0],
                "total_calls": row[1],
                "total_minutes": row[2],
                "interstate_calls": row[3],
                "intrastate_calls": row[4],
                "interstate_minutes": row[5],
                "intrastate_minutes": row[6],
            }
            for row in results
        ]

    def get_top_destinations(
        self, client_id: str, billing_period: str, limit: int = 20
    ) -> list[dict]:
        """
        Top called numbers/destinations - helps identify high-usage patterns.
        """
        results = self.conn.execute(
            """
            SELECT
                destination_number,
                destination_state,
                jurisdiction,
                COUNT(*) as call_count,
                ROUND(SUM(billable_seconds) / 60.0, 2) as total_minutes
            FROM cdr_records
            WHERE client_id = ?
              AND billing_period = ?
              AND disposition = 'ANSWERED'
            GROUP BY destination_number, destination_state, jurisdiction
            ORDER BY total_minutes DESC
            LIMIT ?
            """,
            [client_id, billing_period, limit],
        ).fetchall()

        return [
            {
                "destination": row[0],
                "state": row[1],
                "jurisdiction": row[2],
                "calls": row[3],
                "minutes": row[4],
            }
            for row in results
        ]

    def get_jurisdiction_detail(
        self, client_id: str, billing_period: str, jurisdiction: str
    ) -> list[dict]:
        """
        Detailed CDR list for a specific jurisdiction.
        Replaces the "Interstate Detail" / "Intrastate Detail" tabs.
        """
        results = self.conn.execute(
            """
            SELECT
                call_datetime,
                source_number,
                destination_number,
                source_state,
                destination_state,
                duration_seconds,
                billable_seconds,
                ROUND(billable_seconds / 60.0, 4) as billable_minutes,
                call_type,
                call_id
            FROM cdr_records
            WHERE client_id = ?
              AND billing_period = ?
              AND jurisdiction = ?
              AND disposition = 'ANSWERED'
            ORDER BY call_datetime
            """,
            [client_id, billing_period, jurisdiction],
        ).fetchall()

        return [
            {
                "datetime": row[0],
                "source": row[1],
                "destination": row[2],
                "source_state": row[3],
                "dest_state": row[4],
                "duration_sec": row[5],
                "billable_sec": row[6],
                "billable_min": row[7],
                "call_type": row[8],
                "call_id": row[9],
            }
            for row in results
        ]

    def get_ratio_trend(self, client_id: str, months: int = 12) -> list[dict]:
        """
        Historical ratio trend - useful for identifying shifts in traffic patterns.
        """
        results = self.conn.execute(
            """
            WITH monthly AS (
                SELECT
                    billing_period,
                    ROUND(SUM(billable_seconds) FILTER (WHERE jurisdiction = 'interstate') / 60.0, 2) as interstate_min,
                    ROUND(SUM(billable_seconds) FILTER (WHERE jurisdiction = 'intrastate') / 60.0, 2) as intrastate_min
                FROM cdr_records
                WHERE client_id = ?
                  AND disposition = 'ANSWERED'
                GROUP BY billing_period
                ORDER BY billing_period DESC
                LIMIT ?
            )
            SELECT
                billing_period,
                interstate_min,
                intrastate_min,
                ROUND(interstate_min / NULLIF(interstate_min + intrastate_min, 0) * 100, 2) as interstate_pct,
                ROUND(intrastate_min / NULLIF(interstate_min + intrastate_min, 0) * 100, 2) as intrastate_pct
            FROM monthly
            ORDER BY billing_period
            """,
            [client_id, months],
        ).fetchall()

        return [
            {
                "period": row[0],
                "interstate_minutes": row[1],
                "intrastate_minutes": row[2],
                "interstate_percent": row[3],
                "intrastate_percent": row[4],
            }
            for row in results
        ]

    def get_all_clients_summary(self, billing_period: str) -> list[dict]:
        """
        Summary across all clients for a billing period.
        Replaces the "Client Breakdown" tab.
        """
        results = self.conn.execute(
            """
            SELECT
                client_id,
                COUNT(*) as total_calls,
                ROUND(SUM(billable_seconds) / 60.0, 2) as total_minutes,
                ROUND(SUM(billable_seconds) FILTER (WHERE jurisdiction = 'interstate') / 60.0, 2) as interstate_min,
                ROUND(SUM(billable_seconds) FILTER (WHERE jurisdiction = 'intrastate') / 60.0, 2) as intrastate_min,
                ROUND(SUM(billable_seconds) FILTER (WHERE jurisdiction = 'interstate') /
                      NULLIF(SUM(billable_seconds) FILTER (WHERE jurisdiction IN ('interstate', 'intrastate')), 0) * 100, 2) as interstate_pct
            FROM cdr_records
            WHERE billing_period = ?
              AND disposition = 'ANSWERED'
            GROUP BY client_id
            ORDER BY total_minutes DESC
            """,
            [billing_period],
        ).fetchall()

        return [
            {
                "client_id": row[0],
                "total_calls": row[1],
                "total_minutes": row[2],
                "interstate_minutes": row[3],
                "intrastate_minutes": row[4],
                "interstate_percent": row[5],
            }
            for row in results
        ]
