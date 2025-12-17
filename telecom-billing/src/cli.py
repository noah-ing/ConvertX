#!/usr/bin/env python3
"""
Telecom Billing CLI

Command-line interface for the billing automation system.
Replaces 20 hours/month of manual Excel work with simple commands.

Usage:
    telecom-billing import csv <file> --client <id> --period <YYYY-MM>
    telecom-billing calculate <client> <period>
    telecom-billing export <client> <period> --output <file>
    telecom-billing report all --period <YYYY-MM>
"""

import sys
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Optional

import typer
from rich.console import Console
from rich.table import Table
from rich.progress import Progress, SpinnerColumn, TextColumn
from rich.panel import Panel

from .db.schema import init_database, get_connection
from .db.queries import CDRQueries
from .billing.calculator import BillingCalculator
from .billing.jurisdiction import JurisdictionClassifier
from .billing.rating import RatingEngine
from .export.excel import ExcelExporter, ExportConfig
from .utils.config import load_config
from .utils.importer import CDRImporter

app = typer.Typer(
    name="telecom-billing",
    help="Automated telecom billing for MSPs - Vitelity/SkySwitch CDR processing",
    add_completion=False,
)
console = Console()


@app.command()
def init():
    """Initialize the database."""
    with console.status("Initializing database..."):
        conn = init_database()
        conn.close()
    console.print("[green]✓[/green] Database initialized successfully")


@app.command("import")
def import_data(
    file_path: Path = typer.Argument(..., help="Path to CSV file"),
    client: str = typer.Option(..., "--client", "-c", help="Client ID"),
    period: str = typer.Option(..., "--period", "-p", help="Billing period (YYYY-MM)"),
    source: str = typer.Option("csv_import", "--source", "-s", help="Source identifier"),
):
    """
    Import CDR data from a CSV file.

    This replaces the manual process of copying data into Excel.

    Example:
        telecom-billing import data.csv --client ACME --period 2024-01
    """
    if not file_path.exists():
        console.print(f"[red]Error:[/red] File not found: {file_path}")
        raise typer.Exit(1)

    # Validate period format
    try:
        datetime.strptime(period, "%Y-%m")
    except ValueError:
        console.print("[red]Error:[/red] Period must be in YYYY-MM format")
        raise typer.Exit(1)

    conn = init_database()
    importer = CDRImporter(conn)

    with Progress(
        SpinnerColumn(),
        TextColumn("[progress.description]{task.description}"),
        console=console,
    ) as progress:
        progress.add_task(f"Importing {file_path.name}...", total=None)

        result = importer.import_from_csv(
            file_path=file_path,
            source=source,
            client_id=client,
            billing_period=period,
        )

    # Display results
    table = Table(title="Import Results")
    table.add_column("Metric", style="cyan")
    table.add_column("Value", style="green")

    table.add_row("Batch ID", result.batch_id)
    table.add_row("Records Processed", str(result.records_processed))
    table.add_row("Records Imported", str(result.records_imported))
    table.add_row("Records Skipped", str(result.records_skipped))
    table.add_row("Records Failed", str(result.records_failed))
    table.add_row("Duration", f"{result.duration_seconds:.2f}s")

    console.print(table)

    if result.errors:
        console.print("\n[yellow]Errors:[/yellow]")
        for error in result.errors:
            console.print(f"  • {error}")

    conn.close()


