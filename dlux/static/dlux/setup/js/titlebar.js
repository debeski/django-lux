/* Setup wizard: the titlebar's options and the order of its buttons. */
(function (root) {
    'use strict';

    const {
        dependentReason,
        getNamedField,
        getNamedFieldValue,
        setDependentFieldEnabled,
        t
    } = root.DluxSetupDom;
    const {
        persistSetupFormState,
        setNamedFieldReadonly,
        syncTitlebarActionsBuilderVisibility
    } = root.DluxSetup;
    const {
        TITLEBAR_ACTIONS_DEFAULT_ORDER,
        applySystemSettingsPreview,
        normalizeTitlebarActionsOrder,
        readTitlebarActionsOrder
    } = root.DluxSetupPreview;

    function writeTitlebarActionsOrder(form, order) {
        const field = getNamedField(form, 'titlebar_actions_order');
        if (!field) {
            return;
        }
        field.value = JSON.stringify(normalizeTitlebarActionsOrder(order));
        field.dispatchEvent(new Event('change', { bubbles: true }));
    }

    const isHidden = (item) => item.classList.contains('d-none');

    /** The first shown entry cannot go up, the last one cannot go down. */
    function syncTitlebarActionsArrows(form) {
        form.querySelectorAll('[data-titlebar-actions-order-list]').forEach((list) => {
            const shown = Array.from(list.children).filter((item) => !isHidden(item));
            shown.forEach((item, index) => {
                item.querySelector('[data-titlebar-action-move="-1"]').disabled = index === 0;
                item.querySelector('[data-titlebar-action-move="1"]').disabled = index === shown.length - 1;
            });
        });
    }

    function renderTitlebarActionsOrderBuilder(builder, form) {
        const items = builder.querySelectorAll('[data-titlebar-action-order-item]');
        writeTitlebarActionsOrder(form, Array.from(items, (item) => item.getAttribute('data-action-key')));
        syncTitlebarActionsArrows(form);
    }

    function startTitlebarActionsOrder(builder, { signal }) {
        const form = builder.closest('form');
        const list = builder.querySelector('[data-titlebar-actions-order-list]');
        if (!list) {
            return;
        }

        const arrange = (order) => order.forEach((key) => {
            const item = list.querySelector(`[data-titlebar-action-order-item][data-action-key="${key}"]`);
            if (item) {
                list.appendChild(item);
            }
        });
        const changed = () => {
            renderTitlebarActionsOrderBuilder(builder, form);
            applySystemSettingsPreview(form);
            persistSetupFormState(form);
        };

        arrange(readTitlebarActionsOrder(form));

        builder.querySelector('[data-titlebar-actions-order-reset]').addEventListener('click', () => {
            arrange(TITLEBAR_ACTIONS_DEFAULT_ORDER);
            changed();
        }, { signal });

        // Until DluxSortable serves the up and down buttons, or when it cannot be loaded.
        const moveByArrow = (event) => {
            const button = event.target.closest('[data-titlebar-action-move]');
            if (!button) {
                return;
            }
            const item = button.closest('[data-titlebar-action-order-item]');
            const up = button.getAttribute('data-titlebar-action-move') === '-1';
            const shown = Array.from(list.children).filter((entry) => !isHidden(entry));
            const neighbour = shown[shown.indexOf(item) + (up ? -1 : 1)];
            if (!neighbour) {
                return;
            }
            neighbour[up ? 'before' : 'after'](item);
            changed();
            (button.disabled ? item.querySelector('[data-titlebar-action-move]:not(:disabled)') : button).focus();
        };
        list.addEventListener('click', moveByArrow, { signal });

        root.DluxAssets.load('sortable').then(() => {
            if (signal.aborted) {
                return;
            }
            list.removeEventListener('click', moveByArrow);
            const sortable = root.DluxSortable.create(list, {
                items: '[data-titlebar-action-order-item]',
                handle: '[data-titlebar-action-order-handle]',
                key: 'data-action-key',
                labels: { item: (item) => item.querySelector('.dlux-titlebar-action-order-label').textContent },
                onChange: changed,
            });
            signal.addEventListener('abort', sortable.destroy, { once: true });
        }).catch(() => {
            list.querySelectorAll('[data-titlebar-action-order-handle]').forEach((handle) => { handle.disabled = true; });
        });

        syncTitlebarActionsBuilderVisibility(form);
        renderTitlebarActionsOrderBuilder(builder, form);
    }

    function startTitlebarOptions(step, { signal }) {
        const form = step.closest('form');

        const showTitleToggle = getNamedField(form, 'titlebar_show_title');
        const accentEdgeToggle = getNamedField(form, 'titlebar_accent_edge');
        const showLogoToggle = getNamedField(form, 'titlebar_show_logo');
        const showHomeButtonToggle = getNamedField(form, 'titlebar_show_home_button');
        const showLanguageSwitcherToggle = getNamedField(form, 'titlebar_show_language_switcher');
        if (!showTitleToggle || !showLogoToggle || !showHomeButtonToggle) {
            return;
        }

        function syncTitlebarDependencies() {
            const logoTreatment = getNamedFieldValue(form, 'titlebar_logo_treatment') || 'none';
            const showLogo = showLogoToggle.checked;
            const showPlateShape = showLogo && logoTreatment === 'plate';
            const titlebarUserHubStyle = getNamedFieldValue(form, 'titlebar_user_hub_style') || 'dropdown';
            setNamedFieldReadonly(form, 'titlebar_title_align', !showTitleToggle.checked);
            setNamedFieldReadonly(form, 'titlebar_title_size', !showTitleToggle.checked);
            setNamedFieldReadonly(form, 'titlebar_logo_treatment', !showLogo);
            setNamedFieldReadonly(form, 'titlebar_logo_treatment_shape', !showPlateShape);
            const logoReason = dependentReason(showLogoToggle);
            form.querySelectorAll('.dlux-titlebar-logo-dependent').forEach((node) => {
                setDependentFieldEnabled(node, showLogo, logoReason);
            });
            form.querySelectorAll('.dlux-titlebar-logo-plate-dependent').forEach((node) => {
                node.classList.toggle('d-none', !showPlateShape);
                node.setAttribute('aria-hidden', showPlateShape ? 'false' : 'true');
            });
            setNamedFieldReadonly(form, 'titlebar_home_shape', !showHomeButtonToggle.checked);
            setNamedFieldReadonly(form, 'titlebar_actions_order', titlebarUserHubStyle !== 'titlebar_actions');
            // Grouping the actions behind a caret is a Titlebar Actions choice.
            // The Dropdown layout keeps its shortcuts in the hub card and has
            // only the shared few on the bar, so there is nothing to group —
            // narrow screens group those regardless, without asking.
            const titlebarActions = titlebarUserHubStyle === 'titlebar_actions';
            form.querySelectorAll('.dlux-titlebar-actions-layout-dependent').forEach((node) => {
                setDependentFieldEnabled(
                    node,
                    titlebarActions,
                    t('help_sys_titlebar_actions_layout_requires_titlebar_actions',
                      'Available when the titlebar and user hub style is Titlebar Actions.')
                );
            });
            syncTitlebarActionsBuilderVisibility(form);
            syncTitlebarActionsArrows(form);
            applySystemSettingsPreview(form);
        }

        showTitleToggle.addEventListener('change', syncTitlebarDependencies, { signal });
        if (accentEdgeToggle) {
            accentEdgeToggle.addEventListener('change', syncTitlebarDependencies, { signal });
        }
        showLogoToggle.addEventListener('change', syncTitlebarDependencies, { signal });
        showHomeButtonToggle.addEventListener('change', syncTitlebarDependencies, { signal });
        if (showLanguageSwitcherToggle) {
            showLanguageSwitcherToggle.addEventListener('change', syncTitlebarDependencies, { signal });
        }
        form.querySelectorAll('[name="titlebar_logo_treatment"]').forEach((input) => {
            input.addEventListener('change', syncTitlebarDependencies, { signal });
        });
        form.querySelectorAll('[name="titlebar_user_hub_style"]').forEach((input) => {
            input.addEventListener('change', syncTitlebarDependencies, { signal });
        });
        syncTitlebarDependencies();
    }

    root.DluxDom.component('[data-titlebar-actions-order-builder]', startTitlebarActionsOrder);
    root.DluxDom.component('[data-dlux-setup-step="titlebar"]', startTitlebarOptions);
})(typeof window !== 'undefined' ? window : globalThis);
