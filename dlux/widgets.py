from django import forms
from django.forms import widgets
from django.forms.utils import flatatt
from django.utils.html import conditional_escape, format_html
from django.utils.safestring import mark_safe


class DluxFileInput(forms.ClearableFileInput):
    template_name = 'dlux/forms/file_input.html'

    def __init__(self, attrs=None, *, field_label='', show_scan=False, picture_edge=None):
        """``picture_edge`` shows the picture on the card, and lets the browser shrink a
        photo to that many pixels before it is sent (``0``: only show it). It cleans
        nothing by itself: ``dlux.forms.PictureField`` or ``apply_picture_field`` does."""
        self.field_label = field_label
        self.show_scan = show_scan
        widget_attrs = dict(attrs or {})
        if picture_edge is not None:
            widget_attrs['data-dlux-picture-edge'] = picture_edge
        existing_class = str(widget_attrs.get('class', '') or '').strip()
        widget_attrs['class'] = f"{existing_class} dlux-file-input".strip()
        super().__init__(attrs=widget_attrs)

    def get_context(self, name, value, attrs):
        context = super().get_context(name, value, attrs)
        data = context['widget']
        try:
            from .translations import get_strings
            strings = get_strings()
        except Exception:
            strings = {}
        data['field_label'] = self.field_label
        # Widgets render without context processors; the Scan button's messages
        # (helpers/scanlink/scan_messages.html) need the active language's table.
        context.setdefault('DLUX_STRINGS', strings)
        # A caller asking for a scan button only gets one where the deployment
        # has turned ScanLink on; otherwise the button is the thing that fires
        # the localhost probe.
        from .utils import scanlink_enabled
        data['show_scan'] = bool(self.show_scan and scanlink_enabled())
        def string(suffix, default):
            value = strings.get(f'file_field_{suffix}')
            return default if value is None else value

        data['empty_title'] = string('empty_title', 'No file selected')
        data['empty_meta'] = string('empty_meta', 'Drop a file here or use the actions.')
        data['current_meta'] = string('current_meta', 'Current file on this record.')
        data['selected_meta'] = string('selected_meta', 'Ready to save with this form.')
        data['too_large_template'] = string('too_large', 'File exceeds the maximum allowed size ({limit} MB).')
        data['preparing_text'] = string('preparing', 'The photo is being prepared. Try again in a moment.')
        data['open_action'] = string('open_action', 'Open file')
        data['upload_action'] = string('upload_action', 'Upload file')
        data['clear_action'] = string('clear_action', 'Clear file')
        if value and hasattr(value, 'url'):
            data['file_url'] = value.url
            from .middleware import get_current_user
            from .utils.file_names import name_beside_form
            data['display_name'] = name_beside_form(value, get_current_user()) or str(value)
            display_name = data['display_name'].lower()
            if display_name.endswith(('.png', '.jpg', '.jpeg', '.gif', '.webp', '.svg', '.ico')):
                data['icon_class'] = 'bi bi-file-earmark-image-fill'
            else:
                data['icon_class'] = 'bi bi-file-earmark-fill'
        else:
            data['file_url'] = ''
            data['display_name'] = ''
            data['icon_class'] = 'bi bi-file-earmark-arrow-up-fill'
        return context


