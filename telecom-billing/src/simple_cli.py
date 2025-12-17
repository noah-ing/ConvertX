#!/usr/bin/env python3
"""
Simple Billing Automation CLI

This is the streamlined CLI that does ONE thing well:
1. Pull CDR data from Vitelity/SkySwitch (or import from CSV)
2. Paste it into the existing master spreadsheet
3. Refresh all pivot tables
4. Done!

No complicated billing engine - we trust his 30-year Excel spreadsheet.

Usage:
    # Inspect the spreadsheet first
    billing inspect "Master_Billing.xlsx"

    # Import from CSV and refresh
    billing refresh "Master_Billing.xlsx" --csv "vitelity_export.csv" --sheet "Vitelity Data"

    # Pull from API and refresh (when API is configured)
    billing pull-and-refresh "Master_Billing.xlsx" --source vitelity --period 2024-01
"""

import csv
from datetime import date, datetime
from pathlib import Path
from typing import Optional

import typer
from rich.console import Console
from rich.table import Table
from rich.panel import Panel
from rich.progress import Progress, SpinnerColumn, TextColumn

# Import our modules
from .excel_automator import (
    ExcelAutomator,
    automate_billing_refresh,
    automate_multi_source_refresh,
)

app = typer.Typer(
    name="billing",
    help="Simple billing automation - paste data into Excel, refresh pivots",
    add_completion=False,
)
console = Console()


@app.command()
def inspect(
    excel_path: Path = typer.Argument(..., help="Path to the master Excel spreadsheet"),
):
    """
    Inspect the Excel spreadsheet to see its structure.

    Shows all sheets and pivot tables so you know where to paste data.
    """
    if not excel_path.exists():
        console.print(f"[red]Error:[/red] File not found: {excel_path}")
        raise typer.Exit(1)

    console.print(f"\n[bold]Inspecting:[/bold] {excel_path.name}\n")

    with console.status("Opening Excel..."):
        try:
            automator = ExcelAutomator(excel_path, visible=False)
            automator.open()

            # List sheets
            sheets = automator.list_sheets()
            console.print(f"[cyan]Found {len(sheets)} sheets:[/cyan]")

            sheets_table = Table(show_header=True)
            sheets_table.add_column("#", style="dim")
            sheets_table.add_column("Sheet Name", style="cyan")

            for i, sheet in enumerate(sheets, 1):
                sheets_table.add_row(str(i), sheet)

            console.print(sheets_table)

            # List pivot tables
            pivots = automator.list_pivot_tables()

            if pivots:
                console.print(f"\n[cyan]Found pivot tables in {len(pivots)} sheets:[/cyan]")

                pivot_table = Table(show_header=True)
                pivot_table.add_column("Sheet", style="cyan")
                pivot_table.add_column("Pivot Tables", style="green")

                for sheet_name, pt_names in pivots.items():
                    pivot_table.add_row(sheet_name, ", ".join(pt_names))

                console.print(pivot_table)
            else:
                console.print("\n[yellow]No pivot tables found[/yellow]")

            automator.close(save=False)

        except Exception as e:
            console.print(f"[red]Error opening Excel:[/red] {e}")
            console.print("\n[yellow]Make sure Excel is installed and the file is not open.[/yellow]")
            raise typer.Exit(1)

    console.print("\n[green]✓[/green] Inspection complete")


@app.command()
def refresh(
    excel_path: Path = typer.Argument(..., help="Path to the master Excel spreadsheet"),
    csv_file: Path = typer.Option(..., "--csv", "-c", help="CSV file with CDR data"),
    sheet: str = typer.Option(..., "--sheet", "-s", help="Sheet name to paste data into"),
    start_cell: str = typer.Option("A2", "--start", help="Cell to start pasting (default: A2)"),
    visible: bool = typer.Option(False, "--visible", "-v", help="Show Excel during processing"),
    no_backup: bool = typer.Option(False, "--no-backup", help="Skip creating backup"),
):
    """
    Import CSV data and refresh all pivot tables.

    This is the main command that replaces manual copy/paste work.

    Example:
        billing refresh Master.xlsx --csv vitelity.csv --sheet "Raw Data"
    """
    if not excel_path.exists():
        console.print(f"[red]Error:[/red] Excel file not found: {excel_path}")
        raise typer.Exit(1)

    if not csv_file.exists():
        console.print(f"[red]Error:[/red] CSV file not found: {csv_file}")
        raise typer.Exit(1)

    # Read CSV data
    console.print(f"\n[cyan]Reading CSV:[/cyan] {csv_file.name}")

    with open(csv_file, "r", encoding="utf-8-sig") as f:
        reader = csv.reader(f)
        headers = next(reader)  # First row is headers
        data = list(reader)

    console.print(f"  → {len(data):,} rows, {len(headers)} columns")

    # Show preview
    console.print(f"\n[cyan]Columns:[/cyan] {', '.join(headers[:8])}{'...' if len(headers) > 8 else ''}")

    if data:
        console.print(f"[cyan]First row:[/cyan] {data[0][:5]}...")

    # Confirm
    console.print(f"\n[bold]Will paste into:[/bold] {excel_path.name} → Sheet '{sheet}' starting at {start_cell}")

    if not no_backup:
        console.print("[dim]A backup will be created before modifying[/dim]")

    proceed = typer.confirm("\nProceed?", default=True)
    if not proceed:
        raise typer.Exit(0)

    # Do the automation
    with Progress(
        SpinnerColumn(),
        TextColumn("[progress.description]{task.description}"),
        console=console,
    ) as progress:
        progress.add_task("Processing...", total=None)

        result = automate_billing_refresh(
            excel_path=excel_path,
            cdr_data=data,
            data_sheet_name=sheet,
            start_cell=start_cell,
            headers=headers,
            visible=visible,
            backup=not no_backup,
        )

    # Show results
    if result.success:
        console.print(Panel(
            f"[green]✓ Success![/green]\n\n"
            f"• Rows pasted: {result.rows_pasted:,}\n"
            f"• Pivot tables refreshed: {result.pivot_tables_refreshed}\n"
            f"• Duration: {result.duration_seconds:.1f}s",
            title="Automation Complete",
        ))
    else:
        console.print(f"[red]✗ Error:[/red] {result.error}")
        raise typer.Exit(1)


