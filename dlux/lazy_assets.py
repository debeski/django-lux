"""Asset bundles that pages load on demand instead of on every page.

``dlux/base.html`` publishes these as ``#dlux-asset-bundles`` and
``dlux/base/js/lazy.js`` loads a bundle the first time it is needed: when markup
matching its ``selector`` is on the page or arrives in the dynamic modal, or when
code calls ``window.DluxAssets.load(name)``. Stylesheets load before scripts, and
scripts run in the order listed here. A bundle with ``css_before_theme`` puts its
stylesheets at ``<meta name="dlux-lazy-styles">``, ahead of the theme; the others
go at the end of ``<body>``, after it.

A bundle with ``markers`` is a tool of the page itself: when one of these texts is in
the body, ``dlux/base.html`` links the bundle's files as any other page asset
(:func:`page_tools`), and markup that arrives later brings them: the dynamic modal
waits for them, and with ``on_arrival`` every element matching the ``selector`` does.
A marker has to be a part of whatever the ``selector`` matches.

A bundle's ``module`` and ``worker`` are ES modules that its own loader imports
instead of ``DluxAssets``: ``dlux/pdf/js/pdfjs.js`` imports PDF.js from them.
"""

SETTINGS_SELECTOR = ', '.join((
    'form.dlux-system-setup-form',
    '.dlux-setup-builder',
    '[data-sidebar-builder]',
    '[data-navbar-builder]',
    '[data-dlux-icon-picker]',
    '[data-language-catalog-editor]',
    '[data-translation-matrix]',
    '[data-setup-font-picker]',
    '[data-language-fonts-editor]',
    '[data-ribbon-builder]',
    '[data-table-column-builder]',
    '[data-weather-settings]',
    '[data-ocr-settings]',
    'input[name="ribbon_layout"]',
    '[data-dlux-assets~="settings"]',
))

