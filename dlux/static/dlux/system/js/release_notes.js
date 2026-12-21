/* The release notes window of the Options page (#dluxReleaseNotesModal).
 *
 * One window for every product the Updates card shows: DjangoLux (installed
 * and skipped releases), Composer (running and offered) and ScanLink (the notes
 * typed with an uploaded installer). Callers pass plain data; every text is set
 * with textContent, and each note keeps its own direction, because the notes
 * may be in another language than the page.
 */
(function () {
    'use strict';

    function isolated(text) {
        const bdi = document.createElement('bdi');
        bdi.textContent = text;
        return bdi;
    }

    function safeLink(url) {
        const value = String(url || '').trim();
        return /^https:\/\/github\.com\//.test(value) ? value : '';
    }

    /**
     * spec: { title, version, meta, summary, highlights, releaseUrl, generic, empty }
     * `generic` appends the card's "Bug fixes and improvements" line; `empty`
     * is shown when there is nothing else to show. Returns false without a window.
     */
    function open(spec) {
        const element = document.getElementById('dluxReleaseNotesModal');
        if (!element || !window.bootstrap) return false;
        const data = spec || {};
        const title = element.querySelector('[data-dlux-notes-title]');
        const meta = element.querySelector('[data-dlux-notes-meta]');
        const summary = element.querySelector('[data-dlux-notes-summary]');
        const highlights = element.querySelector('[data-dlux-notes-highlights]');
        const link = element.querySelector('[data-dlux-notes-link]');

        const version = String(data.version || '').replace(/^v/, '').trim();
        if (title) {
            title.replaceChildren(isolated(String(data.title || element.dataset.labelTitle || '').trim()));
            if (version) title.append(' — ', isolated('v' + version));
        }
        if (meta) {
            meta.textContent = String(data.meta || '').trim();
            meta.hidden = !meta.textContent;
        }
        const summaryText = String(data.summary || '').trim();
        if (summary) {
            summary.replaceChildren(isolated(summaryText));
            summary.hidden = !summaryText;
        }
        if (highlights) {
            highlights.textContent = '';
            const items = (Array.isArray(data.highlights) ? data.highlights : [])
                .map((item) => String(item || '').trim())
                .filter(Boolean);
            const list = document.createElement('ul');
            list.className = 'dlux-update-highlights mb-0';
            items.forEach((text) => {
                const li = document.createElement('li');
                li.appendChild(isolated(text));
                list.appendChild(li);
            });
            if (data.generic) {
                const generic = document.createElement('li');
                generic.className = 'text-muted';
                generic.textContent = element.dataset.labelGeneric || 'Bug fixes and improvements';
                list.appendChild(generic);
            }
            if (list.children.length) {
                highlights.appendChild(list);
            } else if (!summaryText) {
                const none = document.createElement('p');
                none.className = 'small text-muted mb-0';
                none.textContent = String(data.empty || element.dataset.labelEmpty || '');
                highlights.appendChild(none);
            }
        }
        if (link) {
            const url = safeLink(data.releaseUrl);
            link.hidden = !url;
            if (url) link.href = url; else link.removeAttribute('href');
        }
        const Modal = window.bootstrap.Modal;
        if (!element.__dluxNotesModal) {
            element.__dluxNotesModal = typeof Modal.getOrCreateInstance === 'function'
                ? Modal.getOrCreateInstance(element) : new Modal(element);
        }
        element.__dluxNotesModal.show();
        return true;
    }

    /** True when `notes` (summary, highlights, release_url) has anything to show. */
    function hasNotes(notes) {
        return Boolean(notes && typeof notes === 'object' && (
            String(notes.summary || '').trim()
            || (Array.isArray(notes.highlights) && notes.highlights.some((item) => String(item || '').trim()))
            || safeLink(notes.release_url)
        ));
    }

    window.DluxReleaseNotes = { open, hasNotes };
}());