@app.command()
def refresh_multi(
    excel_path: Path = typer.Argument(..., help="Path to the master Excel spreadsheet"),
    vitelity_csv: Optional[Path] = typer.Option(None, "--vitelity", help="Vitelity CSV file"),
    vitelity_sheet: str = typer.Option("Vitelity Data", "--vitelity-sheet", help="Sheet for Vitelity data"),
    skyswitch_csv: Optional[Path] = typer.Option(None, "--skyswitch", help="SkySwitch CSV file"),
    skyswitch_sheet: str = typer.Option("SkySwitch Data", "--skyswitch-sheet", help="Sheet for SkySwitch data"),
    visible: bool = typer.Option(False, "--visible", "-v", help="Show Excel during processing"),
    no_backup: bool = typer.Option(False, "--no-backup", help="Skip creating backup"),
):
    """
    Import data from multiple CSV files (Vitelity + SkySwitch) and refresh.

    Example:
        billing refresh-multi Master.xlsx \\
            --vitelity vitelity.csv --vitelity-sheet "Vitelity CDR" \\
            --skyswitch skyswitch.csv --skyswitch-sheet "SkySwitch CDR"
    """
    if not excel_path.exists():
        console.print(f"[red]Error:[/red] Excel file not found: {excel_path}")
        raise typer.Exit(1)

    if not vitelity_csv and not skyswitch_csv:
        console.print("[red]Error:[/red] Provide at least one CSV file (--vitelity or --skyswitch)")
        raise typer.Exit(1)

    data_sources = {}

    # Read Vitelity CSV
    if vitelity_csv:
        if not vitelity_csv.exists():
            console.print(f"[red]Error:[/red] Vitelity CSV not found: {vitelity_csv}")
            raise typer.Exit(1)

        with open(vitelity_csv, "r", encoding="utf-8-sig") as f:
            reader = csv.reader(f)
            next(reader)  # Skip headers
            data_sources[vitelity_sheet] = list(reader)

        console.print(f"[cyan]Vitelity:[/cyan] {len(data_sources[vitelity_sheet]):,} rows → '{vitelity_sheet}'")

    # Read SkySwitch CSV
    if skyswitch_csv:
        if not skyswitch_csv.exists():
            console.print(f"[red]Error:[/red] SkySwitch CSV not found: {skyswitch_csv}")
            raise typer.Exit(1)

        with open(skyswitch_csv, "r", encoding="utf-8-sig") as f:
            reader = csv.reader(f)
            next(reader)  # Skip headers
            data_sources[skyswitch_sheet] = list(reader)

        console.print(f"[cyan]SkySwitch:[/cyan] {len(data_sources[skyswitch_sheet]):,} rows → '{skyswitch_sheet}'")

    # Confirm
    proceed = typer.confirm("\nProceed with import and pivot refresh?", default=True)
    if not proceed:
        raise typer.Exit(0)

    # Do the automation
    with Progress(
        SpinnerColumn(),
        TextColumn("[progress.description]{task.description}"),
        console=console,
    ) as progress:
        progress.add_task("Processing...", total=None)

        result = automate_multi_source_refresh(
            excel_path=excel_path,
            data_sources=data_sources,
            visible=visible,
            backup=not no_backup,
        )

    # Show results
    if result.success:
        console.print(Panel(
            f"[green]✓ Success![/green]\n\n"
            f"• Sheets updated: {', '.join(result.sheets_updated)}\n"
            f"• Total rows pasted: {result.rows_pasted:,}\n"
            f"• Pivot tables refreshed: {result.pivot_tables_refreshed}\n"
            f"• Duration: {result.duration_seconds:.1f}s",
            title="Automation Complete",
        ))
    else:
        console.print(f"[red]✗ Error:[/red] {result.error}")
        raise typer.Exit(1)


@app.command()
def refresh_only(
    excel_path: Path = typer.Argument(..., help="Path to the master Excel spreadsheet"),
    visible: bool = typer.Option(False, "--visible", "-v", help="Show Excel during processing"),
):
    """
    Just refresh all pivot tables (no data import).

    Useful if you've already pasted data manually and just want to refresh.
    """
    if not excel_path.exists():
        console.print(f"[red]Error:[/red] File not found: {excel_path}")
        raise typer.Exit(1)

    console.print(f"\n[cyan]Refreshing pivots in:[/cyan] {excel_path.name}")

    with console.status("Opening Excel and refreshing..."):
        try:
            with ExcelAutomator(excel_path, visible=visible) as automator:
                count = automator.refresh_all_pivots()
                automator.recalculate()

            console.print(f"[green]✓[/green] Refreshed {count} pivot tables")

        except Exception as e:
            console.print(f"[red]Error:[/red] {e}")
            raise typer.Exit(1)


def main():
    """Entry point."""
    app()


if __name__ == "__main__":
    main()
