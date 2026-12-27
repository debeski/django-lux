# Ribbon

The band at the top of a list page with its title, tabs, filters and buttons.
Step 9 of [System Settings](../system-configuration.md).

![The Ribbon step of System Settings](../images/settings-ribbon.webp)

| Setting | Default | What it does |
|---|---|---|
| **Title in the ribbon** `ribbon_title` | on | The page title inside the band. Off, it stands above it. |
| **Ribbon style** `ribbon_style` | Accent | *Accent*: a bordered header with a coloured edge at each side. *Panel*: a soft raised panel. *Flat*: no panel, only a line. |
| **Ribbon layout** `ribbon_layout` | Default | *Default*: title and buttons in one row, filters below. *Stacked*: the buttons in a row of their own below the filters. *Compact*: everything in one row, without a title. |
| **Advanced filters** `ribbon_advanced_trigger` | Toggle button | *Toggle button* hides the further filters behind **Advanced** and remembers whether it was open. *Always open* shows them. *Hidden* offers only the main filters. |
| **Nested tabs** `ribbon_nesting` | Inline chain | How a second row of tabs attaches to the first. *Inline chain* continues the same row after a mark, *Nested rail* indents it behind a line, *Tier by weight* uses only the weight of the letters. A list with one row of tabs looks the same with all three. |

## The tab and button builder

One card for each page with a ribbon, stored in `ribbon_config`. **Show system items** adds DjangoLux's own pages.

- **Pre-defined strips** come from the project. Select a tab to rename it, change its icon, move or hide it. **Remove strip** takes the whole row off the page; **Restore** brings the original back. A strip marked *fixed in code* can be renamed and reordered, not removed.
- **Extra strips** are yours. **Add strip**, then:
  - **Split by**: the field whose values become the tabs, such as a status.
  - **Strip type**: how it relates to the row before it, *Within* the chosen tab, or *Across* all of them.
  - **Query key**: the word in the page's address. Only needed on a page that has no tabs yet.
  - **All (everything)**: a first tab that shows every record.
- **Buttons**: **Add button** puts a button of yours on the page. Give it a **Label**, an **Icon** and a **Destination**, a page or a form of the project. People see it only if they may open the destination. Buttons marked *Defined in code* belong to the project.

[Ribbon](../ribbon.md) explains the same for developers.
