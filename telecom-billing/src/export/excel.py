"""
Excel Report Generator

Generates Excel reports that replicate the familiar format from
your client's 32-tab master spreadsheet.

Features:
- Multi-sheet workbook (Summary, Details by jurisdiction, Invoice)
- Formatted tables with totals
- Charts for ratio visualization
- Invoice-ready format
"""

from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Optional
import duckdb

from openpyxl import Workbook
from openpyxl.styles import Font, Alignment, Border, Side, PatternFill, NamedStyle
from openpyxl.utils.dataframe import dataframe_to_rows
from openpyxl.chart import PieChart, Reference
from openpyxl.chart.label import DataLabelList

from ..billing.calculator import Invoice
from ..db.queries import CDRQueries


@dataclass
class ExportConfig:
    """Configuration for Excel export."""

    include_summary: bool = True
    include_detail_sheets: bool = True
    include_invoice: bool = True
    include_ratio_chart: bool = True
    include_daily_breakdown: bool = True
    company_name: str = "Your Company Name"
    company_address: str = ""
    company_phone: str = ""


class ExcelExporter:
    """
    Generates Excel reports from billing data.

    This creates a workbook similar to the existing 32-tab spreadsheet,
    but auto-generated from the database.
    """

    def __init__(self, conn: duckdb.DuckDBPyConnection, config: Optional[ExportConfig] = None):
        """
        Initialize exporter.

        Args:
            conn: DuckDB connection
            config: Export configuration
        """
        self.conn = conn
        self.config = config or ExportConfig()
        self.queries = CDRQueries(conn)
        self._setup_styles()

    def _setup_styles(self):
        """Create reusable styles for the workbook."""
        # Header style
        self.header_font = Font(bold=True, color="FFFFFF")
        self.header_fill = PatternFill(
            start_color="4472C4", end_color="4472C4", fill_type="solid"
        )
        self.header_alignment = Alignment(horizontal="center", vertical="center")

        # Currency style
        self.currency_format = "$#,##0.00"
        self.percent_format = "0.00%"
        self.number_format = "#,##0.00"

        # Border
        thin_border = Side(style="thin", color="000000")
        self.cell_border = Border(
            left=thin_border, right=thin_border, top=thin_border, bottom=thin_border
        )

        # Total row style
        self.total_font = Font(bold=True)
        self.total_fill = PatternFill(
            start_color="E2EFDA", end_color="E2EFDA", fill_type="solid"
        )

    def export_invoice_report(
        self,
        invoice: Invoice,
        output_path: Path,
        include_detail: bool = True,
    ) -> Path:
        """
        Export a complete invoice report to Excel.

        Creates a workbook with:
        - Summary sheet
        - Invoice sheet
        - Interstate detail (if include_detail)
        - Intrastate detail (if include_detail)
        - International detail (if include_detail)
        - Toll-free detail (if include_detail)
        - Daily breakdown
        - Ratio analysis

        Args:
            invoice: Invoice to export
            output_path: Output file path
            include_detail: Include CDR detail sheets

        Returns:
            Path to generated file
        """
        wb = Workbook()

        # Remove default sheet
        wb.remove(wb.active)

        # 1. Summary Sheet
        self._create_summary_sheet(wb, invoice)

        # 2. Invoice Sheet
        self._create_invoice_sheet(wb, invoice)

        # 3. Detail Sheets (if requested)
        if include_detail:
            for jurisdiction in ["interstate", "intrastate", "international", "toll_free"]:
                self._create_detail_sheet(wb, invoice, jurisdiction)

        # 4. Daily Breakdown
        self._create_daily_breakdown_sheet(wb, invoice)

        # 5. Ratio Analysis
        self._create_ratio_sheet(wb, invoice)

        # Save
        output_path = Path(output_path)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        wb.save(output_path)

        return output_path

    def _create_summary_sheet(self, wb: Workbook, invoice: Invoice):
        """Create summary sheet with key metrics."""
        ws = wb.create_sheet("Summary")

        # Title
        ws["A1"] = f"Billing Summary - {invoice.billing_period}"
        ws["A1"].font = Font(bold=True, size=16)
        ws.merge_cells("A1:D1")

        # Client info
        ws["A3"] = "Client:"
        ws["B3"] = invoice.client_name
        ws["A4"] = "Account ID:"
        ws["B4"] = invoice.client_id
        ws["A5"] = "Billing Period:"
        ws["B5"] = invoice.billing_period
        ws["A6"] = "Invoice Date:"
        ws["B6"] = invoice.invoice_date.strftime("%Y-%m-%d")

        # Call summary
        ws["A8"] = "CALL SUMMARY"
        ws["A8"].font = Font(bold=True, size=12)

        headers = ["Metric", "Value"]
        for col, header in enumerate(headers, 1):
            cell = ws.cell(row=9, column=col, value=header)
            cell.font = self.header_font
            cell.fill = self.header_fill
            cell.alignment = self.header_alignment

        summary_data = [
            ("Total Calls", invoice.total_calls),
            ("Answered Calls", invoice.answered_calls),
            ("Total Minutes", f"{invoice.total_minutes:,.2f}"),
            ("", ""),
            ("Interstate Minutes", f"{invoice.interstate_minutes:,.2f}"),
            ("Intrastate Minutes", f"{invoice.intrastate_minutes:,.2f}"),
            ("International Minutes", f"{invoice.international_minutes:,.2f}"),
            ("Toll-Free Minutes", f"{invoice.toll_free_minutes:,.2f}"),
            ("", ""),
            ("Interstate Ratio", f"{float(invoice.interstate_ratio) * 100:.2f}%"),
            ("Intrastate Ratio", f"{float(invoice.intrastate_ratio) * 100:.2f}%"),
        ]

        for row_idx, (label, value) in enumerate(summary_data, 10):
            ws.cell(row=row_idx, column=1, value=label)
            ws.cell(row=row_idx, column=2, value=value)

        # Charges summary
        ws["D8"] = "CHARGES SUMMARY"
        ws["D8"].font = Font(bold=True, size=12)

        headers = ["Category", "Amount"]
        for col, header in enumerate(headers, 4):
            cell = ws.cell(row=9, column=col, value=header)
            cell.font = self.header_font
            cell.fill = self.header_fill
            cell.alignment = self.header_alignment

        charges_data = [
            ("Interstate Charges", invoice.interstate_charges),
            ("Intrastate Charges", invoice.intrastate_charges),
            ("International Charges", invoice.international_charges),
            ("Toll-Free Charges", invoice.toll_free_charges),
            ("", ""),
            ("Subtotal", invoice.subtotal),
            ("Volume Discount", -invoice.volume_discount if invoice.volume_discount else Decimal("0")),
            ("Ratio Adjustment", invoice.ratio_adjustment),
            ("Other Adjustments", invoice.other_adjustments),
            ("", ""),
            ("TOTAL", invoice.total),
        ]

        for row_idx, (label, amount) in enumerate(charges_data, 10):
            ws.cell(row=row_idx, column=4, value=label)
            cell = ws.cell(row=row_idx, column=5, value=float(amount) if amount else "")
            if amount and label:
                cell.number_format = self.currency_format
            if label == "TOTAL":
                ws.cell(row=row_idx, column=4).font = self.total_font
                cell.font = self.total_font
                cell.fill = self.total_fill

        # Add pie chart for ratio visualization
        if invoice.total_minutes > 0:
            chart = PieChart()
            chart.title = "Traffic Mix (Interstate vs Intrastate)"

            # Data for chart
            ws["G9"] = "Jurisdiction"
            ws["H9"] = "Minutes"
            ws["G10"] = "Interstate"
            ws["H10"] = float(invoice.interstate_minutes)
            ws["G11"] = "Intrastate"
            ws["H11"] = float(invoice.intrastate_minutes)

            data = Reference(ws, min_col=8, min_row=9, max_row=11)
            labels = Reference(ws, min_col=7, min_row=10, max_row=11)

            chart.add_data(data, titles_from_data=True)
            chart.set_categories(labels)
            chart.dataLabels = DataLabelList()
            chart.dataLabels.showPercent = True
            chart.dataLabels.showVal = False

            ws.add_chart(chart, "G13")

        # Column widths
        ws.column_dimensions["A"].width = 20
        ws.column_dimensions["B"].width = 15
        ws.column_dimensions["D"].width = 20
        ws.column_dimensions["E"].width = 15

    def _create_invoice_sheet(self, wb: Workbook, invoice: Invoice):
        """Create printable invoice sheet."""
        ws = wb.create_sheet("Invoice")

        # Company header
        ws["A1"] = self.config.company_name
        ws["A1"].font = Font(bold=True, size=18)
        ws.merge_cells("A1:F1")

        if self.config.company_address:
            ws["A2"] = self.config.company_address

        # Invoice title
        ws["A5"] = "INVOICE"
        ws["A5"].font = Font(bold=True, size=24)

        # Invoice details
        ws["A7"] = "Invoice Number:"
        ws["B7"] = invoice.invoice_number
        ws["D7"] = "Invoice Date:"
        ws["E7"] = invoice.invoice_date.strftime("%Y-%m-%d")

        ws["A8"] = "Billing Period:"
        ws["B8"] = invoice.billing_period

        # Bill To
        ws["A10"] = "BILL TO:"
        ws["A10"].font = Font(bold=True)
        ws["A11"] = invoice.client_name
        ws["A12"] = f"Account: {invoice.client_id}"

        # Line items header
        headers = ["Description", "Quantity (Min)", "Rate", "Amount"]
        for col, header in enumerate(headers, 1):
            cell = ws.cell(row=15, column=col, value=header)
            cell.font = self.header_font
            cell.fill = self.header_fill
            cell.alignment = self.header_alignment
            cell.border = self.cell_border

        # Line items
        row = 16
        for item in invoice.line_items:
            ws.cell(row=row, column=1, value=item.description).border = self.cell_border
            ws.cell(row=row, column=2, value=float(item.quantity)).number_format = self.number_format
            ws.cell(row=row, column=2).border = self.cell_border
            ws.cell(row=row, column=3, value=float(item.rate)).number_format = self.currency_format
            ws.cell(row=row, column=3).border = self.cell_border
            ws.cell(row=row, column=4, value=float(item.amount)).number_format = self.currency_format
            ws.cell(row=row, column=4).border = self.cell_border
            row += 1

        # Subtotal
        row += 1
        ws.cell(row=row, column=3, value="Subtotal:").font = Font(bold=True)
        ws.cell(row=row, column=4, value=float(invoice.subtotal)).number_format = self.currency_format

        # Adjustments
        if invoice.volume_discount > 0:
            row += 1
            ws.cell(row=row, column=3, value="Volume Discount:")
            ws.cell(row=row, column=4, value=-float(invoice.volume_discount)).number_format = self.currency_format

        if invoice.ratio_adjustment != 0:
            row += 1
            ws.cell(row=row, column=3, value="Ratio Adjustment:")
            ws.cell(row=row, column=4, value=float(invoice.ratio_adjustment)).number_format = self.currency_format

        if invoice.other_adjustments > 0:
            row += 1
            ws.cell(row=row, column=3, value="Other Adjustments:")
            ws.cell(row=row, column=4, value=float(invoice.other_adjustments)).number_format = self.currency_format

        # Total
        row += 2
        ws.cell(row=row, column=3, value="TOTAL DUE:").font = Font(bold=True, size=14)
        total_cell = ws.cell(row=row, column=4, value=float(invoice.total))
        total_cell.number_format = self.currency_format
        total_cell.font = Font(bold=True, size=14)
        total_cell.fill = self.total_fill

        # Notes
        if invoice.notes:
            row += 3
            ws.cell(row=row, column=1, value="Notes:").font = Font(bold=True)
            for note in invoice.notes:
                row += 1
                ws.cell(row=row, column=1, value=f"• {note}")

        # Ratio summary box
        row += 3
        ws.cell(row=row, column=1, value="TRAFFIC MIX ANALYSIS").font = Font(bold=True)
        row += 1
        ws.cell(row=row, column=1, value=f"Interstate: {float(invoice.interstate_ratio) * 100:.2f}%")
        ws.cell(row=row, column=2, value=f"({invoice.interstate_minutes:,.2f} min)")
        row += 1
        ws.cell(row=row, column=1, value=f"Intrastate: {float(invoice.intrastate_ratio) * 100:.2f}%")
        ws.cell(row=row, column=2, value=f"({invoice.intrastate_minutes:,.2f} min)")

        # Column widths
        ws.column_dimensions["A"].width = 40
        ws.column_dimensions["B"].width = 18
        ws.column_dimensions["C"].width = 12
        ws.column_dimensions["D"].width = 15
        ws.column_dimensions["E"].width = 15

    def _create_detail_sheet(self, wb: Workbook, invoice: Invoice, jurisdiction: str):
        """Create detail sheet for a specific jurisdiction."""
        # Get detail data
        details = self.queries.get_jurisdiction_detail(
            invoice.client_id, invoice.billing_period, jurisdiction
        )

        if not details:
            return  # Don't create empty sheets

        sheet_name = {
            "interstate": "Interstate Detail",
            "intrastate": "Intrastate Detail",
            "international": "International Detail",
            "toll_free": "Toll-Free Detail",
        }.get(jurisdiction, f"{jurisdiction.title()} Detail")

        ws = wb.create_sheet(sheet_name)

        # Title
        ws["A1"] = f"{sheet_name} - {invoice.billing_period}"
        ws["A1"].font = Font(bold=True, size=14)
        ws.merge_cells("A1:H1")

        # Headers
        headers = [
            "Date/Time",
            "From",
            "To",
            "From State",
            "To State",
            "Duration (sec)",
            "Billable (sec)",
            "Billable (min)",
        ]

        for col, header in enumerate(headers, 1):
            cell = ws.cell(row=3, column=col, value=header)
            cell.font = self.header_font
            cell.fill = self.header_fill
            cell.alignment = self.header_alignment

        # Data rows
        for row_idx, detail in enumerate(details, 4):
            ws.cell(row=row_idx, column=1, value=str(detail["datetime"]))
            ws.cell(row=row_idx, column=2, value=detail["source"])
            ws.cell(row=row_idx, column=3, value=detail["destination"])
            ws.cell(row=row_idx, column=4, value=detail["source_state"] or "")
            ws.cell(row=row_idx, column=5, value=detail["dest_state"] or "")
            ws.cell(row=row_idx, column=6, value=detail["duration_sec"])
            ws.cell(row=row_idx, column=7, value=detail["billable_sec"])
            ws.cell(row=row_idx, column=8, value=float(detail["billable_min"]))
            ws.cell(row=row_idx, column=8).number_format = "0.0000"

        # Totals row
        total_row = len(details) + 4
        ws.cell(row=total_row, column=1, value="TOTAL").font = self.total_font
        ws.cell(row=total_row, column=6, value=f"=SUM(F4:F{total_row-1})")
        ws.cell(row=total_row, column=7, value=f"=SUM(G4:G{total_row-1})")
        ws.cell(row=total_row, column=8, value=f"=SUM(H4:H{total_row-1})")
        ws.cell(row=total_row, column=8).number_format = "0.00"

        for col in range(1, 9):
            ws.cell(row=total_row, column=col).fill = self.total_fill

        # Column widths
        ws.column_dimensions["A"].width = 20
        ws.column_dimensions["B"].width = 15
        ws.column_dimensions["C"].width = 15
        ws.column_dimensions["D"].width = 10
        ws.column_dimensions["E"].width = 10
        ws.column_dimensions["F"].width = 14
        ws.column_dimensions["G"].width = 14
        ws.column_dimensions["H"].width = 14

    def _create_daily_breakdown_sheet(self, wb: Workbook, invoice: Invoice):
        """Create daily breakdown sheet."""
        ws = wb.create_sheet("Daily Breakdown")

        # Get daily data
        daily_data = self.queries.get_daily_breakdown(
            invoice.client_id, invoice.billing_period
        )

        if not daily_data:
            ws["A1"] = "No data for this period"
            return

        # Title
        ws["A1"] = f"Daily Call Volume - {invoice.billing_period}"
        ws["A1"].font = Font(bold=True, size=14)

        # Headers
        headers = [
            "Date",
            "Total Calls",
            "Total Minutes",
            "Interstate Calls",
            "Intrastate Calls",
            "Interstate Min",
            "Intrastate Min",
        ]

        for col, header in enumerate(headers, 1):
            cell = ws.cell(row=3, column=col, value=header)
            cell.font = self.header_font
            cell.fill = self.header_fill

        # Data
        for row_idx, day in enumerate(daily_data, 4):
            ws.cell(row=row_idx, column=1, value=str(day["date"])[:10])
            ws.cell(row=row_idx, column=2, value=day["total_calls"])
            ws.cell(row=row_idx, column=3, value=float(day["total_minutes"] or 0))
            ws.cell(row=row_idx, column=4, value=day["interstate_calls"] or 0)
            ws.cell(row=row_idx, column=5, value=day["intrastate_calls"] or 0)
            ws.cell(row=row_idx, column=6, value=float(day["interstate_minutes"] or 0))
            ws.cell(row=row_idx, column=7, value=float(day["intrastate_minutes"] or 0))

        # Column widths
        for col in ws.columns:
            ws.column_dimensions[col[0].column_letter].width = 15

    def _create_ratio_sheet(self, wb: Workbook, invoice: Invoice):
        """Create ratio analysis sheet."""
        ws = wb.create_sheet("Ratio Analysis")

        # Title
        ws["A1"] = "Interstate/Intrastate Ratio Analysis"
        ws["A1"].font = Font(bold=True, size=16)

        # Current period stats
        ws["A4"] = "CURRENT PERIOD"
        ws["A4"].font = Font(bold=True, size=12)

        ws["A5"] = "Billing Period:"
        ws["B5"] = invoice.billing_period

        ws["A7"] = "Jurisdiction"
        ws["B7"] = "Minutes"
        ws["C7"] = "Percentage"
        for col in range(1, 4):
            ws.cell(row=7, column=col).font = self.header_font
            ws.cell(row=7, column=col).fill = self.header_fill

        ws["A8"] = "Interstate"
        ws["B8"] = float(invoice.interstate_minutes)
        ws["C8"] = float(invoice.interstate_ratio)
        ws["C8"].number_format = self.percent_format

        ws["A9"] = "Intrastate"
        ws["B9"] = float(invoice.intrastate_minutes)
        ws["C9"] = float(invoice.intrastate_ratio)
        ws["C9"].number_format = self.percent_format

        total_juris = invoice.interstate_minutes + invoice.intrastate_minutes
        ws["A10"] = "Total"
        ws["B10"] = float(total_juris)
        ws["C10"] = "100.00%"
        for col in range(1, 4):
            ws.cell(row=10, column=col).font = self.total_font
            ws.cell(row=10, column=col).fill = self.total_fill

        # FCC Safe Harbor comparison
        ws["A13"] = "FCC SAFE HARBOR COMPARISON"
        ws["A13"].font = Font(bold=True, size=12)

        ws["A14"] = "The FCC safe harbor ratio is 64.9% interstate / 35.1% intrastate."
        ws.merge_cells("A14:E14")

        ws["A16"] = "Your interstate ratio:"
        ws["B16"] = f"{float(invoice.interstate_ratio) * 100:.2f}%"
        ws["A17"] = "FCC safe harbor:"
        ws["B17"] = "64.90%"
        ws["A18"] = "Difference:"
        diff = float(invoice.interstate_ratio) * 100 - 64.9
        ws["B18"] = f"{diff:+.2f}%"

        if diff < 0:
            ws["C18"] = "(Higher intrastate than safe harbor - may indicate traffic patterns)"
        else:
            ws["C18"] = "(Lower intrastate than safe harbor)"

        # Column widths
        ws.column_dimensions["A"].width = 25
        ws.column_dimensions["B"].width = 15
        ws.column_dimensions["C"].width = 15
        ws.column_dimensions["D"].width = 50

    def export_batch_summary(
        self, invoices: list[Invoice], output_path: Path
    ) -> Path:
        """
        Export summary of multiple invoices (all clients for a period).

        Args:
            invoices: List of invoices
            output_path: Output file path

        Returns:
            Path to generated file
        """
        wb = Workbook()
        ws = wb.active
        ws.title = "Client Summary"

        # Title
        if invoices:
            ws["A1"] = f"Billing Summary - All Clients - {invoices[0].billing_period}"
        else:
            ws["A1"] = "Billing Summary - All Clients"
        ws["A1"].font = Font(bold=True, size=16)

        # Headers
        headers = [
            "Client",
            "Account ID",
            "Total Calls",
            "Total Minutes",
            "Interstate Min",
            "Intrastate Min",
            "Interstate %",
            "Total Charges",
        ]

        for col, header in enumerate(headers, 1):
            cell = ws.cell(row=3, column=col, value=header)
            cell.font = self.header_font
            cell.fill = self.header_fill

        # Data
        for row_idx, inv in enumerate(invoices, 4):
            ws.cell(row=row_idx, column=1, value=inv.client_name)
            ws.cell(row=row_idx, column=2, value=inv.client_id)
            ws.cell(row=row_idx, column=3, value=inv.total_calls)
            ws.cell(row=row_idx, column=4, value=float(inv.total_minutes))
            ws.cell(row=row_idx, column=5, value=float(inv.interstate_minutes))
            ws.cell(row=row_idx, column=6, value=float(inv.intrastate_minutes))
            cell = ws.cell(row=row_idx, column=7, value=float(inv.interstate_ratio))
            cell.number_format = self.percent_format
            cell = ws.cell(row=row_idx, column=8, value=float(inv.total))
            cell.number_format = self.currency_format

        # Totals
        total_row = len(invoices) + 4
        ws.cell(row=total_row, column=1, value="TOTAL").font = self.total_font
        for col in range(3, 9):
            if col != 7:  # Skip percentage column for sum
                ws.cell(row=total_row, column=col, value=f"=SUM({chr(64+col)}4:{chr(64+col)}{total_row-1})")
            ws.cell(row=total_row, column=col).fill = self.total_fill

        # Column widths
        widths = [25, 15, 12, 15, 15, 15, 12, 15]
        for i, width in enumerate(widths, 1):
            ws.column_dimensions[chr(64 + i)].width = width

        output_path = Path(output_path)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        wb.save(output_path)

        return output_path