@app.command()
def calculate(
    client: str = typer.Argument(..., help="Client ID"),
    period: str = typer.Argument(..., help="Billing period (YYYY-MM)"),
    show_detail: bool = typer.Option(False, "--detail", "-d", help="Show detailed breakdown"),
):
    """
    Calculate billing for a client/period.

    This replaces the manual pivot table and formula calculations.

    Example:
        telecom-billing calculate ACME 2024-01
    """
    conn = init_database()
    calculator = BillingCalculator(conn)

    with console.status(f"Calculating billing for {client} - {period}..."):
        invoice = calculator.calculate_invoice(client, period)

    # Display invoice summary
    console.print(Panel(f"[bold]Invoice Summary[/bold]\n{invoice.client_name} - {period}"))

    # Key metrics table
    table = Table(title="Billing Summary")
    table.add_column("Metric", style="cyan")
    table.add_column("Value", justify="right", style="green")

    table.add_row("Total Calls", str(invoice.total_calls))
    table.add_row("Total Minutes", f"{invoice.total_minutes:,.2f}")
    table.add_row("", "")
    table.add_row("Interstate Minutes", f"{invoice.interstate_minutes:,.2f}")
    table.add_row("Intrastate Minutes", f"{invoice.intrastate_minutes:,.2f}")
    table.add_row("", "")
    table.add_row("[bold]Interstate Ratio[/bold]", f"[bold]{float(invoice.interstate_ratio)*100:.2f}%[/bold]")
    table.add_row("[bold]Intrastate Ratio[/bold]", f"[bold]{float(invoice.intrastate_ratio)*100:.2f}%[/bold]")

    console.print(table)

    # Charges table
    charges_table = Table(title="Charges")
    charges_table.add_column("Category", style="cyan")
    charges_table.add_column("Amount", justify="right", style="green")

    charges_table.add_row("Interstate", f"${invoice.interstate_charges:,.2f}")
    charges_table.add_row("Intrastate", f"${invoice.intrastate_charges:,.2f}")
    if invoice.international_charges > 0:
        charges_table.add_row("International", f"${invoice.international_charges:,.2f}")
    if invoice.toll_free_charges > 0:
        charges_table.add_row("Toll-Free", f"${invoice.toll_free_charges:,.2f}")
    charges_table.add_row("", "")
    charges_table.add_row("Subtotal", f"${invoice.subtotal:,.2f}")
    if invoice.volume_discount > 0:
        charges_table.add_row("Volume Discount", f"-${invoice.volume_discount:,.2f}")
    if invoice.ratio_adjustment != 0:
        charges_table.add_row("Ratio Adjustment", f"${invoice.ratio_adjustment:,.2f}")
    charges_table.add_row("", "")
    charges_table.add_row("[bold]TOTAL[/bold]", f"[bold]${invoice.total:,.2f}[/bold]")

    console.print(charges_table)

    # Notes
    if invoice.notes:
        console.print("\n[yellow]Notes:[/yellow]")
        for note in invoice.notes:
            console.print(f"  • {note}")

    conn.close()


@app.command()
def export(
    client: str = typer.Argument(..., help="Client ID"),
    period: str = typer.Argument(..., help="Billing period (YYYY-MM)"),
    output: Optional[Path] = typer.Option(None, "--output", "-o", help="Output file path"),
    include_detail: bool = typer.Option(True, "--detail/--no-detail", help="Include CDR detail sheets"),
):
    """
    Export invoice to Excel.

    Generates a multi-sheet Excel workbook similar to your existing format.

    Example:
        telecom-billing export ACME 2024-01 --output invoice.xlsx
    """
    conn = init_database()
    calculator = BillingCalculator(conn)
    exporter = ExcelExporter(conn)

    # Default output path
    if output is None:
        output = Path(f"./output/invoice_{client}_{period}.xlsx")

    with console.status(f"Generating invoice for {client} - {period}..."):
        invoice = calculator.calculate_invoice(client, period)
        output_path = exporter.export_invoice_report(invoice, output, include_detail)

    console.print(f"[green]✓[/green] Invoice exported to: {output_path}")
    console.print(f"  Total: ${invoice.total:,.2f}")
    console.print(f"  Interstate/Intrastate: {float(invoice.interstate_ratio)*100:.1f}% / {float(invoice.intrastate_ratio)*100:.1f}%")

    conn.close()


@app.command()
def report(
    period: str = typer.Argument(..., help="Billing period (YYYY-MM)"),
    output: Optional[Path] = typer.Option(None, "--output", "-o", help="Output file path"),
):
    """
    Generate report for all clients in a billing period.

    Example:
        telecom-billing report 2024-01 --output monthly_summary.xlsx
    """
    conn = init_database()
    calculator = BillingCalculator(conn)
    exporter = ExcelExporter(conn)

    with console.status(f"Calculating billing for all clients - {period}..."):
        invoices = calculator.calculate_all_clients(period)

    if not invoices:
        console.print(f"[yellow]No billing data found for period {period}[/yellow]")
        conn.close()
        return

    # Display summary
    table = Table(title=f"All Clients - {period}")
    table.add_column("Client", style="cyan")
    table.add_column("Calls", justify="right")
    table.add_column("Minutes", justify="right")
    table.add_column("Interstate %", justify="right")
    table.add_column("Total", justify="right", style="green")

    total_charges = Decimal("0")
    for inv in invoices:
        table.add_row(
            inv.client_name,
            str(inv.total_calls),
            f"{inv.total_minutes:,.2f}",
            f"{float(inv.interstate_ratio)*100:.1f}%",
            f"${inv.total:,.2f}",
        )
        total_charges += inv.total

    table.add_row("", "", "", "", "")
    table.add_row("[bold]TOTAL[/bold]", "", "", "", f"[bold]${total_charges:,.2f}[/bold]")

    console.print(table)

    # Export if output specified
    if output:
        output_path = exporter.export_batch_summary(invoices, output)
        console.print(f"\n[green]✓[/green] Report exported to: {output_path}")

    conn.close()


