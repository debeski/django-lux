// Lightweight Markdown → HTML (no dependencies). Escapes the text first, so
// only the Markdown below becomes markup; links are limited to http(s).
function dluxMarkdown(text) {
    if (!text) return '';
    let html = text
        // Escape existing HTML, quotes included: link URLs land in an attribute
        .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
        .replace(/"/g, '&quot;').replace(/'/g, '&#39;')
        // Headings (must come before inline patterns)
        .replace(/^### (.+)$/gm, '<h3>$1</h3>')
        .replace(/^## (.+)$/gm, '<h2>$1</h2>')
        .replace(/^# (.+)$/gm, '<h1>$1</h1>')
        // Inline code (before bold/italic so asterisks inside code are safe)
        .replace(/`([^`]+)`/g, '<code>$1</code>')
        // Strikethrough ~~text~~
        .replace(/~~(.+?)~~/g, '<s>$1</s>')
        // Bold+italic: *** and ___
        .replace(/\*\*\*(.+?)\*\*\*/g, '<strong><em>$1</em></strong>')
        .replace(/___(.+?)___/g, '<strong><em>$1</em></strong>')
        // Bold: ** and __
        .replace(/\*\*(.+?)\*\*/g, '<strong>$1</strong>')
        .replace(/__(.+?)__/g, '<strong>$1</strong>')
        // Italic: * and _ (single; avoid matching inside words for _)
        .replace(/\*(.+?)\*/g, '<em>$1</em>')
        .replace(/(?<![a-zA-Z0-9])_([^_]+?)_(?![a-zA-Z0-9])/g, '<em>$1</em>')
        // Links [text](url)
        .replace(/\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)/g, '<a href="$2" target="_blank" rel="noopener noreferrer">$1</a>')
        // Unordered lists (- or * followed by a space)
        .replace(/^[*] (.+)$/gm, '<li>$1</li>')
        .replace(/^- (.+)$/gm, '<li>$1</li>')
        // Ordered lists
        .replace(/^\d+\. (.+)$/gm, '<li>$1</li>')
        // Wrap consecutive <li> blocks
        .replace(/(<li>.*<\/li>\n?)+/g, function(m) { return '<ul>' + m + '</ul>'; })
        // Horizontal rules (3+ dashes/asterisks on their own line)
        .replace(/^(\*{3,}|-{3,})$/gm, '<hr>')
        // Blank lines → paragraph break
        .replace(/\n\n+/g, '\n<p>\n')
        // Remaining newlines → line break
        .replace(/\n(?!<)/g, '<br>');
    return html;
}

window.dluxMarkdown = dluxMarkdown;

// Render every element that carries its Markdown in data-dlux-markdown.
document.addEventListener('DOMContentLoaded', function() {
    document.querySelectorAll('[data-dlux-markdown]').forEach(function(el) {
        const raw = el.getAttribute('data-dlux-markdown') || '';
        if (raw.trim()) {
            el.innerHTML = dluxMarkdown(raw);
        }
    });
});
