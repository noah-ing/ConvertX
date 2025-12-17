"""
Excel Automator using xlwings

This module works WITH the existing 32-tab master spreadsheet:
1. Opens the existing file (preserves all formulas, pivots, formatting)
2. Pastes new CDR data into the appropriate tabs
3. Refreshes all pivot tables
4. Saves the file

NO formulas are recreated - we trust his 30 years of Excel logic.
"""

import xlwings as xw
from pathlib import Path
from typing import Optional, Union
from dataclasses import dataclass
from datetime import datetime
import time


@dataclass
class RefreshResult:
    """Result of a spreadsheet refresh operation."""

    file_path: str
    sheets_updated: list[str]
    pivot_tables_refreshed: int
    rows_pasted: int
    duration_seconds: float
    success: bool
    error: Optional[str] = None


class ExcelAutomator:
    """
    Automates the existing Excel spreadsheet using xlwings.

    This is the SAFE approach:
    - Opens HIS existing spreadsheet
    - Pastes data where he normally would
    - Refreshes pivots like he normally would
    - Saves - everything else stays exactly the same

    Requirements:
    - Windows or Mac with Excel installed
    - xlwings: pip install xlwings
    """

    def __init__(self, excel_path: Union[str, Path], visible: bool = False):
        """
        Initialize the automator.

        Args:
            excel_path: Path to the master Excel spreadsheet
            visible: Whether to show Excel during automation (useful for debugging)
        """
        self.excel_path = Path(excel_path)
        self.visible = visible
        self.wb: Optional[xw.Book] = None
        self.app: Optional[xw.App] = None

    def __enter__(self):
        """Open the workbook."""
        self.open()
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        """Close the workbook."""
        self.close(save=exc_type is None)  # Save only if no error

    def open(self):
        """
        Open the Excel file.

        Uses xlwings to launch Excel and open the workbook.
        """
        if not self.excel_path.exists():
            raise FileNotFoundError(f"Excel file not found: {self.excel_path}")

        # Start Excel app
        self.app = xw.App(visible=self.visible)
        self.app.display_alerts = False  # Suppress prompts
        self.app.screen_updating = self.visible  # Faster if not visible

        # Open workbook
        self.wb = self.app.books.open(str(self.excel_path))

    def close(self, save: bool = True):
        """
        Close the workbook and Excel app.

        Args:
            save: Whether to save before closing
        """
        if self.wb is not None:
            if save:
                self.wb.save()
            self.wb.close()
            self.wb = None

        if self.app is not None:
            self.app.quit()
            self.app = None

    def list_sheets(self) -> list[str]:
        """Get list of all sheet names in the workbook."""
        if self.wb is None:
            raise RuntimeError("Workbook not open")
        return [sheet.name for sheet in self.wb.sheets]

    def list_pivot_tables(self) -> dict[str, list[str]]:
        """
        Get all pivot tables in the workbook.

        Returns:
            Dict mapping sheet name to list of pivot table names
        """
        if self.wb is None:
            raise RuntimeError("Workbook not open")

        pivots = {}
        for sheet in self.wb.sheets:
            try:
                pt_names = [pt.Name for pt in sheet.api.PivotTables()]
                if pt_names:
                    pivots[sheet.name] = pt_names
            except Exception:
                # Sheet might not support pivot tables
                pass
        return pivots

    def paste_data(
        self,
        sheet_name: str,
        data: list[list],
        start_cell: str = "A2",
        clear_existing: bool = True,
        headers: Optional[list[str]] = None,
    ) -> int:
        """
        Paste data into a specific sheet.

        This is where we put the CDR data - exactly where he would paste it manually.

        Args:
            sheet_name: Name of the sheet to paste into
            data: 2D list of data (rows of columns)
            start_cell: Cell to start pasting from (e.g., "A2" to preserve headers)
            clear_existing: Whether to clear existing data first
            headers: Optional headers to paste in row 1

        Returns:
            Number of rows pasted
        """
        if self.wb is None:
            raise RuntimeError("Workbook not open")

        sheet = self.wb.sheets[sheet_name]

        if clear_existing:
            # Clear existing data below headers
            # Find the used range and clear it
            used = sheet.used_range
            if used is not None:
                # Keep header row, clear the rest
                start_row = int(start_cell[1:])  # e.g., "A2" -> 2
                if used.last_cell.row >= start_row:
                    clear_range = sheet.range(
                        f"A{start_row}:{used.last_cell.address.replace('$', '')}"
                    )
                    clear_range.clear_contents()

        # Paste headers if provided
        if headers:
            sheet.range("A1").value = headers

        # Paste the data
        if data:
            sheet.range(start_cell).value = data

        return len(data)

    def refresh_all_pivots(self) -> int:
        """
        Refresh ALL pivot tables in the workbook.

        This is the key automation - after pasting data, refresh the pivots
        so all the calculations update automatically.

        Returns:
            Number of pivot tables refreshed
        """
        if self.wb is None:
            raise RuntimeError("Workbook not open")

        count = 0
        for sheet in self.wb.sheets:
            try:
                for pt in sheet.api.PivotTables():
                    pt.RefreshTable()
                    count += 1
            except Exception:
                # Sheet might not have pivot tables
                pass

        return count

    def refresh_pivot(self, sheet_name: str, pivot_name: str) -> bool:
        """
        Refresh a specific pivot table.

        Args:
            sheet_name: Name of the sheet containing the pivot
            pivot_name: Name of the pivot table

        Returns:
            True if successful
        """
        if self.wb is None:
            raise RuntimeError("Workbook not open")

        try:
            sheet = self.wb.sheets[sheet_name]
            pt = sheet.api.PivotTables(pivot_name)
            pt.RefreshTable()
            return True
        except Exception as e:
            print(f"Error refreshing pivot {pivot_name}: {e}")
            return False

    def refresh_all_data_connections(self):
        """
        Refresh all data connections in the workbook.

        Useful if the spreadsheet has external data connections.
        """
        if self.wb is None:
            raise RuntimeError("Workbook not open")

        try:
            self.wb.api.RefreshAll()
        except Exception:
            pass  # Not all workbooks have connections

    def recalculate(self):
        """
        Force recalculation of all formulas.

        Usually not needed (Excel auto-calculates), but useful
        if calculation is set to manual.
        """
        if self.wb is None:
            raise RuntimeError("Workbook not open")

        self.app.api.Calculate()

    def save(self):
        """Save the workbook."""
        if self.wb is not None:
            self.wb.save()

    def save_as(self, new_path: Union[str, Path]):
        """
        Save the workbook to a new location.

        Useful for creating a backup before modifications.
        """
        if self.wb is not None:
            self.wb.save(str(new_path))


