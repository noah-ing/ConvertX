"""
Billing Calculator

This module orchestrates the entire billing process:
1. Fetch CDRs from database
2. Apply jurisdiction classification
3. Rate each call
4. Apply volume discounts
5. Apply ratio-based adjustments
6. Generate invoice

This is the "brain" that replaces 20 hours of manual Excel work.
"""

from dataclasses import dataclass, field
from decimal import Decimal, ROUND_HALF_UP
from datetime import date
from typing import Optional
import duckdb

from .jurisdiction import JurisdictionClassifier, JurisdictionResult
from .rating import RatingEngine, RatedCall, ClientRates


@dataclass
class LineItem:
    """Invoice line item."""

    description: str
    quantity: Decimal  # Minutes
    rate: Decimal
    amount: Decimal
    jurisdiction: Optional[str] = None


@dataclass
class Invoice:
    """Complete invoice for a client/period."""

    invoice_id: str
    invoice_number: str
    client_id: str
    client_name: str
    billing_period: str
    invoice_date: date

    # Summary counts
    total_calls: int
    answered_calls: int

    # Minutes by jurisdiction
    interstate_minutes: Decimal
    intrastate_minutes: Decimal
    international_minutes: Decimal
    toll_free_minutes: Decimal
    total_minutes: Decimal

    # THE KEY RATIOS
    interstate_ratio: Decimal
    intrastate_ratio: Decimal

    # Charges by jurisdiction
    interstate_charges: Decimal
    intrastate_charges: Decimal
    international_charges: Decimal
    toll_free_charges: Decimal

    # Line items (for detailed invoice)
    line_items: list[LineItem] = field(default_factory=list)

    # Totals
    subtotal: Decimal = Decimal("0")
    volume_discount: Decimal = Decimal("0")
    ratio_adjustment: Decimal = Decimal("0")
    other_adjustments: Decimal = Decimal("0")
    taxes: Decimal = Decimal("0")
    total: Decimal = Decimal("0")

    # Notes
    notes: list[str] = field(default_factory=list)


