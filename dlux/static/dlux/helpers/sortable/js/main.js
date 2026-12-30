/* DluxSortable: put the entries of a list in order, or move them between lists, with
 * the mouse, a pen, a finger or the keyboard.
 *
 *   const sortable = DluxSortable.create(list, {
 *       items: '.row', handle: '.grip', key: 'data-id', axis: 'y',
 *       onChange({ key, from, to, index, order, source }) { … },
 *   });
 *   sortable.move(key, index, toList); sortable.order(); sortable.refresh(); sortable.destroy();
 *
 * It moves the element and says so; the caller owns the data, and nothing is saved here.
 * Entries are known by their key, so the caller may draw the list again at any time, also
 * during a drag. Lists marked with `data-dlux-sortable` start and end by themselves and
 * report with the event `dlux:sorted`. The bundle `sortable` (dlux/lazy_assets.py) loads
 * the file. With `save: '/an/address/'` a new order waits for "Save order"
 * (save_order.js, the bundle `sortable_save`).
 * Contract: docs/ui-integration.md, "Sortable lists".
 */
(function (root) {
    'use strict';

    const middle = (from, to) => (from + to) / 2;
    const outside = (value, low, high) => Math.max(low - value, 0, value - high);

    /** Where a point falls among rectangles, and what a key asks for. No document needed. */
    const geometry = {
        /** Index of the rectangle nearest to the point, measured along the axis. */
        nearest(rects, point, axis) {
            let best = -1;
            let least = Infinity;
            rects.forEach((rect, index) => {
                const x = axis === 'y' ? 0 : outside(point.x, rect.left, rect.right);
                const y = axis === 'x' ? 0 : outside(point.y, rect.top, rect.bottom);
                const distance = x * x + y * y;
                if (distance < least) {
                    least = distance;
                    best = index;
                }
            });
            return best;
        },

        /** Whether entries follow one another downwards here: a list, or a grid entry as wide as its grid. */
        stacked(rect, axis, listWidth) {
            return axis === 'y' || (axis === 'grid' && rect.right - rect.left >= listWidth * 0.75);
        },

        /** Whether the point is in the half of the entry that is read first. */
        before(rect, point, stacked, rtl) {
            if (stacked) return point.y < middle(rect.top, rect.bottom);
            return (point.x < middle(rect.left, rect.right)) !== rtl;
        },

        /** `{ by: -1|1 }` one place, `{ end: -1|1 }` first or last, `{ list: -1|1 }` the list before or after. */
        step(key, axis, rtl) {
            const across = rtl ? -1 : 1;
            if (axis !== 'x' && key === 'ArrowUp') return { by: -1 };
            if (axis !== 'x' && key === 'ArrowDown') return { by: 1 };
            if (axis !== 'y' && key === 'ArrowLeft') return { by: -across };
            if (axis !== 'y' && key === 'ArrowRight') return { by: across };
            return { Home: { end: -1 }, End: { end: 1 }, PageUp: { list: -1 }, PageDown: { list: 1 } }[key] || null;
        },

        /** How hard the point pushes against the ends of a scroll box: -1 to 1, 0 in between. */
        push(value, low, high, edge) {
            const zone = Math.min(edge, (high - low) / 4);
            if (value < low + zone) return -Math.min((low + zone - value) / zone, 1);
            if (value > high - zone) return Math.min((value - high + zone) / zone, 1);
            return 0;
        },
    };

    if (typeof module !== 'undefined' && module.exports) module.exports = { geometry };
    if (!root.document || root.DluxSortable) return;

    const document = root.document;
    const THRESHOLD = 5;
    const HOLD = { delay: 400, slack: 10 };
    const OPEN_AFTER = 700;
    const SCROLL = { edge: 56, margin: 24, slowest: 2, fastest: 16 };
    const ITEM = 'data-dlux-sortable-item';
    const FIELDS = 'input, textarea, select, [contenteditable=""], [contenteditable="true"], [data-dlux-sortable-move]';
    const TEXTS = {
        sortable_moved: '{name}: position {position} of {total}',
        sortable_moved_list: '{name}: {list}, position {position} of {total}',
        sortable_cancelled: 'Not moved',
        sortable_hint: 'Drag it, or move it with the arrow keys, Home and End.',
        sortable_hint_lists: 'Drag it, or move it with the arrow keys, Home and End. Page Up and Page Down take it to another list.',
        cancel: 'Cancel',
        sortable_save: 'Save order',
        sortable_unsaved: 'The new order is not saved yet.',
        sortable_saved: 'Order saved.',
        sortable_put_back: 'The order is as it was.',
        sortable_not_saved: 'The order was not saved. Try again.',
        sortable_no_answer: 'The server did not answer, so the order may not be saved. Try again.',
        sortable_changed: 'Someone else saved another order meanwhile, so yours was not saved. Cancel shows theirs, Save order puts yours in its place.',
        sortable_signed_out: 'You are signed out, so the order was not saved. Sign in again in another tab, then save the order here.',
    };

    const lists = new Map();
    const hints = new Map();
    const givenTabIndex = new WeakSet();
    const givenDisabled = new WeakSet();
    let gesture = null;
    // The control that has the focus, by key: { me, key, step, at }. A redraw takes the element away.
    let focused = null;

    function text(key, values) {
        const template = (root.DLUX_STRINGS && root.DLUX_STRINGS[key]) || TEXTS[key];
        return fill(template, values);
    }

    function fill(template, values) {
        return template.replace(/\{(\w+)\}/g, (whole, key) => (values && key in values ? String(values[key]) : whole));
    }

    /* Lists and their entries */

    function listAround(node) {
        for (let at = node; at; at = at.parentElement) {
            if (lists.has(at)) return lists.get(at);
        }
        return null;
    }

    const itemsOf = (me) => Array.from(me.list.querySelectorAll(me.items))
        .filter((item) => listAround(item.parentElement) === me);
    const isShown = (element) => element.getClientRects().length > 0;
    const keyOf = (me, item) => (typeof me.key === 'function' ? me.key(item) : item.getAttribute(me.key));
    const find = (me, key) => itemsOf(me).find((item) => String(keyOf(me, item)) === String(key)) || null;
    const isRtl = (me) => root.getComputedStyle(me.list).direction === 'rtl';
    const isOff = (me, item) => me.unready || Boolean(typeof me.disabled === 'function' ? me.disabled(item) : me.disabled);

    function itemAround(me, node) {
        return listAround(node) === me ? itemsOf(me).find((item) => item.contains(node)) || null : null;
    }

    /** The lists that exchange entries with this one, itself among them. */
    function together(me) {
        if (!me.group) return [me];
        return Array.from(lists.values()).filter((other) => other === me || (other.group === me.group && other.list.isConnected));
    }

    function groupOf(me) {
        return together(me)
            .sort((a, b) => (a.list.compareDocumentPosition(b.list) & 4 ? -1 : 1));
    }

    function handleOf(me, item) {
        if (!me.handle) return item;
        return Array.from(item.querySelectorAll(me.handle)).find((handle) => listAround(handle) === me) || null;
    }

    function nameOf(me, item) {
        const name = (me.labels.item && me.labels.item(item)) || item.getAttribute('data-dlux-sortable-label') || item.getAttribute('aria-label') || item.textContent;
        return String(name).replace(/\s+/g, ' ').trim().slice(0, 80);
    }

    const listName = (me) => me.labels.list || me.list.getAttribute('aria-label') || '';

    /* Moving */

    function mayDrop(from, to, item, index) {
        if (item.contains(to.list) || isOff(from, item) || isOff(to, item) || (from === to && to.unordered)) return false;
        const asked = { item, key: keyOf(from, item), from: from.list, to: to.list, index };
        return Array.from(new Set([from.canDrop, to.canDrop])).every((ask) => !ask || ask(asked) !== false);
    }

    /** Whether a list has any place at all for the entry. */
    function takes(from, to, item) {
        if (to === from) return true;
        return Array.from({ length: itemsOf(to).length + 1 }, (_, index) => index).some((index) => mayDrop(from, to, item, index));
    }

    function insert(to, item, index) {
        const others = itemsOf(to).filter((other) => other !== item);
        const active = item.contains(document.activeElement) ? document.activeElement : null;
        if (others[index]) others[index].before(item);
        else if (others.length) others[others.length - 1].after(item);
        else to.list.append(item);
        if (active && document.activeElement !== active) active.focus({ preventScroll: true });
    }

    function transfer(from, to, item, index, source, step) {
        const fromIndex = itemsOf(from).indexOf(item);
        if ((from === to && fromIndex === index) || !mayDrop(from, to, item, index)) return false;
        const key = keyOf(from, item);
        const name = nameOf(from, item);
        const host = hostOf(to.list);
        insert(to, item, index);
        const entries = itemsOf(to);
        const shown = entries.filter(isShown);
        const place = {
            name,
            list: listName(to),
            position: (shown.includes(item) ? shown : entries).indexOf(item) + 1,
            total: shown.includes(item) ? shown.length : entries.length,
        };
        const byLists = place.list && groupOf(to).length > 1;
        const wording = byLists ? to.labels.movedList : to.labels.moved;
        const detail = {
            key, item, source,
            from: from.list, to: to.list, fromIndex, index: entries.indexOf(item),
            order: entries.map((entry) => keyOf(to, entry)),
            fromOrder: itemsOf(from).map((entry) => keyOf(from, entry)),
        };
        if (step !== undefined) focused = { me: to, key, step, at: Date.now() };
        if (to.saving) to.saving.moved(String(key), step || '');
        new Set([from.onChange, to.onChange]).forEach((report) => { if (report) report(detail); });
        // The caller may have drawn the list again, or started a new one on it.
        const now = lists.get(to.list) || to;
        if (step !== undefined) focusEntry(now, key, step, true);
        else restoreFocus(now);
        const message = wording ? fill(wording, place) : text(byLists ? 'sortable_moved_list' : 'sortable_moved', place);
        const note = now.saving && now.saving.note();
        say(host, note ? `${message}. ${note}` : message);
        return true;
    }

    /** One place forwards or back, or as far as it goes; past the places that `canDrop` refuses. */
    function shift(me, item, { by, end }, source, step) {
        const all = itemsOf(me);
        const others = all.filter((other) => other !== item);
        const line = isShown(item) ? all.filter(isShown) : all;
        const at = line.indexOf(item);
        const way = by || end;
        const passed = way < 0 ? line.slice(0, at).reverse() : line.slice(at + 1);
        if (end) passed.reverse();
        const place = passed.map((other) => others.indexOf(other) + (way > 0 ? 1 : 0))
            .find((index) => mayDrop(me, me, item, index));
        return place !== undefined && transfer(me, me, item, place, source, step);
    }

    const CLOSED = '[data-dlux-sortable-open][aria-expanded="false"]';
    const contentOf = (button) => document.getElementById(button.getAttribute('aria-controls'));

    /** The button that opens the closed group around a list, when it is there to be pressed. */
    function openerOf(me) {
        return Array.from(document.querySelectorAll(CLOSED)).find((button) => {
            const content = isShown(button) && contentOf(button);
            return content && content.contains(me.list);
        }) || null;
    }

    /** Into the next list that takes it; a closed group on the way opens for it. */
    function toOtherList(me, item, way, source, step) {
        const group = groupOf(me);
        const at = group.indexOf(me);
        const reachable = way < 0 ? group.slice(0, at).reverse() : group.slice(at + 1);
        for (const to of reachable) {
            if (to.unordered) continue;
            const opener = isShown(to.list) ? null : openerOf(to);
            if (!opener && !isShown(to.list)) continue;
            for (let index = itemsOf(to).length; index >= 0; index -= 1) {
                if (!mayDrop(me, to, item, index)) continue;
                if (opener) opener.click();
                return isShown(to.list) && transfer(me, to, item, index, source, step);
            }
        }
        return false;
    }

    /* Focus, by key */

    function controlOf(me, item, step) {
        const button = step && Array.from(item.querySelectorAll(`[data-dlux-sortable-move="${step}"]`))
            .find((candidate) => listAround(candidate) === me && !candidate.disabled);
        return button || handleOf(me, item);
    }

    /** `reveal` scrolls to the entry: only for a move that the person has just made. */
    function focusEntry(me, key, step, reveal) {
        const item = find(me, key);
        const control = item && controlOf(me, item, step);
        if (!control) return;
        control.focus({ preventScroll: true });
        if (reveal) control.scrollIntoView({ block: 'nearest', inline: 'nearest' });
    }

    const focusIsLost = () => !document.activeElement || document.activeElement === document.body;

    function restoreFocus(me, reveal) {
        if (focused && focused.me === me && focusIsLost()) focusEntry(me, focused.key, focused.step, reveal);
    }

    function onFocusIn(me, event) {
        const item = itemAround(me, event.target);
        const button = item && event.target.closest('[data-dlux-sortable-move]');
        const onControl = item && (button || (me.handle ? event.target.closest(me.handle) : event.target === item));
        const key = onControl && keyOf(me, item);
        focused = onControl ? {
            me, key,
            step: button ? button.getAttribute('data-dlux-sortable-move') : '',
            at: focused && focused.key === key ? focused.at : 0,
        } : null;
    }

    function onFocusOut(event) {
        const left = event.target;
        // A redraw takes the element with it; a person who leaves it does not.
        root.setTimeout(() => {
            if (left.isConnected && document.activeElement !== left && !listAround(document.activeElement)) focused = null;
        });
    }

    /* What is said, and what is drawn over the page during a drag */

    const hostOf = (list) => list.closest('dialog, .modal, .offcanvas, [popover]') || document.body;

    function partOf(host, name) {
        const className = `dlux-sortable-${name}`;
        const present = Array.from(host.children).find((child) => child.classList.contains(className));
        if (present) return present;
        const element = document.createElement('div');
        element.className = className;
        host.append(element);
        return element;
    }

    /** One live region for all lists of a page, and one for those of a dialog: what is outside it is not read. */
    function voice(host) {
        const region = partOf(host, 'live');
        if (!region.hasAttribute('role')) {
            region.setAttribute('role', 'status');
            region.setAttribute('aria-live', 'polite');
            region.setAttribute('aria-atomic', 'true');
        }
        return region;
    }

    let speaking = 0;
    function say(host, message) {
        const region = voice(host.isConnected ? host : document.body);
        region.textContent = '';
        root.clearTimeout(speaking);
        speaking = root.setTimeout(() => { region.textContent = message; }, 50);
    }

    function hintId(message) {
        let element = hints.get(message);
        if (!element) {
            element = document.createElement('span');
            element.id = `dlux-sortable-hint-${hints.size + 1}`;
            element.hidden = true;
            element.textContent = message;
            hints.set(message, element);
        }
        if (!element.isConnected) document.body.append(element);
        return element.id;
    }

    function layerFor(host) {
        const layer = partOf(host, 'layer');
        if (!layer.firstChild) {
            layer.setAttribute('aria-hidden', 'true');
            ['line', 'chip'].forEach((name) => {
                const part = document.createElement('div');
                part.className = `dlux-sortable-${name}`;
                part.hidden = true;
                part.dir = 'auto';
                layer.append(part);
            });
        }
        return { layer, line: layer.children[0], chip: layer.children[1] };
    }

    function drawLine(g) {
        const line = g.layer.line;
        const mark = g.place && g.place.mark;
        line.hidden = !mark;
        if (!mark) return;
        const zero = g.layer.layer.getBoundingClientRect();
        const zoom = root.DluxDom.zoom();
        line.style.left = `${(mark.left - zero.left) / zoom}px`;
        line.style.top = `${(mark.top - zero.top) / zoom}px`;
        line.style.width = `${mark.width / zoom}px`;
        line.style.height = `${mark.height / zoom}px`;
    }

    function drawChip(g) {
        const chip = g.layer.chip;
        chip.hidden = !chip.textContent;
        if (chip.hidden) return;
        chip.classList.toggle('is-refused', g.refused);
        const zero = g.layer.layer.getBoundingClientRect();
        const zoom = root.DluxDom.zoom();
        const { width, height } = chip.getBoundingClientRect();
        // Above a finger, which would hide it; beside a pointer.
        const left = g.touch ? g.x - width / 2 : g.x + (g.rtl ? -width - 14 : 14);
        const top = g.touch ? g.y - height - 36 : g.y + 14;
        chip.style.left = `${(Math.max(4, Math.min(left, root.innerWidth - width - 4)) - zero.left) / zoom}px`;
        chip.style.top = `${(Math.max(4, Math.min(top, root.innerHeight - height - 4)) - zero.top) / zoom}px`;
    }

    /** The line between two entries: in the middle of the gap when they are neighbours. */
    function markAt(rects, at, before, stacked, rtl, box) {
        const THICK = 3;
        const FAR = 48;
        const rect = rects[at];
        const next = rects[at + (before ? -1 : 1)];
        const mark = {};
        if (stacked) {
            const edge = before ? rect.top : rect.bottom;
            const other = next && (before ? next.bottom : next.top);
            const near = next && Math.abs(other - edge) < FAR;
            Object.assign(mark, { left: rect.left, width: rect.width, top: (near ? middle(edge, other) : edge) - THICK / 2, height: THICK });
        } else {
            const atLeft = before !== rtl;
            const edge = atLeft ? rect.left : rect.right;
            const other = next && (atLeft ? next.right : next.left);
            const near = next && next.top < rect.bottom && next.bottom > rect.top && Math.abs(other - edge) < FAR;
            Object.assign(mark, { top: rect.top, height: rect.height, left: (near ? middle(edge, other) : edge) - THICK / 2, width: THICK });
        }
        const top = Math.max(mark.top, box.top);
        const left = Math.max(mark.left, box.left);
        mark.height = Math.min(mark.top + mark.height, box.bottom) - top;
        mark.width = Math.min(mark.left + mark.width, box.right) - left;
        return mark.height > 0 && mark.width > 0 ? { ...mark, top, left } : null;
    }

    /* The pointer */

    function scrollBoxes(list) {
        const host = hostOf(list);
        const boxes = [];
        for (let node = list; node && node !== document.body && node !== document.documentElement; node = node.parentElement) {
            const style = root.getComputedStyle(node);
            if (/auto|scroll/.test(`${style.overflowY} ${style.overflowX}`)) boxes.push(node);
            if (node === host) return boxes;
        }
        return boxes.concat(document.scrollingElement || document.documentElement);
    }

    function visibleRect(box) {
        const view = { left: 0, top: 0, right: root.innerWidth, bottom: root.innerHeight };
        if (box === document.scrollingElement || box === document.documentElement) {
            // Between the titlebar and a bar at the bottom, where the page itself scrolls (base/css/main.css).
            const taken = root.getComputedStyle(document.documentElement);
            return {
                ...view,
                top: parseFloat(taken.scrollPaddingTop) || 0,
                bottom: view.bottom - (parseFloat(taken.scrollPaddingBottom) || 0),
            };
        }
        const rect = box.getBoundingClientRect();
        return {
            left: Math.max(rect.left, 0), top: Math.max(rect.top, 0),
            right: Math.min(rect.right, view.right), bottom: Math.min(rect.bottom, view.bottom),
        };
    }

    /** What the scroll box `boxes[at]` can bring into view: the entries, the box around them, the other lists. */
    function reachable(g, at) {
        const entries = at ? [] : itemsOf(g.to).filter(isShown);
        const inside = at ? [g.boxes[at - 1]] : [g.to.list];
        return (entries.length ? entries : inside)
            .concat(groupOf(g.me).filter((other) => other !== g.to).map((other) => other.list).filter(isShown))
            .map((element) => element.getBoundingClientRect());
    }

    function autoscroll(g, time) {
        const frames = Math.min((time - (g.time || time)) / 16.7, 3);
        g.time = time;
        if (!g.moved || !g.to || !frames) return;
        const far = Boolean(g.me.group);
        const along = (value, low, high, field, direction) => g.boxes.some((box, at) => {
            const rect = visibleRect(box);
            const push = geometry.push(value, rect[low], rect[high], SCROLL.edge);
            if (!push) return false;
            const beyond = push < 0
                ? (one) => one[low] < rect[low] + SCROLL.margin
                : (one) => one[high] > rect[high] - SCROLL.margin;
            if (!reachable(g, at).some(beyond)) return false;
            const speed = SCROLL.slowest + Math.abs(push) * (SCROLL.fastest - SCROLL.slowest);
            const before = box[field];
            box.scrollBy({ [direction]: Math.sign(push) * Math.max(speed * frames, 1), behavior: 'instant' });
            return box[field] !== before;
        });
        if (g.me.axis !== 'x' || far) along(g.y, 'top', 'bottom', 'scrollTop', 'top');
        if (g.me.axis !== 'y' || far) along(g.x, 'left', 'right', 'scrollLeft', 'left');
    }

    /** Find the list and the place under the pointer. False when the entry is gone. */
    function locate(g) {
        const item = g.me.list.isConnected && find(g.me, g.key);
        if (!item) return false;
        if (item !== g.item) {
            g.item = item;
            item.classList.add('dlux-sortable-dragging');
        }
        const under = document.elementFromPoint(g.x, g.y);
        const group = groupOf(g.me);
        const listFrom = (node) => {
            let me = listAround(node);
            while (me && (!group.includes(me) || item.contains(me.list))) me = listAround(me.list.parentElement);
            return me;
        };
        const nearest = listFrom(under);
        let to = nearest;
        // A list that has no place for the entry leaves it to the list around it: a folder passes another one.
        while (to && !takes(g.me, to, item)) to = listFrom(to.list.parentElement);
        to = to || nearest || (g.to && group.includes(g.to) ? g.to : g.me);
        if (to !== g.to) {
            if (g.to) g.to.list.classList.remove('dlux-sortable-target');
            to.list.classList.toggle('dlux-sortable-target', to !== g.me);
            g.to = to;
            g.boxes = scrollBoxes(to.list);
        }
        openUnder(g, under, group);

        g.place = null;
        g.refused = false;
        const entries = itemsOf(to);
        const others = entries.filter((entry) => entry !== item);
        const shown = entries.filter(isShown);
        const rects = shown.map((entry) => entry.getBoundingClientRect());
        const at = geometry.nearest(rects, g, to.axis);
        if (shown[at] === item) return true;
        const listRect = to.list.getBoundingClientRect();
        const rtl = isRtl(to);
        const stacked = at >= 0 && geometry.stacked(rects[at], to.axis, listRect.width);
        const before = at >= 0 && geometry.before(rects[at], g, stacked, rtl);
        const index = at < 0 ? others.length : others.indexOf(shown[at]) + (before ? 0 : 1);
        if (to === g.me && index === entries.indexOf(item)) return true;
        if (to.unordered && to !== g.me) {
            if (mayDrop(g.me, to, item, others.length)) g.place = { to, index: others.length, mark: null };
            else g.refused = true;
            return true;
        }
        if (!mayDrop(g.me, to, item, index)) {
            g.refused = true;
            return true;
        }
        g.place = { to, index, mark: at < 0 ? null : markAt(rects, at, before, stacked, rtl, visibleRect(g.boxes[0])) };
        return true;
    }

    /** A closed group (`data-dlux-sortable-open` on its button) opens when the pointer rests on it. */
    function openUnder(g, under, group) {
        const button = under && under.closest(CLOSED);
        const content = button && contentOf(button);
        const inside = content ? group.filter((me) => content.contains(me.list)) : [];
        const usable = button && !g.item.contains(button) && group.some((me) => me.list.contains(button))
            && (!inside.length || inside.some((me) => takes(g.me, me, g.item))) ? button : null;
        if (usable !== g.opener) {
            g.opener = usable;
            g.openAt = Date.now() + OPEN_AFTER;
        } else if (usable && Date.now() >= g.openAt) {
            g.openAt = Infinity;
            usable.click();
        }
    }

    function frame(time) {
        const g = gesture;
        if (!g || !g.active) return;
        autoscroll(g, time);
        if (!locate(g)) {
            finish(false);
            return;
        }
        drawLine(g);
        drawChip(g);
        g.frame = root.requestAnimationFrame(frame);
    }

    function begin() {
        const g = gesture;
        const item = find(g.me, g.key);
        if (!item || !g.me.list.isConnected) {
            finish(false);
            return;
        }
        root.clearTimeout(g.timer);
        g.active = true;
        g.item = item;
        // The list keeps the pointer: the entry and its handle may be drawn again meanwhile.
        try { g.me.list.setPointerCapture(g.id); } catch (_error) { /* the pointer has gone */ }
        g.me.list.classList.add('dlux-sortable-active');
        item.classList.add('dlux-sortable-dragging');
        g.host = hostOf(g.me.list);
        g.layer = layerFor(g.host);
        g.layer.chip.textContent = nameOf(g.me, item);
        g.rtl = isRtl(g.me);
        g.frame = root.requestAnimationFrame(frame);
    }

    /** End the press or the drag. `drop` puts the entry where the line is; otherwise nothing has changed. */
    function finish(drop, released) {
        const g = gesture;
        if (!g) return;
        const found = drop && g.active && locate(g);
        gesture = null;
        g.controller.abort();
        root.clearTimeout(g.timer);
        root.cancelAnimationFrame(g.frame);
        if (!g.active) return;
        const list = g.me.list;
        if (list.hasPointerCapture(g.id)) list.releasePointerCapture(g.id);
        list.classList.remove('dlux-sortable-active');
        if (g.to) g.to.list.classList.remove('dlux-sortable-target');
        g.item.classList.remove('dlux-sortable-dragging');
        g.layer.line.hidden = true;
        g.layer.chip.hidden = true;
        ignoreClick(g, released);
        if (found && g.place) transfer(g.me, g.place.to, g.item, g.place.index, 'pointer');
        else if (!drop || (found && g.refused)) say(g.host, g.me.labels.cancelled || text('sortable_cancelled'));
    }

    /** The release of a drag is no click on what lies under it. */
    function ignoreClick(g, released) {
        const stop = (event) => {
            event.preventDefault();
            event.stopImmediatePropagation();
        };
        const arm = () => {
            root.addEventListener('click', stop, { capture: true, once: true });
            root.setTimeout(() => root.removeEventListener('click', stop, { capture: true }), g.touch ? 100 : 0);
        };
        if (released) {
            arm();
            return;
        }
        const waiting = new AbortController();
        const over = (event) => {
            if (event.pointerId !== g.id) return;
            waiting.abort();
            if (event.type === 'pointerup') arm();
        };
        ['pointerup', 'pointercancel', 'pointerdown'].forEach((type) => {
            root.addEventListener(type, over, { capture: true, signal: waiting.signal });
        });
    }

    function onPointerMove(event) {
        const g = gesture;
        if (event.pointerId !== g.id) return;
        if (event.pointerType === 'mouse' && !event.buttons) {
            finish(false, true);
            return;
        }
        g.x = event.clientX;
        g.y = event.clientY;
        const distance = Math.hypot(g.x - g.startX, g.y - g.startY);
        if (distance >= THRESHOLD) g.moved = true;
        if (g.active) event.preventDefault();
        else if (g.hold && distance > HOLD.slack) finish(false);
        else if (!g.hold && g.moved) begin();
    }

    function onPointerUp(event) {
        const g = gesture;
        if (event.pointerId !== g.id) return;
        g.x = event.clientX;
        g.y = event.clientY;
        finish(true, true);
    }

    function onEscape(event) {
        if (event.key !== 'Escape' || !gesture.active) return;
        event.preventDefault();
        event.stopImmediatePropagation();
        finish(false);
    }

    /** Whether a finger has to hold here before it drags: the whole handle, or the part `hold` names. */
    const holds = (me, target) => (typeof me.hold === 'string' ? Boolean(target.closest(me.hold)) : me.hold);

    /** A long press turns the finger's scrolling into a drag; only this keeps the page still then. */
    function holdPage(event) {
        if (gesture && gesture.active && event.cancelable) event.preventDefault();
    }

    function onPointerDown(me, event) {
        if (gesture || event.button !== 0 || !event.isPrimary || event.ctrlKey) return;
        const item = itemAround(me, event.target);
        if (!item || isOff(me, item)) return;
        const handle = me.handle ? event.target.closest(me.handle) : item;
        if (!handle || !item.contains(handle) || handle.disabled) return;
        const field = me.handle ? null : event.target.closest(FIELDS);
        if (field && item.contains(field)) return;

        const controller = new AbortController();
        const { signal } = controller;
        const touch = event.pointerType !== 'mouse';
        gesture = {
            me, item, key: keyOf(me, item), id: event.pointerId, touch, controller,
            hold: touch && (!me.handle || holds(me, event.target)), active: false, moved: false,
            x: event.clientX, y: event.clientY, startX: event.clientX, startY: event.clientY,
        };
        if (gesture.hold) {
            gesture.timer = root.setTimeout(begin, HOLD.delay);
            // A redraw takes the touched element out of the list, and its touch events with it.
            event.target.addEventListener('touchmove', holdPage, { passive: false, signal });
        }
        const on = (type, listener) => root.addEventListener(type, listener, { capture: true, signal });
        on('pointermove', onPointerMove);
        on('pointerup', onPointerUp);
        on('pointercancel', (ended) => { if (ended.pointerId === gesture.id) finish(false, true); });
        on('lostpointercapture', (ended) => {
            if (gesture.active && ended.pointerId === gesture.id && (ended.target === me.list || !me.list.isConnected)) finish(false);
        });
        on('keydown', onEscape);
        // Neither the browser's own dragging of links and pictures nor a selection of text.
        on('dragstart', (started) => started.preventDefault());
        on('selectstart', (started) => started.preventDefault());
        on('contextmenu', (opened) => {
            if (!touch && !gesture.active) return;
            opened.preventDefault();
            opened.stopImmediatePropagation();
        });
    }

    /* The keyboard, and the optional buttons */

    function onKeyDown(me, event) {
        if ((gesture && gesture.active) || event.altKey || event.ctrlKey || event.metaKey || event.shiftKey) return;
        const item = itemAround(me, event.target);
        if (!item || isOff(me, item)) return;
        const handle = me.handle ? event.target.closest(me.handle) : event.target;
        if (!handle || (me.handle ? !item.contains(handle) : handle !== item)) return;
        const step = !me.unordered && geometry.step(event.key, me.axis, isRtl(me));
        if (!step || (step.list && groupOf(me).length < 2)) return;
        event.preventDefault();
        event.stopPropagation();
        if (step.list) {
            if (!toOtherList(me, item, step.list, 'keyboard', '')) say(hostOf(me.list), me.labels.cancelled || text('sortable_cancelled'));
        } else shift(me, item, step, 'keyboard', '');
    }

    function onClick(me, event) {
        const button = event.target.closest('[data-dlux-sortable-move]');
        const item = button && itemAround(me, button);
        if (!item || button.disabled || isOff(me, item)) return;
        const way = button.getAttribute('data-dlux-sortable-move');
        shift(me, item, { by: way === 'previous' ? -1 : 1 }, 'button', way);
    }

    /* One list */

    /** An entry that may not move says so on its handle and its up and down buttons. */
    function markDisabled(me, item, off) {
        const buttons = Array.from(item.querySelectorAll('[data-dlux-sortable-move]')).filter((button) => listAround(button) === me);
        (me.handle ? [handleOf(me, item), ...buttons] : buttons).forEach((control) => {
            if (!control) return;
            if (off && !control.hasAttribute('aria-disabled')) {
                control.setAttribute('aria-disabled', 'true');
                givenDisabled.add(control);
            } else if (!off && givenDisabled.delete(control)) {
                control.removeAttribute('aria-disabled');
            }
        });
    }

    function decorate(me) {
        const lists = together(me).length > 1;
        const message = me.labels.hint || text(lists ? 'sortable_hint_lists' : 'sortable_hint');
        itemsOf(me).forEach((item) => {
            const usable = !isOff(me, item);
            markDisabled(me, item, !usable);
            const handle = handleOf(me, item);
            if (!handle) return;
            handle.classList.toggle(me.handle && me.hold !== true ? 'dlux-sortable-handle' : 'dlux-sortable-whole', usable);
            if (!me.handle && usable && item.tabIndex < 0 && !item.hasAttribute('tabindex')) {
                item.tabIndex = 0;
                givenTabIndex.add(item);
            }
            const described = handle.getAttribute('aria-describedby') || '';
            if (usable && (!described || described.startsWith('dlux-sortable-hint-'))) {
                handle.setAttribute('aria-describedby', hintId(message));
            } else if (!usable && described.startsWith('dlux-sortable-hint-')) {
                handle.removeAttribute('aria-describedby');
            }
        });
    }

    function undecorate(me) {
        itemsOf(me).forEach((item) => {
            markDisabled(me, item, false);
            const handle = handleOf(me, item);
            if (!handle) return;
            handle.classList.remove('dlux-sortable-handle', 'dlux-sortable-whole');
            if ((handle.getAttribute('aria-describedby') || '').startsWith('dlux-sortable-hint-')) handle.removeAttribute('aria-describedby');
            if (givenTabIndex.delete(item)) item.removeAttribute('tabindex');
        });
    }

    function setOrder(me, keys) {
        const reachable = [me, ...groupOf(me).filter((other) => other !== me)];
        let index = 0;
        keys.forEach((key) => {
            let item = null;
            reachable.some((other) => { item = find(other, key); return item; });
            if (!item || item.contains(me.list)) return;
            if (itemsOf(me)[index] !== item) insert(me, item, index);
            index += 1;
        });
    }

    function create(list, options = {}) {
        if (!list || list.nodeType !== 1) throw new TypeError('DluxSortable.create() needs the element of the list');
        if (lists.has(list)) lists.get(list).api.destroy();
        const controller = new AbortController();
        const me = {
            list,
            items: options.items || `[${ITEM}]`,
            handle: options.handle || '',
            hold: typeof options.hold === 'string' ? options.hold : Boolean(options.hold),
            unordered: Boolean(options.unordered),
            key: options.key || ITEM,
            axis: ['x', 'grid'].includes(options.axis) ? options.axis : 'y',
            // An order that waits to be saved is that of one list: nothing enters or leaves it.
            group: options.save ? '' : options.group || '',
            canDrop: options.canDrop,
            onChange: options.onChange,
            labels: options.labels || {},
            disabled: options.disabled || false,
            // Nothing moves before there is a way to save it.
            unready: Boolean(options.save),
        };
        const refresh = () => {
            decorate(me);
            restoreFocus(me);
            if (me.saving) me.saving.follow();
        };
        const observer = new MutationObserver(refresh);
        me.api = {
            /** Move an entry, as a drag does. True when it moved. */
            move(key, index, toList) {
                const to = toList ? lists.get(toList) : me;
                const item = find(me, key);
                if (!item || !to || (to !== me && !groupOf(me).includes(to))) return false;
                const last = itemsOf(to).length - (to === me ? 1 : 0);
                return transfer(me, to, item, Math.max(0, Math.min(Number(index) || 0, last)), 'api');
            },
            /** The keys in order. With keys, put them in that order first, without a report. */
            order(keys) {
                if (Array.isArray(keys)) {
                    setOrder(me, keys);
                    if (me.saving) me.saving.settle();
                }
                return itemsOf(me).map((item) => keyOf(me, item));
            },
            refresh,
            destroy() {
                if (lists.get(list) !== me) return;
                if (gesture && (gesture.me === me || gesture.to === me)) finish(false);
                observer.disconnect();
                controller.abort();
                if (me.saving) me.saving.end();
                undecorate(me);
                lists.delete(list);
            },
        };
        lists.set(list, me);
        const on = (type, listener, extra) => list.addEventListener(type, listener, { signal: controller.signal, ...extra });
        on('pointerdown', (event) => onPointerDown(me, event));
        on('keydown', (event) => onKeyDown(me, event));
        on('click', (event) => onClick(me, event));
        on('focusin', (event) => { if (listAround(event.target) === me) onFocusIn(me, event); });
        on('focusout', onFocusOut);
        // Here from the start: a listener that is added during a touch may come too late for it.
        if (!me.handle || me.hold) on('touchmove', holdPage, { passive: false });
        observer.observe(list, { childList: true, subtree: true });
        if (list.isConnected) voice(hostOf(list));
        // A second list changes what the first one says about its keys; a third one changes nothing.
        const joined = together(me);
        (joined.length === 2 ? joined : [me]).forEach(decorate);
        // A caller that draws its lists anew starts them again: the moved entry keeps the focus.
        const drawnAnew = Boolean(focused && focused.me.list !== list && !focused.me.list.isConnected && focused.me.group === me.group
            && Date.now() - focused.at < 2000 && focusIsLost() && find(me, focused.key));
        if (drawnAnew || (focused && focused.me.list === list)) focused.me = me;
        restoreFocus(me, drawnAnew);
        const startSaving = () => {
            if (lists.get(list) !== me) return;
            me.unready = false;
            decorate(me);
            me.saving = root.DluxSaveOrder({
                list, text,
                address: options.save,
                keys: () => itemsOf(me).map((item) => String(keyOf(me, item))),
                put: (keys) => setOrder(me, keys),
                focus: (key, step, reveal) => focusEntry(me, key, step, reveal),
                say: (message) => say(hostOf(list), message),
            });
        };
        if (options.save && root.DluxSaveOrder) startSaving();
        else if (options.save) root.DluxAssets.load('sortable_save').then(startSaving, () => {});
        return me.api;
    }

    root.DluxSortable = {
        create,
        /** What `create()` returned for this list, or null. */
        get: (list) => (lists.has(list) ? lists.get(list).api : null),
        /** Read `message` out as a move is, for what the caller does with its list itself. */
        say: (list, message) => say(hostOf(list), message),
    };

    if (!root.DluxDom) return;
    // One function for all marked lists: a move between two of them is told once.
    const announce = (detail) => detail.to.dispatchEvent(new CustomEvent('dlux:sorted', { bubbles: true, detail }));
    root.DluxDom.component('[data-dlux-sortable]', (list) => {
        const sortable = create(list, {
            axis: list.getAttribute('data-dlux-sortable'),
            group: list.getAttribute('data-dlux-sortable-group'),
            handle: list.hasAttribute('data-dlux-sortable-whole') ? '' : '[data-dlux-sortable-handle]',
            labels: { list: list.getAttribute('data-dlux-sortable-name') },
            disabled: (item) => list.hasAttribute('data-dlux-sortable-disabled') || item.hasAttribute('data-dlux-sortable-locked'),
            onChange: announce,
            save: list.getAttribute('data-dlux-sortable-save'),
        });
        return sortable.destroy;
    });
}(typeof window === 'undefined' ? globalThis : window));
