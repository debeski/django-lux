// Measures a settings form as it is drawn and reports what is out of line.
//
// `auditSettings(page, root)` walks every visible settings panel under `root`
// and returns a list of problems (empty when the form is tidy):
//
//   half-empty    a line of a row that its settings do not fill
//   lone-switch   a switch alone on its line with more paired switches after it
//   mixed         a label-beside-control setting next to a label-above-control one
//   label-top     settings on one line whose labels start at different heights
//   control-line  settings on one line whose controls sit at different heights
//   control-size  fields on one line with boxes of different heights
//   edge          something that does not start or end at the edge of its column
//   gap           two neighbours too close together or too far apart
//   overflow      something wider than its panel
//   label-size    a label larger or smaller than the settings' own labels
//   repeated      a heading that only repeats the label under it
//   stitch        a setting without the stitched line above it, or a line under a title
//
// Every number is read from the rendered page: nothing here knows the layout.

export const GAP = { min: 12, max: 30 };

export async function auditSettings(page, root) {
  return page.evaluate(({ root, GAP }) => {
    const SETTING = '.dlux-settings-toggle-field, .dlux-email-toggle-field, [id^="div_id_"], .dlux-settings-section > :has(> .dlux-file-field), .dlux-settings-rows > * > :has(> .dlux-file-field)';
    // Editors with a layout of their own: measured as one block.
    const EDITOR = [
      '.dlux-setup-builder', '.dlux-navbar-builder', '.dlux-ribbon-builder', '.dlux-log-groups',
      '.dlux-titlebar-actions-order-builder', '.dlux-email-effective', '.dlux-translation-matrix',
      '.dlux-profile-onboarding-group', '.dlux-language-catalog', '.dlux-system-names-editor', '.alert',
      '.dlux-icon-picker-field', '[data-setup-theme-picker]', '[data-setup-font-picker]',
      '.dlux-language-fonts-editor',
    ].join(',');
    const TOLERANCE = 1.5;
    const problems = [];
    const visible = (el) => el.checkVisibility() && el.getBoundingClientRect().height > 0
      && el.getBoundingClientRect().width > 0;
    const clean = (el) => (el?.textContent || '').replace(/\s+/g, ' ').trim();
    const rtl = getComputedStyle(document.querySelector(root)).direction === 'rtl';
    const startOf = (box) => (rtl ? -box.right : box.left);
    const endOf = (box) => (rtl ? -box.left : box.right);
    const inner = (el) => {
      const box = el.getBoundingClientRect();
      const css = getComputedStyle(el);
      return {
        left: box.left + parseFloat(css.paddingLeft) + parseFloat(css.borderLeftWidth),
        right: box.right - parseFloat(css.paddingRight) - parseFloat(css.borderRightWidth),
        top: box.top, bottom: box.bottom,
      };
    };
    const union = (nodes) => {
      const boxes = nodes.filter(visible).map((node) => node.getBoundingClientRect());
      return {
        left: Math.min(...boxes.map((b) => b.left)), right: Math.max(...boxes.map((b) => b.right)),
        top: Math.min(...boxes.map((b) => b.top)), bottom: Math.max(...boxes.map((b) => b.bottom)),
      };
    };

    // What an element shows of itself: without the space it keeps around an unboxed body.
    const body = (el) => {
      const box = el.getBoundingClientRect();
      const css = getComputedStyle(el);
      if (parseFloat(css.borderTopWidth) > 0) return box;
      return {
        left: box.left, right: box.right,
        top: box.top + parseFloat(css.paddingTop), bottom: box.bottom - parseFloat(css.paddingBottom),
      };
    };
    // The stitches are the only background that repeats with `round`. Above the first line
    // they are cut off by the wrapper that starts there.
    const stitched = (el, panel) => {
      if (!getComputedStyle(el).backgroundRepeat.includes('round')) return false;
      for (let up = el; up && up !== panel; up = up.parentElement) {
        if (getComputedStyle(up).clipPath !== 'none'
          && Math.abs(up.getBoundingClientRect().top - el.getBoundingClientRect().top) < 1.5) return false;
      }
      return true;
    };

    function describe(el, panel) {
      if (el.matches('h1,h2,h3,h4,h5,h6,p')) return { el, kind: 'text', name: clean(el).slice(0, 40), ink: body(el) };
      if (!el.matches(SETTING) || el.matches(EDITOR)) {
        const label = [...el.querySelectorAll(':scope > label.form-label, :scope > * > label.form-label')].find(visible);
        return { el, kind: 'block', name: (clean(label || el) || el.className).slice(0, 40), ink: body(el), label };
      }
      const toggle = el.matches('.dlux-settings-toggle-field, .dlux-email-toggle-field');
      const label = el.querySelector('.dlux-settings-toggle-field__label, .dlux-email-toggle-field__label, label.form-label, legend, .dlux-file-field__label');
      let control = toggle
        ? el.querySelector('input[type="checkbox"]')
        : [...el.children].find((child) => visible(child) && child !== label
          && !child.matches('label, legend, .form-text, .invalid-feedback, p, small, .alert'));
      // A field with a button at its end wraps box, button and help in one div: measure the box.
      const group = !toggle && control && !control.matches('.input-group') && control.querySelector(':scope > .input-group');
      if (group) control = group;
      const parts = toggle
        ? [...el.querySelectorAll('.dlux-settings-toggle-field__content, .dlux-email-toggle-field__row, .dlux-email-toggle-field__help'), control]
        : [...el.children];
      const ink = union(parts.filter(Boolean));
      const beside = Boolean(control && label && visible(label)
        && control.getBoundingClientRect().top < label.getBoundingClientRect().bottom - 2);
      const kind = el.querySelector('input[type="file"]') ? 'file' : toggle ? 'switch' : beside ? 'beside' : 'above';
      return { el, kind, name: clean(label).slice(0, 40) || el.id, ink, label, control, toggle };
    }

    function collect(el, panel, into) {
      for (const child of el.children) {
        if (!visible(child) || child.matches('input[type="hidden"], script, template, style')) continue;
        if (child.matches('h1,h2,h3,h4,h5,h6,p') || child.matches(SETTING) || child.matches(EDITOR)) into.push(describe(child, panel));
        else if (child.querySelector(`${SETTING}, h6, ${EDITOR}`)) collect(child, panel, into);
        else if (clean(child) || child.querySelector('input, button, select, textarea')) into.push(describe(child, panel));
      }
      return into;
    }

    const panels = [...document.querySelectorAll(`${root} .dlux-settings-section`)]
      .filter((panel) => visible(panel) && !panel.querySelector('.dlux-settings-section'));
    for (const panel of panels) {
      const title = clean(panel.querySelector('h6')) || '(untitled)';
      const add = (rule, where, detail = '') => problems.push(`${rule}: ${title} / ${where}${detail ? ` (${detail})` : ''}`);
      const box = inner(panel);
      const units = collect(panel, panel, []);

      for (const row of panel.querySelectorAll('.dlux-settings-rows')) {
        if (!visible(row)) continue;
        const rowBox = row.getBoundingClientRect();
        const filled = new Map();
        for (const cell of row.children) {
          if (!visible(cell)) continue;
          const at = Math.round(cell.getBoundingClientRect().top);
          filled.set(at, [...(filled.get(at) || []), cell]);
        }
        for (const cells of filled.values()) {
          const width = cells.reduce((sum, cell) => sum + cell.getBoundingClientRect().width, 0);
          if (rowBox.width - width > 2) add('half-empty', clean(cells.at(-1)).slice(0, 40), `${Math.round(rowBox.width - width)}px free`);
          for (const cell of cells) if (!clean(cell) && !cell.querySelector('input, select, textarea, button')) add('half-empty', 'empty cell');
        }
      }

      const lines = [];
      for (const unit of units) {
        const row = unit.el.closest('.row');
        let cell = unit.el;
        while (row && cell.parentElement && cell.parentElement !== row) cell = cell.parentElement;
        unit.cell = row && panel.contains(row) ? cell : null;
        unit.key = unit.cell ? Math.round(cell.getBoundingClientRect().top) : null;
        const last = lines.at(-1);
        const same = last && unit.cell && last[0].cell && last[0].cell !== unit.cell
          && last[0].cell.parentElement === unit.cell.parentElement && last[0].key === unit.key
          && !last.some((other) => other.cell === unit.cell);
        if (same) last.push(unit); else lines.push([unit]);
      }

      // Settings that open a group, under its title and lead text, have no line above them.
      let opening = true;
      for (const line of lines) {
        const [first] = line;
        const heading = /^H\d$/.test(first.el.tagName);
        for (const unit of line) {
          if (unit.kind === 'block' && parseFloat(getComputedStyle(unit.el).borderTopWidth) > 0) continue;
          if (unit.kind === 'text' && !heading && !opening && !stitched(unit.el, panel)) continue; // a note under its setting
          if (stitched(unit.el, panel) === opening) add('stitch', unit.name, opening ? 'under a title' : 'missing');
        }
        if (heading) opening = true;
        else if (first.kind === 'text') opening = opening || stitched(first.el, panel);
        else if (!first.el.matches('.alert')) opening = false;
      }

      lines.forEach((line, index) => {
        const next = lines[index + 1];
        const halfCell = (unit) => unit.cell && /(^|\s)col-(md|lg|xl)-(?!12)\d/.test(unit.cell.className);
        if (line.length === 1 && line[0].toggle && halfCell(line[0]) && next?.length > 1 && next.every((unit) => unit.toggle)) {
          add('lone-switch', line[0].name);
        }
        if (line.length > 1) {
          const [first, ...rest] = line;
          for (const other of rest) {
            const pair = `${first.name} | ${other.name}`;
            if (first.kind === 'block' || other.kind === 'block') continue;
            const stacked = (unit) => ['above', 'file'].includes(unit.kind);
            if (stacked(first) !== stacked(other)) { add('mixed', pair); continue; }
            if (first.label && other.label && visible(first.label) && visible(other.label)) {
              const a = first.label.getBoundingClientRect();
              const b = other.label.getBoundingClientRect();
              // A label on two lines beside one on a single line: both centred on their controls.
              const off = Math.min(Math.abs(a.top - b.top), stacked(first) ? Infinity : Math.abs((a.top + a.bottom) - (b.top + b.bottom)) / 2);
              if (off > TOLERANCE) add('label-top', pair, `${off.toFixed(1)}px`);
            }
            if (first.control && other.control) {
              const a = first.control.getBoundingClientRect();
              const b = other.control.getBoundingClientRect();
              const off = stacked(first) ? Math.abs(a.top - b.top) : Math.abs((a.top + a.bottom) - (b.top + b.bottom)) / 2;
              if (off > TOLERANCE) add('control-line', pair, `${off.toFixed(1)}px`);
              if (stacked(first) && Math.abs(a.height - b.height) > TOLERANCE) {
                add('control-size', pair, `${Math.round(a.height)}px and ${Math.round(b.height)}px`);
              }
            }
          }
        }
        for (const unit of line) {
          const column = unit.cell ? inner(unit.cell) : box;
          const reach = unit.el.parentElement === unit.cell || !unit.cell ? column : inner(unit.el.parentElement);
          const starts = [unit.label, ...unit.el.querySelectorAll(':scope > .form-text, :scope > * > .form-text')].filter((el) => el && visible(el));
          if (unit.kind === 'block' || unit.kind === 'text') starts.push(unit.el);
          for (const el of starts) {
            const own = unit.kind === 'file' && el === unit.label ? null : inner(el);
            if (!own) continue;
            const off = startOf(el === unit.el ? el.getBoundingClientRect() : own) - startOf(reach);
            if (Math.abs(off) > TOLERANCE && !unit.el.matches('.dlux-titlebar-actions-order-builder *')) add('edge', unit.name, `${el.className.split(' ')[0] || el.tagName} starts ${off.toFixed(1)}px in`);
          }
          if (unit.control) {
            const off = endOf(reach) - endOf(unit.control.getBoundingClientRect());
            if (Math.abs(off) > TOLERANCE) add('edge', unit.name, `control ends ${off.toFixed(1)}px in`);
          }
          if (unit.label && visible(unit.label) && unit.kind !== 'file') {
            const size = parseFloat(getComputedStyle(unit.label).fontSize);
            if (Math.abs(size - 16) > 0.5 && size !== parseFloat(getComputedStyle(document.documentElement).fontSize)) add('label-size', unit.name, `${size}px`);
          }
        }
        if (next) {
          const gap = Math.min(...next.map((unit) => unit.ink.top)) - Math.max(...line.map((unit) => unit.ink.bottom));
          const text = line[0].kind === 'text' || next[0].kind === 'text';
          const [min, max] = text ? [2, GAP.max] : [GAP.min, GAP.max];
          if (gap < min || gap > max) add('gap', `${line.at(-1).name} > ${next[0].name}`, `${gap.toFixed(0)}px`);
          const setting = lines.slice(index + 1).find((other) => other[0].kind !== 'text')?.[0];
          if (/^H\d$/.test(line[0].el.tagName) && setting?.label && clean(line[0].el).toLowerCase() === clean(setting.label).toLowerCase()) {
            add('repeated', line[0].name);
          }
        }
      });

      // Words beside a small switch or box are running text, never larger than a setting's label.
      for (const label of panel.querySelectorAll('.form-check-label')) {
        if (visible(label) && parseFloat(getComputedStyle(label).fontSize) > 16.5) {
          add('label-size', clean(label).slice(0, 40), `${getComputedStyle(label).fontSize}`);
        }
      }
      const clipped = (el) => {
        for (let up = el.parentElement; up && up !== panel; up = up.parentElement) {
          if (getComputedStyle(up).overflowX !== 'visible') return true;
        }
        return false;
      };
      const frame = panel.getBoundingClientRect();
      for (const el of panel.querySelectorAll('*')) {
        // A row's own box reaches past its settings by half a gutter; nothing is drawn there.
        if (!visible(el) || el.matches('.row, .visually-hidden, .visually-hidden *, option')) continue;
        const own = el.getBoundingClientRect();
        if ((own.right > frame.right + 1 || own.left < frame.left - 1) && !clipped(el)) {
          add('overflow', clean(el).slice(0, 40) || String(el.className).slice(0, 40), `${Math.round(Math.max(own.right - frame.right, frame.left - own.left))}px`);
          break;
        }
      }
    }
    return [...new Set(problems)];
  }, { root, GAP });
}
