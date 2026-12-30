/* Marks what a search found in the rows of a table (docs/search.md).
 *
 * The browser paints the marks over the text (CSS.highlights), so the markup of the page stays as it
 * is, and a screen reader says nothing of them. A browser without that shows none.
 *
 * [data-dlux-search-marks] on a table holds the patterns, with the spellings of dlux/utils/arabic.py. */
(function () {
    'use strict';

    if (!window.CSS?.highlights || !window.Highlight) return;

    const ROWS = '.dlux-table-body > tr:not(.dlux-search-group-row)';
    // The word that a record misses, and what is no text of the record.
    const OTHER = '.dlux-search-without, .dlux-row-deleted-badge, script, style, textarea, select, .dropdown-menu';
    // What has a fill of its own, maybe in the colour of the marks.
    const FILLED = '.badge, .btn';
    const marks = new window.Highlight();
    const marksOnFill = new window.Highlight();
    window.CSS.highlights.set('dlux-search', marks);
    window.CSS.highlights.set('dlux-search-filled', marksOnFill);

    function patternsOf(table) {
        try {
            return JSON.parse(table.dataset.dluxSearchMarks).map((pattern) => new RegExp(pattern, 'gi'));
        } catch (_error) {
            return [];
        }
    }

    /** Is `pattern` the word itself, or an Arabic word without its article? */
    function isWord(pattern, word) {
        return Array.from(word.matchAll(pattern)).some((match) => (
            match.index + match[0].length === word.length && (!match.index || /^[\u0600-\u06FF]/.test(word))));
    }

    function found(table, patterns) {
        const ranges = [];
        table.querySelectorAll(ROWS).forEach((row) => {
            // "without: 2022" beside a marked 2022, in a column that the search does not read, would contradict itself.
            const missing = row.querySelector('.dlux-search-without bdi')?.textContent;
            const held = missing ? patterns.filter((pattern) => !isWord(pattern, missing)) : patterns;
            row.querySelectorAll(':scope > td').forEach((cell) => markCell(cell, held, ranges));
        });
        return ranges;
    }

    function markCell(cell, patterns, ranges) {
        const texts = document.createTreeWalker(cell, NodeFilter.SHOW_TEXT,
            (text) => (text.data.trim() && !text.parentElement.closest(OTHER) ? NodeFilter.FILTER_ACCEPT : NodeFilter.FILTER_REJECT));
        while (texts.nextNode()) {
            const text = texts.currentNode;
            patterns.forEach((pattern) => {
                for (const match of text.data.matchAll(pattern)) {
                    ranges.push(new StaticRange({
                        startContainer: text, startOffset: match.index,
                        endContainer: text, endOffset: match.index + match[0].length,
                    }));
                }
            });
        }
    }

    window.DluxDom.component('[data-dlux-search-marks]', (table, scope) => {
        const patterns = patternsOf(table);
        let ranges = [];
        let frame = 0;

        function clear() {
            ranges.forEach((range) => marks.delete(range) || marksOnFill.delete(range));
            ranges = [];
        }

        function mark() {
            frame = 0;
            clear();
            ranges = found(table, patterns);
            ranges.forEach((range) => (range.startContainer.parentElement.closest(FILLED) ? marksOnFill : marks).add(range));
        }

        // Rows may be drawn again without the page.
        const changes = new MutationObserver(() => {
            if (!frame) frame = window.requestAnimationFrame(mark);
        });
        changes.observe(table, { childList: true, subtree: true, characterData: true });
        scope.signal.addEventListener('abort', () => {
            changes.disconnect();
            window.cancelAnimationFrame(frame);
            clear();
        });
        mark();
    });
}());
