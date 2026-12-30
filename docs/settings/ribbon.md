# Ribbon

The band at the top of a list page with its title, tabs, filters and buttons.
Step 10 of [System Settings](../system-configuration.md).

![The Ribbon step of System Settings](../images/settings-ribbon.webp)

| Setting | Default | What it does |
|---|---|---|
| **Title in the ribbon** `ribbon_title` | on | The page title and its icon inside the band. Off, the page shows no title there. Greyed out while the layout is *Compact*, which never shows a title. |
| **Tools stay in view** `ribbon_sticky` | on | While a list scrolls, its search, filters and buttons [stay under the titlebar](../ribbon.md#while-the-page-scrolls), on phones and on wide screens. Title and tabs go with the page. On a low screen, such as a phone held sideways, nothing stays. |
| **Ribbon style** `ribbon_style` | Accent | *Accent*: a bordered header with a coloured edge at each side. *Panel*: a soft raised panel. *Flat*: no panel, only a line. |
| **Ribbon layout** `ribbon_layout` | Default | *Default*: title and buttons in one row, filters below. *Stacked*: the buttons in a row of their own below the filters. *Compact*: everything in one row, without a title. |
| **Advanced filters** `ribbon_advanced_trigger` | Toggle button | *Toggle button* hides the further filters behind **Advanced** and remembers whether it was open. *Always open* shows them. *Hidden* offers only the main filters. |
| **Nested tabs** `ribbon_nesting` | Inline chain | How a second row of tabs attaches to the first. *Inline chain* continues the same row after a mark, *Nested rail* indents it behind a line, *Tier by weight* uses only the weight of the letters. A list with one row of tabs looks the same with all three. |

## The tab and button builder

One card for each page with a ribbon, stored in `ribbon_config`. **Show system items** adds DjangoLux's own pages. Pages that list the same records share their tab changes and the changes to buttons from the code; the buttons you add, and the order of buttons, belong to one page.

- **Pre-defined strips** come from the project. Drag tabs into order, or move them with the arrow keys, Home and End; a finger holds a tab for a moment first. Select one to rename it or change its icon, and switch **Shown** off to hide it. **Remove strip** takes the whole row off the page; **Restore** brings the original back. On a card marked *fixed in code*, tabs can be renamed, given another icon and reordered, but not hidden or removed, and no strip can be added.
- **Extra strips** are yours. **Add strip**, then:
  - **Split by**: the field whose values become the tabs, such as a status. Changing it later clears the names, icons, order and hidden tabs of that strip.
  - **Strip type**: *Tabs*, an ordinary row of its own (chosen on a page without tabs); *Within* the chosen tab; or *Across* all of them.
  - **Query key**: the word in the page's address. Leave it empty to name it after the field.
  - Every strip you add starts with an **All** tab that shows every record.
  - **Remove strip** deletes an extra strip for good.
- **Buttons**: **Add button** puts a button of yours on the page. Give it a name in each language, an **Icon** and a **Destination**: a page, form or window of the project, or of DjangoLux while system items are shown. People see it only if they may open the destination. Buttons are put in order the same way as tabs; **Remove button** deletes one you added.
- Buttons marked *Defined in code* come from the project. They can be renamed, given another icon, reordered or removed, and **Restore** brings them back. One without a destination of its own stays fixed.

[Ribbon](../ribbon.md) explains the same for developers.
