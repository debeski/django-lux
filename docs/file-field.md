# The File Field

One card for every file a form takes: it shows the file the record holds, takes another one by
click, by dropping it or from the camera, and has a button for each thing one can do with it.

| It is on | How it gets there |
| --- | --- |
| A form of a project | `DluxFileInput` from `dlux.widgets`, placed with `build_file_field('attachment')` |
| A photo or picture | [Picture fields](ui-integration.md#picture-fields): the picture stands on the card |
| A document | [Document files](document-files.md): a registered field gets the card with Scan in every window |
| An image or font from the library | [Managed assets](managed-assets.md), placed with `build_asset_field()` |

## What is on the card

- **Label.** `field_label` of the widget. A form that writes the label above the card
  (`<label>` directly before the `<div>` with the field) does not show it again on the card.
- **File.** Its picture or an icon for its kind, its name and a short note. The note says what may
  be chosen, that the file is ready to be saved, or how a scan goes on.
- **Tools.** Open, library, upload, scan and clear, each where it has a use: a required field has no
  clear, and scan needs [ScanLink](scanlink.md).
- **What is wrong.** The reason a file is refused stands under the card.

## On a phone

Below 768px the card is a low line instead of a tall box: the picture or icon at the inline start,
label, file name and note beside it, the tools at the inline end. This is so in every form, window
and settings step, without a word from the project.

- Tools are drawn 36px, and a finger has 44 by 40px for each (40 by 40px in a narrow card), also in
  a theme that draws an edge around them and in High Contrast.
  Where they have no room beside the text they stand in a row under it. The width of the card
  decides, not that of the screen, so a field in half a row gets it right too.
- In a very narrow column the picture stands under the text.
- With the label above the card, the file name stands beside one or two tools. Three or more have
  the first line, and the file name has the whole width of the next.
- A long file name is cut on one line, always at its end: a Latin name in an Arabic page keeps its
  first letters too, and the other way round. A screen reader says all of it, and it is the `title` of
  the name. A note always shows whole.
- A picture is shown whole, so a logo is not cut, and it takes up to 8.5rem of the width. Only the
  photo of a profile fills a square.
- With Large Text the tools stand under the text sooner.

## Changing how it looks

A theme sets the tokens of the card (`--dlux-file-card-bg`, `--dlux-file-tool-bg` and so on, see
[Project Configuration](project-configuration.md)). On a phone the label has no background,
`--dlux-file-tag-line` (the width of its edge) and `--dlux-file-tag-shadow` are off there.

A project's stylesheet can say more about its own fields. The rules of the card are single classes,
also on a phone, so one class of the project in front is enough:

```css
.product-form .dlux-file-icon.has-picture > img { max-height: 6rem; }
```

On a phone a picture grows to that height as long as it is not wider than its 8.5rem. A box of your
own around the picture, without `has-picture`, may take 11rem with its margin, and never more than half
the card: with Large Text a cropped picture may lose its sides there.

The parts are `.dlux-file-field` (the whole field), `.dlux-file-card`, `.dlux-file-topbar` with
`.dlux-file-tag` and `.dlux-file-tools`, and `.dlux-file-body` with `.dlux-file-icon`,
`.dlux-file-name` and `.dlux-file-meta`. On a phone the card is a grid that these parts share, so
give a part of your own its place after the card rather than inside it.