def automate_billing_refresh(
    excel_path: Union[str, Path],
    cdr_data: list[list],
    data_sheet_name: str = "Raw Data",
    start_cell: str = "A2",
    headers: Optional[list[str]] = None,
    visible: bool = False,
    backup: bool = True,
) -> RefreshResult:
    """
    Main automation function - paste data and refresh pivots.

    This is the one-liner that replaces hours of manual work:

    ```python
    result = automate_billing_refresh(
        excel_path="Master_Billing.xlsx",
        cdr_data=cdr_records,
        data_sheet_name="Vitelity Data",  # or whatever tab he pastes into
    )
    ```

    Args:
        excel_path: Path to the master spreadsheet
        cdr_data: The CDR data to paste (list of rows)
        data_sheet_name: Which sheet to paste the data into
        start_cell: Where to start pasting (default A2 to preserve headers)
        headers: Optional column headers
        visible: Show Excel during processing (for debugging)
        backup: Create a backup before modifying

    Returns:
        RefreshResult with details of what was done
    """
    start_time = time.time()
    excel_path = Path(excel_path)

    # Create backup if requested
    if backup:
        backup_path = excel_path.with_suffix(
            f".backup_{datetime.now().strftime('%Y%m%d_%H%M%S')}.xlsx"
        )
        import shutil
        shutil.copy(excel_path, backup_path)

    try:
        with ExcelAutomator(excel_path, visible=visible) as automator:
            # 1. Paste the data
            rows_pasted = automator.paste_data(
                sheet_name=data_sheet_name,
                data=cdr_data,
                start_cell=start_cell,
                clear_existing=True,
                headers=headers,
            )

            # 2. Refresh all pivot tables
            pivots_refreshed = automator.refresh_all_pivots()

            # 3. Recalculate formulas (just to be safe)
            automator.recalculate()

            # Success!
            duration = time.time() - start_time
            return RefreshResult(
                file_path=str(excel_path),
                sheets_updated=[data_sheet_name],
                pivot_tables_refreshed=pivots_refreshed,
                rows_pasted=rows_pasted,
                duration_seconds=duration,
                success=True,
            )

    except Exception as e:
        duration = time.time() - start_time
        return RefreshResult(
            file_path=str(excel_path),
            sheets_updated=[],
            pivot_tables_refreshed=0,
            rows_pasted=0,
            duration_seconds=duration,
            success=False,
            error=str(e),
        )


def automate_multi_source_refresh(
    excel_path: Union[str, Path],
    data_sources: dict[str, list[list]],
    visible: bool = False,
    backup: bool = True,
) -> RefreshResult:
    """
    Paste data from multiple sources (Vitelity + SkySwitch) into different tabs.

    Example:
    ```python
    result = automate_multi_source_refresh(
        excel_path="Master_Billing.xlsx",
        data_sources={
            "Vitelity CDR": vitelity_data,
            "SkySwitch CDR": skyswitch_data,
        }
    )
    ```

    Args:
        excel_path: Path to the master spreadsheet
        data_sources: Dict mapping sheet names to data
        visible: Show Excel during processing
        backup: Create a backup first

    Returns:
        RefreshResult
    """
    start_time = time.time()
    excel_path = Path(excel_path)

    if backup:
        backup_path = excel_path.with_suffix(
            f".backup_{datetime.now().strftime('%Y%m%d_%H%M%S')}.xlsx"
        )
        import shutil
        shutil.copy(excel_path, backup_path)

    try:
        with ExcelAutomator(excel_path, visible=visible) as automator:
            total_rows = 0
            sheets_updated = []

            # Paste each data source
            for sheet_name, data in data_sources.items():
                rows = automator.paste_data(
                    sheet_name=sheet_name,
                    data=data,
                    start_cell="A2",
                    clear_existing=True,
                )
                total_rows += rows
                sheets_updated.append(sheet_name)

            # Refresh all pivots once after all data is pasted
            pivots_refreshed = automator.refresh_all_pivots()
            automator.recalculate()

            duration = time.time() - start_time
            return RefreshResult(
                file_path=str(excel_path),
                sheets_updated=sheets_updated,
                pivot_tables_refreshed=pivots_refreshed,
                rows_pasted=total_rows,
                duration_seconds=duration,
                success=True,
            )

    except Exception as e:
        duration = time.time() - start_time
        return RefreshResult(
            file_path=str(excel_path),
            sheets_updated=[],
            pivot_tables_refreshed=0,
            rows_pasted=0,
            duration_seconds=duration,
            success=False,
            error=str(e),
        )