ASSET_BUNDLES = {
    # The System Settings editors: setup wizard steps, builders, inspector shell,
    # icon picker, and the Extra Features panels for weather and OCR.
    'settings': {
        'selector': SETTINGS_SELECTOR,
        'css_before_theme': True,
        'css': (
            'dlux/setup/css/main.css',
            'dlux/helpers/icon_picker/css/main.css',
            'dlux/helpers/inspector/css/main.css',
            'dlux/helpers/tree_builder/css/main.css',
            'dlux/auth/css/signin_settings.css',
        ),
        'js': (
            'dlux/helpers/icon_picker/js/main.js',
            'dlux/helpers/inspector/js/main.js',
            'dlux/helpers/inspector/js/fields.js',
            'dlux/helpers/tree_builder/js/main.js',
            'dlux/setup/js/dom.js',
            'dlux/setup/js/builder_model.js',
            'dlux/setup/js/state.js',
            'dlux/setup/js/appearance.js',
            'dlux/setup/js/security.js',
            'dlux/setup/js/email.js',
            'dlux/setup/js/builders.js',
            'dlux/setup/js/language.js',
            'dlux/setup/js/translations.js',
            'dlux/setup/js/shell.js',
            'dlux/setup/js/previews.js',
            'dlux/setup/js/sidebar_editor.js',
            'dlux/setup/js/navbar_editor.js',
            'dlux/setup/js/language_catalog.js',
            'dlux/setup/js/settings_file.js',
            'dlux/setup/js/navigation_options.js',
            'dlux/setup/js/bottom_bar.js',
            'dlux/setup/js/theme_picker_place.js',
            'dlux/setup/js/titlebar.js',
            'dlux/setup/js/notifications.js',
            'dlux/setup/js/main.js',
            'dlux/weather/js/settings.js',
            'dlux/auth/js/signin_settings.js',
            'dlux/ocr/js/settings.js',
            'dlux/ribbon/js/ribbon_settings.js',
            'dlux/ribbon/js/ribbon_builder.js',
            'dlux/table_columns/js/sorting.js',
            'dlux/table_columns/js/downloads.js',
            'dlux/table_columns/js/automatic_labels.js',
            'dlux/table_columns/js/second_labels.js',
            'dlux/table_columns/js/main.js',
            'dlux/setup/js/step_page.js',
        ),
    },
    # The guided tour, loaded when a tour button is clicked.
    'tutorial': {
        'css': ('dlux/tutorial/css/main.css',),
        'js': ('dlux/tutorial/js/driver.js', 'dlux/tutorial/js/main.js'),
    },
    # Date fields. `initDluxDatepickers()` asks for it when a field has no picker yet.
    'dates': {
        'selector': '.dlux-datepicker, .flatpickr',
        'markers': ('dlux-datepicker', 'flatpickr'),
        'css': ('vanillajs-datepicker/datepicker-bs5.min.css',),
        'js': ('vanillajs-datepicker/datepicker.min.js',),
    },
    # File fields and the picture picker (dlux/forms/assets_scripts.html).
    'uploads': {
        'selector': '[data-dlux-file-widget], [data-asset-picker], [data-managed-image-input]',
        'markers': ('data-dlux-file-widget', 'data-asset-picker', 'data-managed-image-input'),
        'on_arrival': True,
        'css': ('dlux/helpers/filefield/css/main.css', 'dlux/helpers/asset_picker/css/main.css'),
        'js': ('dlux/helpers/filefield/js/main.js', 'dlux/helpers/asset_picker/js/main.js'),
    },
    # The text of a field in the site's other languages (docs/second-labels.md).
    'second_label': {
        'selector': '[data-dlux-second-labels]',
        'markers': ('data-dlux-second-labels',),
        'on_arrival': True,
        'css': ('dlux/helpers/second_label/css/main.css',),
        'js': ('dlux/helpers/second_label/js/main.js',),
    },
    # Search-and-select fields.
    'lookup': {
        'selector': '[data-dlux-lookup]',
        'markers': ('data-dlux-lookup',),
        'on_arrival': True,
        'js': ('dlux/lookup/js/lookup.js',),
    },
    # The menu of a table row, by right click, long press or its button.
    'row_menu': {
        'selector': '[data-dlux-context], [data-dlux-actions], .dlux-row-actions-trigger, .add-subsection-btn',
        'markers': ('data-dlux-context', 'data-dlux-actions', 'dlux-row-actions-trigger', 'add-subsection-btn'),
        'on_arrival': True,
        'css': ('dlux/helpers/context_menu/css/main.css',),
        'js': ('dlux/helpers/context_menu/js/main.js',),
    },
    # The words of a search, marked in the rows that it found.
    'search_marks': {
        'selector': '[data-dlux-search-marks]',
        'on_arrival': True,
        'js': ('dlux/tables/js/search_marks.js',),
    },
    # Lists put in order by hand. Not a tool of the page itself (no `markers`): a list can be
    # read before its handles work.
    'sortable': {
        'selector': '[data-dlux-sortable], [data-tree-builder], [data-ribbon-builder]',
        'on_arrival': True,
        'css': ('dlux/helpers/sortable/css/main.css',),
        'js': ('dlux/helpers/sortable/js/main.js',),
    },
    # Those whose new order waits for "Save order".
    'sortable_save': {
        'selector': '[data-dlux-sortable-save]',
        'on_arrival': True,
        'js': ('dlux/helpers/sortable/js/save_order.js',),
    },
    # PDF.js, imported by DluxPdfJs when the PDF viewer or page editor opens a file.
    'pdf': {
        'module': 'dlux/pdf/vendor/pdf.min.js',
        'worker': 'dlux/pdf/vendor/pdf.worker.min.js',
    },
}


def page_tools(html):
    """The names of the bundles whose markers are in ``html``, each mapped to ``True``."""
    return {
        name: True for name, bundle in ASSET_BUNDLES.items()
        if any(marker in html for marker in bundle.get('markers', ()))
    }


def asset_bundle_urls(static_url):
    """Return ``ASSET_BUNDLES`` with each path resolved through ``static_url``."""
    resolved = {}
    for name, bundle in ASSET_BUNDLES.items():
        entry = {
            'css': [static_url(path) for path in bundle.get('css', ())],
            'js': [static_url(path) for path in bundle.get('js', ())],
        }
        for key in ('module', 'worker'):
            if bundle.get(key):
                entry[key] = static_url(bundle[key])
        if bundle.get('selector'):
            entry['selector'] = bundle['selector']
        if bundle.get('markers'):
            entry['markers'] = list(bundle['markers'])
        for flag in ('css_before_theme', 'on_arrival'):
            if bundle.get(flag):
                entry[flag] = True
        resolved[name] = entry
    return resolved
