"""dlux.utils.list_workbook — an Excel file of one list, written row by row."""
import re
from io import BytesIO

import openpyxl
from openpyxl.utils import get_column_letter

from .spreadsheets import append_text_safe_row


def rows_sheet(title):
    """A workbook that writes each row as it comes, and its sheet: only the row at hand is in memory.

    Widths, hidden columns and the view of the sheet have to be set before the first row.
    """
    workbook = openpyxl.Workbook(write_only=True)
    return workbook, workbook.create_sheet(title)


def write_list(headings, rows, title, right_to_left=False):
    """The bytes of a workbook of one list: a heading that stays in view, then ``rows``, one after the other."""
    workbook, sheet = rows_sheet(re.sub(r"[\[\]:*?/\\']", ' ', str(title)).strip()[:31] or 'Excel')
    sheet.freeze_panes = 'A2'
    sheet.sheet_view.rightToLeft = right_to_left
    for number, heading in enumerate(headings, start=1):
        # Wide enough for a date with its time, which Excel shows as ##### where it does not fit.
        sheet.column_dimensions[get_column_letter(number)].width = max(20, min(len(heading) + 4, 60))
    append_text_safe_row(sheet, headings)
    for row in rows:
        append_text_safe_row(sheet, row)
    whole = BytesIO()
    workbook.save(whole)
    return whole.getvalue()