class _DluxSelectorMixin:
    selector_variant = 'card'
    searchable = False
    search_placeholder = ''

    def __init__(
        self,
        attrs=None,
        choices=(),
        *,
        variant='card',
        option_meta=None,
        searchable=False,
        search_placeholder='',
        disabled_values=(),
    ):
        self.selector_variant = variant or 'card'
        self.disabled_values = {str(value) for value in (disabled_values or ())}
        self.option_meta = {
            str(key): dict(value or {})
            for key, value in (option_meta or {}).items()
        }
        self.searchable = bool(searchable)
        self.search_placeholder = str(search_placeholder or '').strip()
        super().__init__(attrs=attrs, choices=choices)

    def create_option(self, *args, **kwargs):
        option = super().create_option(*args, **kwargs)
        value = str(option.get('value'))
        option['meta'] = self.option_meta.get(value, {})
        if value in self.disabled_values:
            # `data-dlux-selector-locked` is what stops a dependent section from
            # re-enabling the option when its master toggle comes back on: a plain
            # Select kept its disabled <option> through that, a radio group would
            # not.
            option['attrs'] = {
                **(option.get('attrs') or {}),
                'disabled': True,
                'data-dlux-selector-locked': 'true',
            }
        return option

    def render(self, name, value, attrs=None, renderer=None):
        value = self.format_value(value)
        final_attrs = self.build_attrs(self.attrs, attrs)
        container_classes = [
            'dlux-choice-selector',
            f'dlux-choice-selector--{self.selector_variant}',
        ]
        extra_class = str(final_attrs.pop('class', '') or '').strip()
        if extra_class:
            filtered_classes = [
                css_class
                for css_class in extra_class.split()
                if css_class not in {'form-control', 'form-select'}
            ]
            if filtered_classes:
                container_classes.extend(filtered_classes)
        if self.searchable:
            container_classes.append('is-searchable')

        container_attrs = {
            'class': ' '.join(container_classes),
            'data-dlux-selector': 'true',
            'data-dlux-selector-variant': self.selector_variant,
        }
        if self.searchable:
            container_attrs['data-dlux-selector-searchable'] = 'true'
        if final_attrs.get('id'):
            container_attrs['id'] = final_attrs['id']

        output = [format_html('<div{}>', flatatt(container_attrs))]

        if self.searchable:
            placeholder = self.search_placeholder
            if not placeholder:
                try:
                    from .translations import get_strings
                    placeholder = get_strings().get('search_placeholder')
                except Exception:
                    placeholder = None
            output.append(
                format_html(
                    (
                        '<div class="dlux-choice-selector__search">'
                        '<input type="search" class="form-control glass-input" '
                        'placeholder="{}" data-dlux-selector-search>'
                        '</div>'
                    ),
                    placeholder or 'Search',
                )
            )

        output.append(mark_safe('<div class="dlux-choice-selector__options" data-dlux-selector-options>'))
        for group_name, group_options, _index in self.optgroups(name, value, final_attrs):
            if group_name:
                output.append(
                    format_html(
                        '<div class="dlux-choice-selector__group-label">{}</div>',
                        group_name,
                    )
                )
            for option in group_options:
                output.append(self._render_option(option))
        output.append(mark_safe('</div></div>'))
        return mark_safe(''.join(str(part) for part in output))

    def _render_option(self, option):
        if self.selector_variant == 'toggle':
            return self._render_toggle_option(option)

        option_attrs = dict(option.get('attrs') or {})
        option_attrs['class'] = 'dlux-choice-option__input'
        option_attrs['type'] = self.input_type
        option_attrs['name'] = option.get('name')
        option_attrs['value'] = option.get('value')

        meta = option.get('meta') or {}
        label = conditional_escape(option.get('label') or option.get('value') or '')
        description = conditional_escape(meta.get('description') or '')
        secondary = conditional_escape(meta.get('secondary') or '')
        search_text = ' '.join(
            part
            for part in [
                str(option.get('label') or ''),
                str(meta.get('description') or ''),
                str(meta.get('secondary') or ''),
                str(meta.get('search_text') or ''),
                str(option.get('value') or ''),
            ]
            if part
        ).strip()

        option_classes = [
            'dlux-choice-option',
            f'dlux-choice-option--{self.selector_variant}',
        ]
        if option_attrs.get('disabled'):
            option_classes.append('is-disabled')

        indicator = ''
        preview_class = str(meta.get('preview_class') or '').strip()
        if preview_class:
            indicator = format_html(
                '<span class="dlux-choice-option__swatch {}"></span>',
                preview_class,
            )
        elif meta.get('icon'):
            indicator = format_html(
                '<span class="dlux-choice-option__icon"><i class="bi {}"></i></span>',
                meta.get('icon'),
            )

        meta_lines = []
        if description:
            meta_lines.append(format_html('<span class="dlux-choice-option__meta">{}</span>', description))
        if secondary:
            meta_lines.append(format_html('<span class="dlux-choice-option__meta dlux-choice-option__meta--secondary">{}</span>', secondary))

        return format_html(
            (
                '<label class="{}" data-dlux-selector-option data-dlux-selector-text="{}">'
                '<input{}>'
                '<span class="dlux-choice-option__surface">{}'
                '<span class="dlux-choice-option__copy">'
                '<span class="dlux-choice-option__label">{}</span>{}'
                '</span>'
                '</span>'
                '</label>'
            ),
            ' '.join(option_classes),
            search_text,
            flatatt(option_attrs),
            mark_safe(str(indicator)),
            label,
            mark_safe(''.join(str(line) for line in meta_lines)),
        )

    def _render_toggle_option(self, option):
        option_attrs = dict(option.get('attrs') or {})
        option_attrs['class'] = 'dlux-choice-option__input'
        option_attrs['type'] = self.input_type
        option_attrs['name'] = option.get('name')
        option_attrs['value'] = option.get('value')

        meta = option.get('meta') or {}
        label_text = option.get('label') or option.get('value') or ''
        label = conditional_escape(label_text)
        description = conditional_escape(meta.get('description') or '')
        secondary = conditional_escape(meta.get('secondary') or '')
        surface_label = conditional_escape(meta.get('surface_label') or '')
        search_text = ' '.join(
            part
            for part in [
                str(label_text or ''),
                str(meta.get('description') or ''),
                str(meta.get('secondary') or ''),
                str(meta.get('search_text') or ''),
                str(option.get('value') or ''),
            ]
            if part
        ).strip()

        option_classes = [
            'dlux-choice-option',
            'dlux-choice-option--toggle',
        ]
        if option_attrs.get('disabled'):
            option_classes.append('is-disabled')

        surface_classes = [
            'lang-option',
            'dlux-choice-option__surface',
            'dlux-choice-option__surface--toggle',
        ]
        if option.get('selected'):
            surface_classes.append('lang-active')

        surface_bits = []
        if meta.get('icon'):
            surface_bits.append(
                format_html(
                    '<span class="dlux-choice-option__icon"><i class="bi {}"></i></span>',
                    meta.get('icon'),
                )
            )
        if surface_label:
            surface_bits.append(
                format_html(
                    '<span class="dlux-choice-toggle__surface-label">{}</span>',
                    surface_label,
                )
            )
        if not surface_bits:
            surface_bits.append(
                format_html(
                    '<span class="dlux-choice-toggle__surface-label">{}</span>',
                    label,
                )
            )

        caption_bits = [
            format_html('<span class="dlux-choice-toggle__caption-label">{}</span>', label),
        ]
        if description:
            caption_bits.append(
                format_html('<span class="dlux-choice-toggle__caption-meta">{}</span>', description)
            )
        if secondary:
            caption_bits.append(
                format_html('<span class="dlux-choice-toggle__caption-meta">{}</span>', secondary)
            )

        return format_html(
            (
                '<label class="{}" data-dlux-selector-option data-dlux-selector-text="{}">'
                '<input{}>'
                '<span class="dlux-choice-toggle">'
                '<span class="{}" data-dlux-selector-surface>'
                '<span class="dlux-choice-toggle__surface-content">{}</span>'
                '</span>'
                '<span class="dlux-choice-toggle__caption">{}</span>'
                '</span>'
                '</label>'
            ),
            ' '.join(option_classes),
            search_text,
            flatatt(option_attrs),
            ' '.join(surface_classes),
            mark_safe(''.join(str(bit) for bit in surface_bits)),
            mark_safe(''.join(str(bit) for bit in caption_bits)),
        )


