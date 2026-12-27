# Tables

How lists look and which columns they show.
Step 10 of [System Settings](../system-configuration.md).

![The Tables step of System Settings](../images/settings-tables.webp)

| Setting | Default | What it does |
|---|---|---|
| **Table accent edges** `table_accent_edges` | off | A line in the theme's colour around tables. |
| **Sticky table headers** `sticky_table_headers` | on | The header stays in view while a long table scrolls. |
| **Resizable table columns** `resizable_table_columns` | on | People drag the edge of a header to change a column's width. |
| **Zebra striping** `zebra_striping` | on | Every second row is slightly shaded. |
| **Show audit fields** `show_audit_fields` | off | Adds who created and changed a record, and when, to tables and detail views. Only people with the *view audit fields* permission see them. |
| **Show soft-deleted entries** `show_soft_deleted` | off | Lists deleted records that can still be brought back. Superusers only. |
| **Default Table Density** `default_table_density` | Balanced | *Dense*, *Balanced* or *Roomy* rows. Each person can change it in Options. |
| **Table row actions** `row_actions_style` | Context menu | How a row's menu opens. *Context menu*: right-click, or a long press on a phone. *Actions column*: a button with three dots at the end of the row. *Both*. |

## The column builder

One card for each table, stored in `tables_config`. **Show system items** adds DjangoLux's own tables. Drag the headers into order, or use the arrows. Select a header to change it:

- **Header text** in each language, and an **icon**.
- **Shown**: off removes the column, and so does **Remove column**. At least one column stays. A removed header stays in the strip, pale, to be selected and brought back.
- **Default sorting**: *Primary*, *Secondary* or *Use table default*, and the **Sort direction**, *Ascending* or *Descending*. At most two columns sort a table, and *Secondary* needs a primary one first. Greyed out for a column that is hidden or cannot be sorted.
- **Restore** brings back the column's own text, icon, visibility and sorting. Its place in the order stays.

Select a table's title for the whole table: **Use table defaults** forgets every change, the order included, and **Allow personal column layouts** (on by default) lets people arrange the columns for themselves within your limits.

The eye beside **Tables** shows the settings on a sample list. [Table Columns](../table-columns.md) has the details.