@app.command()
def stats(
    period: str = typer.Argument(..., help="Billing period (YYYY-MM)"),
):
    """
    Show import statistics for a billing period.

    Example:
        telecom-billing stats 2024-01
    """
    conn = init_database()
    queries = CDRQueries(conn)
    importer = CDRImporter(conn)

    # Get import stats
    stats = importer.get_import_stats(period)

    if not stats:
        console.print(f"[yellow]No data found for period {period}[/yellow]")
        conn.close()
        return

    table = Table(title=f"Import Statistics - {period}")
    table.add_column("Source", style="cyan")
    table.add_column("Records", justify="right")
    table.add_column("Batches", justify="right")
    table.add_column("Earliest Call", justify="right")
    table.add_column("Latest Call", justify="right")

    for stat in stats:
        table.add_row(
            stat["source"],
            str(stat["records"]),
            str(stat["batches"]),
            str(stat["earliest"])[:19] if stat["earliest"] else "-",
            str(stat["latest"])[:19] if stat["latest"] else "-",
        )

    console.print(table)

    # Get jurisdiction breakdown
    result = conn.execute(
        """
        SELECT
            jurisdiction,
            COUNT(*) as calls,
            SUM(billable_seconds) / 60.0 as minutes
        FROM cdr_records
        WHERE billing_period = ?
          AND disposition = 'ANSWERED'
        GROUP BY jurisdiction
        ORDER BY minutes DESC
        """,
        [period],
    ).fetchall()

    if result:
        juris_table = Table(title="Jurisdiction Breakdown")
        juris_table.add_column("Jurisdiction", style="cyan")
        juris_table.add_column("Calls", justify="right")
        juris_table.add_column("Minutes", justify="right")

        for row in result:
            juris_table.add_row(row[0], str(row[1]), f"{row[2]:,.2f}")

        console.print(juris_table)

    conn.close()


@app.command()
def query(
    client: str = typer.Argument(..., help="Client ID"),
    period: str = typer.Argument(..., help="Billing period (YYYY-MM)"),
    top: int = typer.Option(10, "--top", "-t", help="Number of top destinations to show"),
):
    """
    Query billing data for analysis.

    Shows top destinations and daily breakdown.

    Example:
        telecom-billing query ACME 2024-01 --top 20
    """
    conn = init_database()
    queries = CDRQueries(conn)

    # Top destinations
    destinations = queries.get_top_destinations(client, period, top)

    if destinations:
        table = Table(title=f"Top {top} Destinations - {client} - {period}")
        table.add_column("Destination", style="cyan")
        table.add_column("State")
        table.add_column("Type")
        table.add_column("Calls", justify="right")
        table.add_column("Minutes", justify="right", style="green")

        for dest in destinations:
            table.add_row(
                dest["destination"],
                dest["state"] or "-",
                dest["jurisdiction"],
                str(dest["calls"]),
                f"{dest['minutes']:,.2f}",
            )

        console.print(table)

    # Daily breakdown
    daily = queries.get_daily_breakdown(client, period)

    if daily:
        daily_table = Table(title="Daily Volume")
        daily_table.add_column("Date", style="cyan")
        daily_table.add_column("Calls", justify="right")
        daily_table.add_column("Minutes", justify="right")
        daily_table.add_column("Interstate", justify="right")
        daily_table.add_column("Intrastate", justify="right")

        for day in daily[-10:]:  # Last 10 days
            daily_table.add_row(
                str(day["date"])[:10],
                str(day["total_calls"]),
                f"{day['total_minutes']:,.2f}",
                f"{day['interstate_minutes'] or 0:,.2f}",
                f"{day['intrastate_minutes'] or 0:,.2f}",
            )

        console.print(daily_table)

    # Ratio trend
    trend = queries.get_ratio_trend(client, 6)

    if trend:
        trend_table = Table(title="Ratio Trend (Last 6 Months)")
        trend_table.add_column("Period", style="cyan")
        trend_table.add_column("Interstate Min", justify="right")
        trend_table.add_column("Intrastate Min", justify="right")
        trend_table.add_column("Interstate %", justify="right", style="green")
        trend_table.add_column("Intrastate %", justify="right", style="yellow")

        for t in trend:
            trend_table.add_row(
                t["period"],
                f"{t['interstate_minutes'] or 0:,.2f}",
                f"{t['intrastate_minutes'] or 0:,.2f}",
                f"{t['interstate_percent'] or 0:.2f}%",
                f"{t['intrastate_percent'] or 0:.2f}%",
            )

        console.print(trend_table)

    conn.close()


def main():
    """Entry point for the CLI."""
    app()


if __name__ == "__main__":
    main()