class BillingCalculator:
    """
    Orchestrates the complete billing process.

    This replaces the manual workflow of:
    1. Downloading reports from Vitelity/SkySwitch
    2. Copying data into Excel
    3. Running pivot tables
    4. Calculating ratios
    5. Applying rates
    6. Generating invoices

    Now it's: billing.calculate(client_id, period) -> Invoice
    """

    def __init__(
        self,
        conn: duckdb.DuckDBPyConnection,
        classifier: Optional[JurisdictionClassifier] = None,
        rating_engine: Optional[RatingEngine] = None,
    ):
        """
        Initialize billing calculator.

        Args:
            conn: DuckDB database connection
            classifier: Jurisdiction classifier (default: new instance)
            rating_engine: Rating engine (default: new instance)
        """
        self.conn = conn
        self.classifier = classifier or JurisdictionClassifier()
        self.rating_engine = rating_engine or RatingEngine()

    def calculate_invoice(
        self,
        client_id: str,
        billing_period: str,
        invoice_date: Optional[date] = None,
    ) -> Invoice:
        """
        Calculate complete invoice for a client/period.

        This is the main method - call this to generate an invoice.

        Args:
            client_id: Client identifier
            billing_period: Billing period (YYYY-MM format)
            invoice_date: Invoice date (default: today)

        Returns:
            Complete Invoice object
        """
        invoice_date = invoice_date or date.today()

        # Step 1: Get all CDRs for client/period
        cdrs = self._get_cdrs(client_id, billing_period)

        if not cdrs:
            return self._create_empty_invoice(client_id, billing_period, invoice_date)

        # Step 2: Rate each call
        rated_calls = []
        for cdr in cdrs:
            rated = self.rating_engine.rate_call(
                cdr_id=cdr["id"],
                client_id=client_id,
                billing_period=billing_period,
                duration_seconds=cdr["duration_seconds"],
                billable_seconds=cdr["billable_seconds"],
                jurisdiction=cdr["jurisdiction"],
            )
            rated_calls.append(rated)

        # Step 3: Aggregate by jurisdiction
        aggregates = self._aggregate_by_jurisdiction(rated_calls)

        # Step 4: Calculate ratios
        total_jurisdictional = (
            aggregates["interstate"]["minutes"] + aggregates["intrastate"]["minutes"]
        )
        if total_jurisdictional > 0:
            interstate_ratio = aggregates["interstate"]["minutes"] / total_jurisdictional
            intrastate_ratio = aggregates["intrastate"]["minutes"] / total_jurisdictional
        else:
            interstate_ratio = Decimal("0")
            intrastate_ratio = Decimal("0")

        # Step 5: Calculate subtotal
        subtotal = sum(agg["charges"] for agg in aggregates.values())

        # Step 6: Apply volume discount
        total_minutes = sum(agg["minutes"] for agg in aggregates.values())
        volume_discount, discount_note = self.rating_engine.apply_volume_discount(
            total_minutes, subtotal, client_id
        )

        # Step 7: Apply ratio rules
        ratio_adjustment, ratio_note = self.rating_engine.apply_ratio_rules(
            aggregates["interstate"]["minutes"],
            aggregates["intrastate"]["minutes"],
            subtotal,
            client_id,
        )

        # Step 8: Build line items
        line_items = self._build_line_items(aggregates)

        # Step 9: Calculate total
        total = subtotal - volume_discount + ratio_adjustment

        # Apply minimum monthly charge
        rates = self.rating_engine.get_rates_for_client(client_id)
        if total < rates.minimum_monthly_charge:
            minimum_adjustment = rates.minimum_monthly_charge - total
            total = rates.minimum_monthly_charge
        else:
            minimum_adjustment = Decimal("0")

        # Build notes
        notes = []
        if discount_note != "No volume discount":
            notes.append(discount_note)
        if ratio_note != "No ratio rules":
            notes.append(ratio_note)
        if minimum_adjustment > 0:
            notes.append(f"Minimum charge applied: ${minimum_adjustment:.2f}")

        # Get client name
        client_name = self._get_client_name(client_id)

        # Generate invoice number
        invoice_number = f"INV-{client_id}-{billing_period.replace('-', '')}"
        invoice_id = f"{client_id}-{billing_period}"

        return Invoice(
            invoice_id=invoice_id,
            invoice_number=invoice_number,
            client_id=client_id,
            client_name=client_name,
            billing_period=billing_period,
            invoice_date=invoice_date,
            total_calls=len(cdrs),
            answered_calls=len(rated_calls),
            interstate_minutes=aggregates["interstate"]["minutes"],
            intrastate_minutes=aggregates["intrastate"]["minutes"],
            international_minutes=aggregates["international"]["minutes"],
            toll_free_minutes=aggregates["toll_free"]["minutes"],
            total_minutes=total_minutes,
            interstate_ratio=interstate_ratio.quantize(
                Decimal("0.0001"), rounding=ROUND_HALF_UP
            ),
            intrastate_ratio=intrastate_ratio.quantize(
                Decimal("0.0001"), rounding=ROUND_HALF_UP
            ),
            interstate_charges=aggregates["interstate"]["charges"],
            intrastate_charges=aggregates["intrastate"]["charges"],
            international_charges=aggregates["international"]["charges"],
            toll_free_charges=aggregates["toll_free"]["charges"],
            line_items=line_items,
            subtotal=subtotal.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP),
            volume_discount=volume_discount.quantize(
                Decimal("0.01"), rounding=ROUND_HALF_UP
            ),
            ratio_adjustment=ratio_adjustment.quantize(
                Decimal("0.01"), rounding=ROUND_HALF_UP
            ),
            other_adjustments=minimum_adjustment.quantize(
                Decimal("0.01"), rounding=ROUND_HALF_UP
            ),
            taxes=Decimal("0"),  # Tax calculation would go here
            total=total.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP),
            notes=notes,
        )

    def _get_cdrs(self, client_id: str, billing_period: str) -> list[dict]:
        """Fetch CDRs from database."""
        results = self.conn.execute(
            """
            SELECT
                id,
                call_datetime,
                source_number,
                destination_number,
                duration_seconds,
                billable_seconds,
                jurisdiction,
                disposition
            FROM cdr_records
            WHERE client_id = ?
              AND billing_period = ?
              AND disposition = 'ANSWERED'
            ORDER BY call_datetime
            """,
            [client_id, billing_period],
        ).fetchall()

        return [
            {
                "id": row[0],
                "call_datetime": row[1],
                "source_number": row[2],
                "destination_number": row[3],
                "duration_seconds": row[4],
                "billable_seconds": row[5],
                "jurisdiction": row[6],
                "disposition": row[7],
            }
            for row in results
        ]

    def _aggregate_by_jurisdiction(
        self, rated_calls: list[RatedCall]
    ) -> dict[str, dict]:
        """Aggregate rated calls by jurisdiction."""
        aggregates = {
            "interstate": {"calls": 0, "minutes": Decimal("0"), "charges": Decimal("0")},
            "intrastate": {"calls": 0, "minutes": Decimal("0"), "charges": Decimal("0")},
            "international": {"calls": 0, "minutes": Decimal("0"), "charges": Decimal("0")},
            "toll_free": {"calls": 0, "minutes": Decimal("0"), "charges": Decimal("0")},
        }

        for call in rated_calls:
            jurisdiction = call.jurisdiction
            if jurisdiction not in aggregates:
                jurisdiction = "intrastate"  # Default

            aggregates[jurisdiction]["calls"] += 1
            aggregates[jurisdiction]["minutes"] += call.billable_minutes
            aggregates[jurisdiction]["charges"] += call.final_charge

        # Round minutes
        for agg in aggregates.values():
            agg["minutes"] = agg["minutes"].quantize(
                Decimal("0.01"), rounding=ROUND_HALF_UP
            )
            agg["charges"] = agg["charges"].quantize(
                Decimal("0.01"), rounding=ROUND_HALF_UP
            )

        return aggregates

    def _build_line_items(self, aggregates: dict[str, dict]) -> list[LineItem]:
        """Build invoice line items from aggregates."""
        line_items = []

        # Get rates for display
        rates = self.rating_engine.DEFAULT_RATES

        jurisdiction_names = {
            "interstate": "Interstate Long Distance",
            "intrastate": "Intrastate Long Distance",
            "international": "International",
            "toll_free": "Toll-Free (8XX)",
        }

        jurisdiction_rates = {
            "interstate": rates.interstate.rate_per_minute,
            "intrastate": rates.intrastate.rate_per_minute,
            "international": rates.international.rate_per_minute,
            "toll_free": rates.toll_free.rate_per_minute,
        }

        for jurisdiction, data in aggregates.items():
            if data["calls"] > 0:
                line_items.append(
                    LineItem(
                        description=f"{jurisdiction_names.get(jurisdiction, jurisdiction)} "
                        f"({data['calls']} calls)",
                        quantity=data["minutes"],
                        rate=jurisdiction_rates.get(jurisdiction, Decimal("0")),
                        amount=data["charges"],
                        jurisdiction=jurisdiction,
                    )
                )

        return line_items

    def _get_client_name(self, client_id: str) -> str:
        """Get client name from database."""
        result = self.conn.execute(
            "SELECT name FROM clients WHERE id = ? OR account_id = ?",
            [client_id, client_id],
        ).fetchone()

        return result[0] if result else client_id

    def _create_empty_invoice(
        self, client_id: str, billing_period: str, invoice_date: date
    ) -> Invoice:
        """Create invoice with zero usage."""
        client_name = self._get_client_name(client_id)
        invoice_number = f"INV-{client_id}-{billing_period.replace('-', '')}"

        return Invoice(
            invoice_id=f"{client_id}-{billing_period}",
            invoice_number=invoice_number,
            client_id=client_id,
            client_name=client_name,
            billing_period=billing_period,
            invoice_date=invoice_date,
            total_calls=0,
            answered_calls=0,
            interstate_minutes=Decimal("0"),
            intrastate_minutes=Decimal("0"),
            international_minutes=Decimal("0"),
            toll_free_minutes=Decimal("0"),
            total_minutes=Decimal("0"),
            interstate_ratio=Decimal("0"),
            intrastate_ratio=Decimal("0"),
            interstate_charges=Decimal("0"),
            intrastate_charges=Decimal("0"),
            international_charges=Decimal("0"),
            toll_free_charges=Decimal("0"),
            line_items=[],
            subtotal=Decimal("0"),
            total=Decimal("0"),
            notes=["No billable calls for this period"],
        )

    def calculate_all_clients(self, billing_period: str) -> list[Invoice]:
        """
        Calculate invoices for all active clients.

        Returns:
            List of Invoice objects
        """
        # Get all clients with activity in this period
        client_ids = self.conn.execute(
            """
            SELECT DISTINCT client_id
            FROM cdr_records
            WHERE billing_period = ?
              AND client_id IS NOT NULL
            """,
            [billing_period],
        ).fetchall()

        invoices = []
        for (client_id,) in client_ids:
            invoice = self.calculate_invoice(client_id, billing_period)
            invoices.append(invoice)

        return invoices
