import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import vm from 'node:vm';

const source = readFileSync(new URL('../dlux/static/dlux/pdf/js/editor.js', import.meta.url), 'utf8');
const tick = () => new Promise(resolve => setImmediate(resolve));

function deferred() {
    let resolve;
    const promise = new Promise(done => { resolve = done; });
    return { promise, resolve };
}

function element() {
    return {
        listeners: {}, dataset: {}, children: [], disabled: false,
        classList: { add() {}, remove() {}, toggle() {} }, style: {},
        setAttribute() {},
        closest() { return null; },
        addEventListener(name, fn) { this.listeners[name] = fn; },
        removeEventListener(name) { delete this.listeners[name]; },
        appendChild(child) { this.children.push(child); },
        getContext() { return {}; },
    };
}

function harness(currentUrl = '') {
    const selectors = {};
    for (const name of ['[data-editor-status]', '[data-page-grid]', '#dlux-pdf-file-input', '[data-add-files]', '[data-save-pdf]', '[name=csrfmiddlewaretoken]']) selectors[name] = element();
    selectors['#dlux-pdf-file-input'].files = [];
    const modal = element();
    const shell = {
        dataset: { currentUrl, saveUrl: '/save/', modalMode: '1', revision: 'r1' },
        isConnected: true,
        querySelector: name => selectors[name] || null,
        closest: () => modal,
    };
    const tasks = [];
    let reloads = 0;
    let requests = 0;
    let sortable = null;
    const reply = deferred();
    const forms = [];
    const window = {
        location: { reload() { reloads += 1; } },
        DluxAssets: { load: async () => {} },
        DluxSortable: { create(list, options) { sortable = { list, options, destroyed: false }; return { destroy() { sortable.destroyed = true; } }; } },
        pdfjsLib: {
            GlobalWorkerOptions: {},
            getDocument() {
                const wait = deferred();
                const task = { ...wait, destroyed: 0, async destroy() { this.destroyed += 1; } };
                tasks.push(task);
                return task;
            },
        },
    };
    vm.runInNewContext(source, {
        window,
        document: {
            readyState: 'complete', documentElement: {},
            querySelectorAll: () => [shell], createElement: element,
        },
        MutationObserver: class { observe() {} },
        FormData: class { append(name, value) { forms.push([name, value]); } },
        setTimeout, clearTimeout,
        fetch() { requests += 1; return reply.promise; },
    });
    const pdf = { numPages: 1, async getPage() {
        return { getViewport: () => ({ width: 100, height: 200 }), render: () => ({ promise: Promise.resolve() }) };
    } };
    async function upload() {
        selectors['#dlux-pdf-file-input'].files = [{ name: 'new.pdf', async arrayBuffer() { return new ArrayBuffer(1); } }];
        const done = selectors['#dlux-pdf-file-input'].listeners.change();
        await tick();
        tasks.at(-1).resolve(pdf);
        await done;
    }
    async function choose(name) {
        selectors['#dlux-pdf-file-input'].files = [{ name, async arrayBuffer() { return new ArrayBuffer(1); } }];
        await selectors['#dlux-pdf-file-input'].listeners.change();
    }
    return { shell, selectors, tasks, pdf, upload, choose, reply, forms, window, modal, reloads: () => reloads, requests: () => requests, sortable: () => sortable };
}

test('save waits for current PDF even after uploaded pages become ready', async () => {
    const h = harness('/current/');
    await h.upload();
    assert.equal(h.selectors['[data-save-pdf]'].disabled, true);
    await h.selectors['[data-save-pdf]'].listeners.click();
    assert.equal(h.requests(), 0);
    h.tasks[0].resolve(h.pdf);
    await tick();
    assert.equal(h.selectors['[data-save-pdf]'].disabled, false);
});

test('disposing an editor cancels its in-flight load', async () => {
    const h = harness('/current/');
    h.shell.disposePdfEditor();
    assert.equal(h.tasks[0].destroyed, 1);
    h.tasks[0].resolve(h.pdf);
    await tick();
    assert.equal(h.selectors['[data-page-grid]'].children.length, 0);
});

test('a late successful save cannot reload after editor replacement', async () => {
    const h = harness();
    await h.upload();
    const saving = h.selectors['[data-save-pdf]'].listeners.click();
    h.shell.disposePdfEditor();
    h.shell.isConnected = false;
    h.reply.resolve({ ok: true, async text() { return '{"success":true}'; } });
    await saving;
    assert.equal(h.reloads(), 0);
});

test('page rotation and fit travel in the save manifest', async () => {
    const h = harness();
    await h.upload();
    const card = () => h.selectors['[data-page-grid]'].children.at(-1);
    const footer = () => card().children[2];
    footer().children[2].listeners.click();
    footer().children[2].listeners.click();
    h.selectors['[data-save-pdf]'].listeners.click();
    await tick();
    const manifest = JSON.parse(h.forms.find(([name]) => name === 'manifest')[1]);
    assert.deepEqual(manifest, [{ source: 'upload_0', page: 1, rotate: 180 }]);
});

test('files outside the accepted kinds are refused without a request', async () => {
    const h = harness();
    await h.choose('photo.png');
    assert.equal(h.requests(), 0);
    assert.equal(h.tasks.length, 0);
    assert.match(h.selectors['[data-editor-status]'].textContent, /cannot be added/);
});

test('the new order of the pages is drawn, saved and ends with the editor', async () => {
    const h = harness();
    h.pdf.numPages = 3;
    await h.upload();
    const grid = h.selectors['[data-page-grid]'];
    // The fake grid never empties on re-render; the current cards are the last three.
    const cards = () => grid.children.slice(-3);
    const order = () => cards().map(card => card.children[2].children[1].textContent);
    assert.equal(h.sortable().list, grid);
    const [first, second, third] = cards().map(card => card.dataset.pageId);
    assert.equal(h.sortable().options.labels.item(cards()[1]), 'new.pdf p.2');
    h.sortable().options.onChange({ order: [second, third, first] });
    assert.deepEqual(order(), ['1. new.pdf p.2', '2. new.pdf p.3', '3. new.pdf p.1']);
    assert.equal(h.shell.dataset.dirty, '1');
    h.selectors['[data-save-pdf]'].listeners.click();
    await tick();
    const manifest = JSON.parse(h.forms.find(([name]) => name === 'manifest')[1]);
    assert.deepEqual(manifest.map(({ page }) => page), [2, 3, 1]);
    h.shell.disposePdfEditor();
    assert.equal(h.sortable().destroyed, true);
});

test('closing with unsaved edits asks through the DjangoLux unsaved prompt', async () => {
    const h = harness();
    await h.upload();
    const prompts = [];
    let hidden = 0;
    h.window.dluxUnsavedGuard = { prompt: config => prompts.push(config), skipPrompt: () => false };
    h.window.bootstrap = { Modal: { getOrCreateInstance: () => ({ hide() { hidden += 1; } }) } };
    let prevented = false;
    h.modal.listeners['hide.bs.modal']({ preventDefault() { prevented = true; } });
    assert.equal(prevented, true);
    assert.equal(prompts.length, 1);

    prompts[0].onDiscard();
    assert.equal(hidden, 1);
    prevented = false;
    h.modal.listeners['hide.bs.modal']({ preventDefault() { prevented = true; } });
    assert.equal(prevented, false, 'the discarding close goes through');
});
