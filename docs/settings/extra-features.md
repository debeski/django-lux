# Extra Features

Optional parts, each with a switch. What this server cannot run is greyed out and says why.
Step 20 of [System Settings](../system-configuration.md).

![The Extra Features step of System Settings](../images/settings-extra-features.webp)

## Entry clipboard

| Setting | Default | What it does |
|---|---|---|
| **Enable entry clipboard** `entry_clipboard_enabled` | off | A clipboard button in entry forms that keeps short texts for reuse. See [Entry Clipboard](../entry-clipboard.md). |

## ScanLink

| Setting | Default | What it does |
|---|---|---|
| **Enable ScanLink scanning** `scanlink_enabled` | off | Adds a **Scan** button to file fields. It needs the ScanLink program on each workstation; see [ScanLink](../scanlink.md). |
| **Other websites that may use ScanLink** `scanlink_sites` | empty | One address on each line, such as `https://crm.example.org`, without a path; up to 19. This site is always allowed. ScanLink asks the person once before it accepts them. |
| **Manage installers** | | Opens the window where you upload the ScanLink installer that workstations download and update from. |

## Weather

| Setting | Default | What it does |
|---|---|---|
| **Enable weather** `weather_enabled` | off | Shows the weather to signed-in people. See [Weather](../weather.md). |
| **OpenWeather API key** `weather_api_key` | empty | A key with access to Current Weather and Geocoding, needed to switch weather on. Stored encrypted; leave it empty to keep the stored one. |
| **Locations** `weather_locations` | none | Up to ten cities. Search for one, with a country code if you like (`Tripoli,LY`), and add it. Rename, reorder and remove them here. |
| **Default location** `weather_default_location` | the first one | The city shown first: select a chosen city and press **Set as default**. |
| **Temperature units** `weather_units` | Celsius | *Celsius* or *Fahrenheit*. |
| **Display** `weather_display` | Icon + temperature | *Icon only*, *Temperature only*, *Icon + temperature* or *Full*. |
| **Placement** `weather_placement` | Titlebar | *Titlebar*, *User hub*, *Floating* over the page, or *Project embeds only*: just where the project puts it. |
| **Floating corner** `weather_corner` | Bottom end | Where the floating bubble starts: *Bottom end*, *Bottom start*, *Top end* or *Top start*. People can drag it. Greyed out unless the placement is *Floating*. |

## OCR text extraction

Reads the text of scanned documents. See [OCR](../ocr.md).

| Setting | Default | What it does |
|---|---|---|
| **Enable OCR** `ocr_enabled` | off | The main switch. A change also starts or stops the `ocr` service. |
| **Current password** `ocr_current_password` | | Your own password, asked in a small window when you save a change of the switch above, unless you typed it in the last ten minutes. |
| **Open the Operations panel** | | Opens the window that lists the `ocr` service with the other services. |
| **Read new and replaced files automatically** `ocr_auto_on_save` | on | Reads a file after it is saved. Off, a file is read by **Run OCR**, or by the background reading below if that is on. |
| **Include extracted text in search** `ocr_search` | on | Global search finds words inside documents. |
| **Reading mode** `ocr_mode` | Use the PDF text layer when sound, OCR the rest | Or *Always OCR every page*. |
| **Models included in automatic OCR** `ocr_automatic_models` | all | The kinds of documents read by themselves. The others can still be read by hand. |
| **Read older files in the background** `ocr_background_enabled` | off | Works through files that have no OCR result yet, such as those saved before OCR was on. |
| **Background scan interval (seconds)** `ocr_background_interval` | 300 | 60 to 86400 between two rounds. |
| **Files queued per background scan** `ocr_background_batch_size` | 5 | 1 to 100 for each round. |
| **Pause catch-up at this many active files** `ocr_background_queue_limit` | 10 | 1 to 1000. The background waits while so many files are in work. |
| **OCR service address** `ocr_service_url` | `http://ocr:8080` | An internal service name or an address in your own network. |
| **Time limit per file (seconds)** `ocr_timeout` | 900 | 30 to 7200. |
| **Largest file (MB)** `ocr_max_file_mb` | 64 | 1 to 512. Larger files are not read. |
| **CPU threads per file** `ocr_threads` | 2 | 1 to 16, up to what the service allows. |

## PDF tools

Shown when the project uses the [PDF toolkit](../pdf-toolkit.md) and registers its options.

| Setting | Default | What it does |
|---|---|---|
| **Enable page editing** `pdf_editing_enabled` | on | People who may change a document can reorder, rotate, add and remove its pages. |
| **Enable file history** `pdf_history_enabled` | on | Shows earlier versions of a file. They are kept either way. |
| **Maximum editable pages** `pdf_max_pages` | 500 | 1 to 5000 in one document. |
| **Maximum combined PDF size (MB)** `pdf_max_source_mb` | 100 | 1 to 500, for all the files joined in one edit, and for each file uploaded to a document field. |