class DluxMultiFileInput(DluxFileInput):
    """A file control that accepts a whole selection at once.

    Uploading a folder of images one modal round-trip at a time is the kind of
    chore a library screen exists to remove. Django needs both halves — the
    `multiple` attribute so the browser offers it, and
    `allow_multiple_selected` so `value_from_datadict` returns every file rather
    than the last one.
    """

    allow_multiple_selected = True

    def __init__(self, attrs=None, **kwargs):
        super().__init__(attrs={**(attrs or {}), 'multiple': True}, **kwargs)

    def value_from_datadict(self, data, files, name):
        if hasattr(files, 'getlist'):
            return files.getlist(name)
        single = files.get(name)
        return [single] if single else []


class DluxChoiceSelectorWidget(_DluxSelectorMixin, widgets.ChoiceWidget):
    input_type = 'radio'
    allow_multiple_selected = False
    use_fieldset = False


class DluxMultipleChoiceSelectorWidget(_DluxSelectorMixin, widgets.ChoiceWidget):
    input_type = 'checkbox'
    allow_multiple_selected = True
    use_fieldset = False


class DluxLookupInput(forms.Widget):
    """A search-and-add box for a ForeignKey: type a name, get the record.

    Renders everything the control needs — the visible name box, the hidden key
    that is actually posted, the rows to search, and the "did you mean" panel —
    so a project adds one field and touches no template.

    Two values ride alongside the key. `<name>__typed` carries what was actually
    typed, which is what the field resolves when no row was picked; `__confirm`
    carries the reader's answer to a near-match refusal. Both are the widget's
    business, so a form never declares them.
    """

    template_name = 'dlux/forms/lookup_input.html'

    def __init__(self, attrs=None, *, near_ratio=None, boilerplate_share=None,
                 placeholder=''):
        from .lookup import DEFAULT_BOILERPLATE_SHARE, DEFAULT_NEAR_RATIO

        self.near_ratio = DEFAULT_NEAR_RATIO if near_ratio is None else near_ratio
        self.boilerplate_share = (
            DEFAULT_BOILERPLATE_SHARE if boilerplate_share is None else boilerplate_share)
        self.placeholder = placeholder
        #: Set by the field while cleaning, and read back when the bound form
        #: re-renders: the record a refused name resembled, and the consent.
        self.near = None
        #: Whether this field may add a record; the consent box is pointless
        #: on a search-only field, and offering it there is a dead end.
        self.allow_create = False
        self.confirm = False
        self.typed = ''
        #: False when only a text was posted: "12" is then a name, not a key.
        self.picked = True
        self.rows = []
        super().__init__(attrs=attrs)

    def value_from_datadict(self, data, files, name):
        """The key if a row was picked, else whatever was typed.

        The field tells the two apart: a key is a key, and anything else is a
        name to resolve. Keeping both in one value is what lets this be a single
        field rather than a field and two companions a project has to declare.
        """
        # `str()` because a key is not always posted as text: tests and API
        # callers pass an int, and a raw dict is a perfectly ordinary way to
        # build this form.
        self.typed = str(data.get(name + '__typed') or '').strip()
        self.confirm = bool(data.get(name + '__confirm'))
        picked = str(data.get(name) or '').strip()
        if picked and not picked.isdigit():
            # The field's own name carrying a name rather than a key: what a
            # test or an API client posts, and it resolves the same way.
            self.typed = self.typed or picked
        self.picked = bool(picked)
        return picked or self.typed

    def get_context(self, name, value, attrs):
        context = super().get_context(name, value, attrs)
        widget = context['widget']
        widget['name'] = name
        widget['rows'] = self.rows
        widget['near'] = self.near
        widget['confirm'] = self.confirm
        widget['allow_create'] = self.allow_create
        widget['near_ratio'] = self.near_ratio
        widget['boilerplate_share'] = self.boilerplate_share
        widget['placeholder'] = self.placeholder
        widget['text_value'] = self.typed or self._label_for(value)
        widget['text_class'] = (
            str(self.attrs.get('class', '') or '') + ' form-control').strip()
        try:
            from .translations import get_strings
            strings = get_strings()
        except Exception:
            strings = {}
        widget['near_label'] = getattr(self.near, 'name', '') if self.near else ''
        widget['near_message'] = strings.get(
            'lookup_near_match', 'A very similar entry already exists.')
        widget['confirm_label'] = strings.get(
            'lookup_confirm_new', 'No, add it as a new entry')
        # The hidden key must not carry a name that failed to resolve, or a
        # re-render would post a value the field already rejected.
        if not str(value or '').isdigit():
            widget['value'] = ''
        # The full context, not the inner dict: returning `widget` makes every
        # `{{ widget.* }}` in the template resolve to nothing, silently.
        return context

    def _label_for(self, value):
        """The name of the record a bound key stands for, for the visible box."""
        if value in (None, ''):
            return ''
        for row in self.rows:
            if str(row.get('value')) == str(value):
                return row.get('label', '')
        return ''
