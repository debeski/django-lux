(function () {
    'use strict';
    function start(form) {
        const list = form.querySelector('[data-personal-columns-list]');
        const field = form.querySelector('[data-personal-columns-value]');
        const defaults = JSON.parse(form.dataset.defaultOrder);
        const columns = new Map();
        const visibility = {show:form.dataset.show, hide:form.dataset.hide, keepOne:form.dataset.keepOne};
        const reset = document.querySelector('[data-personal-columns-reset]');
        const rows = () => Array.from(list.children);
        const shownCount = () => [...columns.values()].filter(column => column.visible).length;
        for (const placeholder of rows()) {
            const name = placeholder.dataset.columnName;
            const column = {label:placeholder.dataset.columnLabel, visible:placeholder.dataset.columnVisible === 'true'};
            const {cell, arrows, eye} = window.DluxColumnStrip.header({
                name, label:column.label, enabled:column.visible, previous:form.dataset.previous, next:form.dataset.next,
                visibility,
            });
            column.cell = cell;
            column.arrows = arrows;
            column.eye = eye;
            columns.set(name, column);
            cell.dataset.columnName = name;
            eye.addEventListener('click', () => {
                if (column.visible && shownCount() === 1) return;
                column.visible = !column.visible;
                commit();
            });
            placeholder.replaceWith(cell);
        }
        function paint() {
            rows().forEach((cell, index, all) => {
                const column = columns.get(cell.dataset.columnName);
                cell.classList.toggle('is-removed', !column.visible);
                window.DluxColumnStrip.setVisibility(column.eye, column.visible, visibility, column.label,
                    column.visible && shownCount() === 1);
                column.arrows[0].disabled = index === 0;
                column.arrows[1].disabled = index === all.length - 1;
            });
            if (reset) reset.disabled = shownCount() === columns.size && JSON.stringify(rows().map(row => row.dataset.columnName)) === JSON.stringify(defaults);
        }
        function commit() {
            field.value = JSON.stringify({order:rows().map(row => row.dataset.columnName),
                hidden:rows().filter(row => !columns.get(row.dataset.columnName).visible).map(row => row.dataset.columnName).sort()});
            field.dispatchEvent(new Event('input', {bubbles:true}));
            paint();
        }
        reset?.addEventListener('click', () => {
            defaults.forEach(name => { const column = columns.get(name);column.visible = true;list.appendChild(column.cell); });
            commit();
        });
        paint();
        return window.DluxColumnStrip.sort(list, {onChange:commit});
    }
    function place(button) {
        if (button.dataset.placed) return;
        const table = button.closest('.dlux-table-shell');
        if (!table) return;
        const area = table.closest('.modal') || table.closest('main') || document;
        const ribbon = [...area.querySelectorAll('.dlux-ribbon-header')]
            .filter(node => node.compareDocumentPosition(table) & Node.DOCUMENT_POSITION_FOLLOWING).at(-1);
        button.dataset.placed = 'true';
        // Without a ribbon the button stays in the table's footer, where the template put it.
        if (!ribbon) return;
        let host = ribbon.querySelector('.dlux-ribbon-actions');
        if (!host) {
            host = document.createElement('div');host.className = 'dlux-ribbon-actions';ribbon.appendChild(host);
        }
        // A redrawn table brings a new button for the one placed before.
        const placed = [...host.querySelectorAll('[data-personal-columns-launch]')]
            .find(other => other.dataset.personalColumnsLaunch === button.dataset.personalColumnsLaunch);
        if (placed) placed.replaceWith(button);
        else host.appendChild(button);
        table.querySelector(':scope > [data-dlux-table-tools]')?.remove();
    }
    function boot(scope) {
        (scope || document).querySelectorAll('[data-personal-columns-launch]').forEach(place);
    }
    document.addEventListener('dlux:modal-content-loaded', event => boot(event.target));
    // Tables that arrive through other loaders (the groups manager, swapped list bodies) are placed too.
    window.DluxDom?.onAdded('[data-personal-columns-launch]', place);
    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', () => boot(document));
    else boot(document);
    window.DluxDom.component('[data-personal-columns]', start);
}());
