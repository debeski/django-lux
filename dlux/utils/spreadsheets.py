"""dlux.utils.spreadsheets — rows written to XLSX exports.

openpyxl stores any string that starts with ``=`` as a formula, and a spreadsheet
evaluates it when the file opens. Exported values come from records, activity
logs and request headers, so every string is written as a text cell.
"""


def append_text_safe_row(worksheet, values):
    """Append ``values`` as the next row, keeping every string a text cell."""
    from openpyxl.cell import Cell

    def text_safe(value):
        if not isinstance(value, (str, bytes)):
            return value
        cell = Cell(worksheet, row=1, column=1, value=value)
        if cell.data_type == 'f':
            cell.data_type = 's'
        return cell

    # Settled before the row is added: reading it back goes through the whole sheet each time.
    worksheet.append([text_safe(value) for value in values])
