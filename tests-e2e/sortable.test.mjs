// DluxSortable (dlux/helpers/sortable/js/main.js): lists put in order with a real mouse,
// emulated touch and the keyboard, in English and Arabic, inside a dialog, in a scrolling
// box and while the list is drawn again; and the cards of Options, its first user.
//
// Run:  node --test --test-concurrency=1 'tests-e2e/*.test.mjs'

import { test, before, after } from 'node:test';
import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { startServer, loggedInPage, chromium, BASE } from './server.mjs';
import { centre, finger } from './drag.mjs';

const HERE = path.dirname(fileURLToPath(import.meta.url));
let server;
let browser;
let ctx;
let page;
let errors;

before(async () => {
  server = await startServer({ configured: true });
  browser = await chromium.launch();
  ({ ctx, page, errors } = await loggedInPage(browser));
}, { timeout: 120000 });

after(async () => {
  if (ctx) await ctx.close();
  if (browser) await browser.close();
  if (server) await server.stop();
});

async function setLanguage(language) {
  const status = await page.evaluate(async (value) => (await fetch('/sys/api/preferences/update/', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', 'X-CSRFToken': document.querySelector('meta[name="csrf-token"]').content },
    body: JSON.stringify({ language: value }),
  })).status, language);
  assert.equal(status, 200);
}

async function open(on = page) {
  await on.goto(`${BASE}/e2e-sortable/`, { waitUntil: 'load' });
  await on.waitForSelector('html[data-e2e-sortable="ready"]');
}

const ITEM = '[data-dlux-sortable-item], .pill';
const order = (id, on = page) => on.$$eval(`#${id} :is(${ITEM})`, (items) => items
  .map((item) => item.dataset.dluxSortableItem || item.dataset.id).join());
const reports = (on = page) => on.evaluate(() => window.e2eReports.splice(0));
const item = (id, key, on = page) => on.locator(`#${id} :is([data-dlux-sortable-item="${key}"], [data-id="${key}"])`);
const grip = (id, key, on = page) => item(id, key, on).locator('.grip');
const said = async (text, on = page) => on.waitForFunction((wanted) => Array.from(document.querySelectorAll('.dlux-sortable-live'))
  .some((region) => region.textContent === wanted), text, { timeout: 3000 });
const focusedKey = () => page.evaluate(() => document.activeElement.closest('[data-dlux-sortable-item]')?.dataset.dluxSortableItem || '');
const nothingLeft = (on = page) => on.evaluate(() => ({
  classes: document.querySelectorAll('.dlux-sortable-active, .dlux-sortable-dragging, .dlux-sortable-target').length,
  drawn: Array.from(document.querySelectorAll('.dlux-sortable-line, .dlux-sortable-chip')).filter((part) => !part.hidden).length,
}));
const CLEAN = { classes: 0, drawn: 0 };

/** Take `from` with the mouse and hold it over a point of `to`: x and y go from 0 to 1. */
async function hold(from, to, [x, y]) {
  await from.scrollIntoViewIfNeeded();
  const start = await from.boundingBox();
  await page.mouse.move(start.x + start.width / 2, start.y + start.height / 2);
  await page.mouse.down();
  const end = await to.boundingBox();
  await page.mouse.move(end.x + end.width * x, end.y + end.height * y, { steps: 6 });
  await page.evaluate(() => new Promise((done) => requestAnimationFrame(() => requestAnimationFrame(done))));
}

async function drag(from, to, at) {
  await hold(from, to, at);
  await page.mouse.up();
}

test('a marked list is put in order with the mouse, by the half under the pointer', async () => {
  await open();
  await drag(grip('simple', 'Apple'), item('simple', 'Cheese'), [0.5, 0.8]);
  assert.equal(await order('simple'), 'Bread,Cheese,Apple,Dates,Eggs');
  assert.deepEqual(await reports(), [{
    list: 'event', key: 'Apple', from: 'simple', to: 'simple', fromIndex: 0, index: 2,
    order: 'Bread,Cheese,Apple,Dates,Eggs', fromOrder: 'Bread,Cheese,Apple,Dates,Eggs', source: 'pointer',
  }]);
  await said('Apple: position 3 of 5');

  await drag(grip('simple', 'Dates'), item('simple', 'Bread'), [0.5, 0.2]);
  assert.equal(await order('simple'), 'Dates,Bread,Cheese,Apple,Eggs');
  assert.deepEqual(await nothingLeft(), CLEAN);
  await reports();
});

test('a drag that changes nothing reports nothing, and a locked entry stays', async () => {
  await open();
  await drag(grip('simple', 'Bread'), item('simple', 'Apple'), [0.5, 0.8]);
  await drag(grip('simple', 'Eggs'), item('simple', 'Apple'), [0.5, 0.2]);
  await grip('simple', 'Bread').click();
  assert.equal(await order('simple'), 'Apple,Bread,Cheese,Dates,Eggs');
  assert.deepEqual(await reports(), []);
});

test('the line shows the place, and Escape puts everything back', async () => {
  await open();
  await hold(grip('simple', 'Apple'), item('simple', 'Cheese'), [0.5, 0.8]);
  const seen = await page.evaluate(() => {
    const line = document.querySelector('.dlux-sortable-line').getBoundingClientRect();
    const rows = ['Cheese', 'Dates'].map((key) => document.querySelector(`#simple [data-dlux-sortable-item="${key}"]`).getBoundingClientRect());
    return { between: line.top >= rows[0].bottom - 2 && line.bottom <= rows[1].top + 2, width: Math.round(line.width - rows[0].width),
      chip: document.querySelector('.dlux-sortable-chip').textContent };
  });
  assert.deepEqual(seen, { between: true, width: 0, chip: 'Apple' });
  await page.keyboard.press('Escape');
  assert.deepEqual(await nothingLeft(), CLEAN);
  await page.mouse.up();
  assert.equal(await order('simple'), 'Apple,Bread,Cheese,Dates,Eggs');
  assert.deepEqual(await reports(), []);
  await said('Not moved');
});

test('entries without a handle: a click stays a click, the release of a drag is none', async () => {
  await open();
  await item('strip', 'One').click();
  assert.equal(await page.evaluate(() => window.e2eClicks), 1);
  await drag(item('strip', 'One'), item('strip', 'Three'), [0.8, 0.5]);
  assert.equal(await order('strip'), 'Two,Three,One,Four');
  assert.equal(await page.evaluate(() => window.e2eClicks), 1);
  await item('strip', 'Two').click();
  assert.equal(await page.evaluate(() => window.e2eClicks), 2, 'the next click counts again');
  await reports();
});

test('a grid takes both directions', async () => {
  await open();
  await drag(grip('grid', 'A'), item('grid', 'E'), [0.8, 0.5]);
  assert.equal(await order('grid'), 'B,C,D,E,A,F');
  await drag(grip('grid', 'F'), item('grid', 'C'), [0.2, 0.5]);
  assert.equal(await order('grid'), 'B,F,C,D,E,A');
  await reports();
});

test('between two lists: into an empty one, refused where canDrop says no, by a closed group that opens', async () => {
  await open();
  await hold(grip('left', 'Red'), page.locator('#right'), [0.5, 0.5]);
  assert.equal(await page.locator('#right.dlux-sortable-target').count(), 1);
  await page.mouse.up();
  assert.equal(await order('right'), 'Red');
  assert.deepEqual(await reports(), [{
    list: 'pair', key: 'Red', from: 'left', to: 'right', fromIndex: 0, index: 0,
    order: 'Red', fromOrder: 'Green,Blue,Locked', source: 'pointer',
  }]);
  await said('Red: Chosen, position 1 of 1');

  await hold(grip('left', 'Locked'), page.locator('#right'), [0.5, 0.5]);
  assert.equal(await page.locator('.dlux-sortable-chip.is-refused').count(), 1);
  await page.mouse.up();
  assert.equal(await order('right'), 'Red');
  assert.deepEqual(await reports(), []);
  await said('Not moved');

  // The button is outside the list, so it stays closed; inside one it opens.
  await page.evaluate(() => document.getElementById('right').prepend(document.getElementById('opener')));
  await hold(grip('left', 'Green'), page.locator('#opener'), [0.5, 0.5]);
  await page.waitForSelector('#opener[aria-expanded="true"]', { timeout: 3000 });
  await page.keyboard.press('Escape');
  await page.mouse.up();
  assert.deepEqual(await nothingLeft(), CLEAN);
});

test('the keyboard: one place, the ends, another list; the focus stays with the entry', async () => {
  await open();
  await grip('left', 'Red').focus();
  await page.keyboard.press('ArrowDown');
  assert.equal(await order('left'), 'Green,Red,Blue,Locked');
  await said('Red: Available, position 2 of 4');
  await page.keyboard.press('End');
  assert.equal(await order('left'), 'Green,Blue,Locked,Red');
  await page.keyboard.press('ArrowDown');
  await page.keyboard.press('ArrowRight');
  assert.equal((await reports()).length, 2, 'nothing beyond the end, nothing sideways');
  await page.keyboard.press('Home');
  assert.equal(await order('left'), 'Red,Green,Blue,Locked');
  await page.keyboard.press('PageDown');
  assert.equal(await order('left'), 'Green,Blue,Locked');
  assert.equal(await order('right'), 'Red');
  await said('Red: Chosen, position 1 of 1');
  assert.equal(await focusedKey(), 'Red');
  await page.keyboard.press('PageUp');
  assert.equal(await order('left'), 'Green,Blue,Locked,Red');
  assert.equal(await focusedKey(), 'Red');
  assert.deepEqual((await reports()).map((report) => report.source), ['keyboard', 'keyboard', 'keyboard']);

  await grip('left', 'Locked').focus();
  await page.keyboard.press('PageDown');
  assert.equal(await order('right'), '');

  assert.equal(await page.evaluate(() => document.querySelectorAll('body > .dlux-sortable-live').length), 1);
  assert.match(await grip('left', 'Red').evaluate((el) => document.getElementById(el.getAttribute('aria-describedby')).textContent), /Page Down/);
});

test('keys in a field of an entry are the field\'s, and the up and down buttons move', async () => {
  await open();
  await item('simple', 'Bread').locator('input').focus();
  await page.keyboard.press('ArrowDown');
  await page.keyboard.press('Home');
  assert.deepEqual(await reports(), []);
  await page.getByRole('button', { name: 'Down: Bread' }).focus();
  await page.keyboard.press('Enter');
  assert.equal(await order('simple'), 'Apple,Cheese,Bread,Dates,Eggs');
  assert.equal(await page.evaluate(() => document.activeElement.getAttribute('aria-label')), 'Down: Bread');
  assert.deepEqual((await reports()).map((report) => report.source), ['button']);
});

/** Two lists of one group with markup only, as a project writes them. */
async function markedPair() {
  await open();
  await page.evaluate(() => {
    const entry = (key) => `<li data-dlux-sortable-item="${key}"><button type="button" class="grip" data-dlux-sortable-handle aria-label="Move ${key}">::</button> ${key}</li>`;
    const list = (id, keys) => `<ul id="${id}" class="e2e-column" data-dlux-sortable="y" data-dlux-sortable-group="marked">${keys.map(entry).join('')}</ul>`;
    document.querySelector('h1').insertAdjacentHTML('afterend', list('m1', ['1', '2', '3']) + list('m2', ['4', '5']));
  });
  await page.waitForSelector('#m2 .dlux-sortable-handle');
}

test('two marked lists of a group report a move between them once, on the list that got the entry', async () => {
  await markedPair();
  await page.evaluate(() => {
    window.e2eHeard = [];
    ['m1', 'm2'].forEach((id) => document.getElementById(id).addEventListener('dlux:sorted', () => window.e2eHeard.push(id)));
  });
  const told = async () => (await reports()).map(({ key, from, to, source }) => [key, from, to, source].join());
  await drag(grip('m1', '1'), item('m2', '4'), [0.5, 0.2]);
  assert.equal(await order('m2'), '1,4,5');
  assert.deepEqual(await told(), ['1,m1,m2,pointer']);
  await grip('m1', '2').focus();
  await page.keyboard.press('PageDown');
  assert.deepEqual(await told(), ['2,m1,m2,keyboard']);
  assert.equal(await page.evaluate(() => DluxSortable.get(document.getElementById('m2')).move('4', 0, document.getElementById('m1'))), true);
  assert.deepEqual(await told(), ['4,m2,m1,api']);
  await drag(grip('m2', '5'), item('m2', '1'), [0.5, 0.2]);
  assert.deepEqual(await told(), ['5,m2,m2,pointer']);
  assert.deepEqual(await page.evaluate(() => window.e2eHeard), ['m2', 'm2', 'm1', 'm2']);
});

test('nothing leaves a disabled list and nothing comes in', async () => {
  await markedPair();
  const seen = await page.evaluate(() => {
    const [m1, m2] = ['m1', 'm2'].map((id) => document.getElementById(id));
    m2.setAttribute('data-dlux-sortable-disabled', '');
    const out = [DluxSortable.get(m2).move('4', 0, m1), DluxSortable.get(m2).move('4', 1), DluxSortable.get(m1).move('1', 0, m2)];
    m2.removeAttribute('data-dlux-sortable-disabled');
    return out.concat(DluxSortable.get(m2).move('4', 0, m1));
  });
  assert.deepEqual(seen, [false, false, false, true]);
  assert.equal((await reports()).length, 1);

  await hold(grip('m2', '5'), item('m1', '1'), [0.5, 0.8]);
  await page.evaluate(() => document.getElementById('m2').setAttribute('data-dlux-sortable-disabled', ''));
  await page.mouse.up();
  assert.equal(await order('m2'), '5', 'also when it is disabled during the drag');
  assert.deepEqual(await reports(), []);
});

test('the handle and the buttons of an entry that may not move say so', async () => {
  await open();
  const controls = () => page.$$eval('#simple li', (rows) => rows.map((row) => Array.from(row.querySelectorAll('button'))
    .map((button) => button.getAttribute('aria-disabled')).join()));
  const free = ',,';
  const off = 'true,true,true';
  assert.deepEqual(await controls(), [free, free, free, free, off]);
  const refresh = (change) => page.evaluate((name) => {
    const list = document.getElementById('simple');
    if (name === 'free') list.lastElementChild.removeAttribute('data-dlux-sortable-locked');
    if (name === 'off') {
      list.firstElementChild.querySelector('button').setAttribute('aria-disabled', 'false');
      list.setAttribute('data-dlux-sortable-disabled', '');
    }
    if (name === 'end') DluxSortable.get(list).destroy();
    else DluxSortable.get(list).refresh();
  }, change);
  await refresh('free');
  assert.deepEqual(await controls(), [free, free, free, free, free]);
  await refresh('off');
  assert.deepEqual(await controls(), ['false,true,true', off, off, off, off], 'a value of the page is left alone');
  await refresh('end');
  assert.deepEqual(await controls(), ['false,,', free, free, free, free]);
});

test('a redraw gives the focus back without pulling the page; a move by key shows the entry', async () => {
  await open();
  await grip('drawn', 'x').click();
  const seen = await page.evaluate(async () => {
    const scroller = DluxDom.scroller();
    // The far end from the list, so that it is out of view.
    document.querySelector('h1').style.marginBlockEnd = '3000px';
    scroller.scrollTop = 0;
    const away = document.getElementById('drawn').getBoundingClientRect().top > window.innerHeight;
    window.e2eDraw();
    await new Promise((done) => setTimeout(done, 100));
    return { away, top: scroller.scrollTop };
  });
  assert.deepEqual(seen, { away: true, top: 0 });
  assert.equal(await focusedKey(), 'x');

  await page.keyboard.press('ArrowDown');
  assert.equal(await focusedKey(), 'x');
  assert.equal(await page.evaluate(() => {
    const box = document.activeElement.getBoundingClientRect();
    return box.top >= 0 && box.bottom <= window.innerHeight;
  }), true);
  await reports();

  // A caller that puts a new scrolling list in place of the old one after the move.
  await page.evaluate(() => {
    const start = (list) => DluxSortable.create(list, {
      onChange: ({ order }) => {
        const next = list.cloneNode(false);
        next.innerHTML = order.map((key) => `<li data-dlux-sortable-item="${key}">Row ${key}</li>`).join('');
        list.replaceWith(next);
        start(next);
      },
    });
    start(document.getElementById('scroll'));
  });
  await item('scroll', '1').focus();
  await page.keyboard.press('End');
  assert.equal(await focusedKey(), '1');
  assert.equal(await page.evaluate(() => {
    const [row, box] = [document.activeElement, document.getElementById('scroll')].map((element) => element.getBoundingClientRect());
    return row.top >= box.top - 1 && row.bottom <= box.bottom + 1;
  }), true, 'the entry is in view in the new list');
});

test('a list drawn again after each change, and in the middle of a drag', async () => {
  await open();
  await grip('drawn', 'x').focus();
  await page.keyboard.press('ArrowDown');
  await page.keyboard.press('ArrowDown');
  assert.equal(await order('drawn'), 'y,z,x');
  assert.equal(await focusedKey(), 'x');
  await page.evaluate(() => new Promise((done) => setTimeout(() => { window.e2eDraw(); done(); }, 50)));
  assert.equal(await focusedKey(), 'x', 'also when the caller draws later');
  await reports();

  await hold(grip('drawn', 'x'), item('drawn', 'y'), [0.5, 0.2]);
  await page.evaluate(() => window.e2eDraw());
  await page.waitForSelector('#drawn .dlux-sortable-dragging');
  await page.mouse.up();
  assert.equal(await order('drawn'), 'x,y,z');
  assert.equal((await reports()).length, 1);

  await hold(grip('drawn', 'x'), item('drawn', 'z'), [0.5, 0.8]);
  await page.evaluate(() => { window.e2eData = ['y', 'z']; window.e2eDraw(); });
  await page.waitForFunction(() => !document.querySelector('.dlux-sortable-active'));
  await page.mouse.up();
  assert.equal(await order('drawn'), 'y,z', 'an entry that has gone ends the drag');
  assert.deepEqual(await reports(), []);
  assert.deepEqual(await nothingLeft(), CLEAN);
});

test('a list that leaves the page takes its drag along', async () => {
  await open();
  await hold(grip('simple', 'Apple'), item('simple', 'Cheese'), [0.5, 0.8]);
  await page.evaluate(() => document.getElementById('simple').remove());
  await page.waitForFunction(() => !document.querySelector('.dlux-sortable-chip:not([hidden])'));
  await page.mouse.up();
  assert.deepEqual(await reports(), []);
  await drag(grip('grid', 'A'), item('grid', 'B'), [0.8, 0.5]);
  assert.equal((await reports()).length, 1, 'the next drag works');
});

test('a scrolling list scrolls by itself, and the page behind it stays', async () => {
  await open();
  await item('scroll', '1').scrollIntoViewIfNeeded();
  const box = await page.locator('#scroll').boundingBox();
  const start = await item('scroll', '1').boundingBox();
  const pageAt = await page.evaluate(() => DluxDom.scroller().scrollTop);
  await page.mouse.move(start.x + 60, start.y + 15);
  await page.mouse.down();
  await page.mouse.move(start.x + 60, box.y + box.height - 6, { steps: 5 });
  await page.waitForFunction(() => { const list = document.getElementById('scroll'); return list.scrollTop + list.clientHeight >= list.scrollHeight - 1; }, null, { timeout: 15000 });
  assert.equal(await page.evaluate(() => DluxDom.scroller().scrollTop), pageAt);
  await page.mouse.up();
  assert.equal((await order('scroll')).split(',').indexOf('1') > 35, true);
  await reports();
});

test('inside a dialog: Escape ends the drag only, and the live region is in the dialog', async () => {
  await open();
  await page.click('#openDialog');
  await page.waitForSelector('#e2eDialog.show');
  await page.waitForTimeout(400);
  await hold(item('inDialog', 'Mon'), item('inDialog', 'Wed'), [0.5, 0.8]);
  assert.equal(await page.locator('#e2eDialog .dlux-sortable-line:not([hidden])').count(), 1);
  await page.keyboard.press('Escape');
  await page.mouse.up();
  await page.waitForTimeout(500);
  assert.equal(await page.locator('#e2eDialog.show').count(), 1);
  assert.equal(await order('inDialog'), 'Mon,Tue,Wed');

  await drag(item('inDialog', 'Mon'), item('inDialog', 'Wed'), [0.5, 0.8]);
  assert.equal(await order('inDialog'), 'Tue,Wed,Mon');
  await item('inDialog', 'Mon').focus();
  await page.keyboard.press('ArrowUp');
  await page.waitForFunction(() => document.querySelector('#e2eDialog > .dlux-sortable-live').textContent === 'Mon: position 2 of 3');
  await page.keyboard.press('Escape');
  await page.waitForSelector('#e2eDialog', { state: 'hidden' });
  await reports();
});

test('a browser dialog stays open too, and a list inside an entry is a list of its own', async () => {
  await open();
  await page.evaluate(() => {
    const dialog = document.createElement('dialog');
    dialog.id = 'plain';
    const entry = (key, inner = '') => `<li data-dlux-sortable-item="${key}" class="d-block">${key}${inner}</li>`;
    const inner = `<ul id="inner" class="e2e-column">${entry('in1')}${entry('in2')}</ul>`;
    dialog.innerHTML = `<ul id="outer" class="e2e-column">${entry('out1')}${entry('folder', inner)}</ul>`;
    document.body.append(dialog);
    dialog.showModal();
    const onChange = ({ key, from, to, order }) => window.e2eReports.push([key, from.id, to.id, order.join()]);
    ['outer', 'inner'].forEach((id) => DluxSortable.create(document.getElementById(id), { group: 'nested', onChange }));
  });
  await hold(item('outer', 'out1'), item('inner', 'in2'), [0.5, 0.2]);
  await page.keyboard.press('Escape');
  await page.mouse.up();
  assert.equal(await page.evaluate(() => document.getElementById('plain').open), true);
  await drag(item('outer', 'out1'), item('inner', 'in2'), [0.5, 0.2]);
  assert.deepEqual(await reports(), [['out1', 'outer', 'inner', 'in1,out1,in2']]);
  await item('outer', 'folder').focus();
  await page.keyboard.press('PageDown');
  await page.keyboard.press('ArrowDown');
  assert.deepEqual(await reports(), [], 'a folder does not go into itself');
  await item('inner', 'in1').focus();
  await page.keyboard.press('PageUp');
  assert.deepEqual(await reports(), [['in1', 'inner', 'outer', 'folder,in1']]);
});

test('a folder goes past an open folder that cannot take it, and opens no closed one', async () => {
  await open();
  await page.evaluate(() => {
    const entry = (key, inner = '') => `<li data-dlux-sortable-item="${key}" class="d-block"><button type="button" class="grip" aria-label="Move ${key}">::</button>${key}${inner}</li>`;
    const folder = (key, keys, shown) => entry(key, `<button type="button" data-dlux-sortable-open aria-controls="in-${key}" aria-expanded="${shown}">Open</button>
      <div id="in-${key}"${shown ? '' : ' hidden'}><ul id="list-${key}" class="e2e-column">${keys.map((one) => entry(one)).join('')}</ul></div>`);
    document.querySelector('h1').insertAdjacentHTML('afterend', `<ul id="tree" class="e2e-column">${folder('F1', ['a', 'b'], true)}${folder('F2', ['c', 'd', 'e'], true)}${folder('F3', ['f'], false)}</ul>`);
    window.e2eOpened = 0;
    const tree = document.getElementById('tree');
    tree.addEventListener('click', (event) => { if (event.target.closest('[aria-expanded="false"]')) window.e2eOpened += 1; });
    const canDrop = ({ key, to }) => !key.startsWith('F') || to === tree;
    const onChange = ({ key, to, order }) => window.e2eReports.push([key, to.id, order.join()]);
    [tree, ...tree.querySelectorAll('ul')].forEach((list) => DluxSortable.create(list, { handle: '.grip', group: 'tree', canDrop, onChange }));
  });
  const entry = (key) => page.locator(`#tree [data-dlux-sortable-item="${key}"]`);
  const gripOf = (key) => entry(key).locator('.grip').first();
  await drag(gripOf('F1'), entry('e'), [0.5, 0.8]);
  assert.deepEqual(await reports(), [['F1', 'tree', 'F2,F1,F3']]);
  await drag(gripOf('F1'), entry('c'), [0.5, 0.2]);
  assert.deepEqual(await reports(), [['F1', 'tree', 'F1,F2,F3']]);
  await drag(gripOf('a'), entry('e'), [0.5, 0.8]);
  assert.deepEqual(await reports(), [['a', 'list-F2', 'c,d,e,a']]);

  const closed = entry('F3').locator('[data-dlux-sortable-open]');
  await hold(gripOf('F1'), closed, [0.5, 0.5]);
  await page.waitForTimeout(1000);
  assert.equal(await page.evaluate(() => window.e2eOpened), 0);
  await page.keyboard.press('Escape');
  await page.mouse.up();
  await hold(gripOf('b'), closed, [0.5, 0.5]);
  await page.waitForFunction(() => window.e2eOpened === 1, null, { timeout: 3000 });
  await page.keyboard.press('Escape');
  await page.mouse.up();
  await reports();

  // By key: a folder has no other list to go to, and opens none; an entry has the closed folder opened.
  await gripOf('F1').focus();
  await page.keyboard.press('PageDown');
  await said('Not moved');
  assert.equal(await page.evaluate(() => window.e2eOpened), 1);
  await gripOf('b').focus();
  await page.keyboard.press('PageDown');
  await said('::b: position 5 of 5');
  await page.keyboard.press('PageDown');
  await said('Not moved');
  assert.deepEqual(await reports(), [['b', 'list-F2', 'c,d,e,a,b']], 'a button that opens nothing at once moves nothing');
  await page.evaluate(() => document.getElementById('tree').addEventListener('click', (event) => {
    const button = event.target.closest('[aria-expanded="false"]');
    if (!button) return;
    button.setAttribute('aria-expanded', 'true');
    document.getElementById(button.getAttribute('aria-controls')).hidden = false;
  }));
  await page.keyboard.press('PageDown');
  await said('::b: position 2 of 2');
  assert.deepEqual(await reports(), [['b', 'list-F3', 'f,b']]);
  assert.equal(await focusedKey(), 'b');
});

test('keys may be given as numbers', async () => {
  await open();
  const seen = await page.evaluate(() => {
    const list = document.getElementById('scroll');
    const sortable = DluxSortable.get(list);
    const out = { set: sortable.order([5, 4, 3]).slice(0, 4).join(), moved: sortable.move(5, 1) };
    DluxSortable.create(list, { key: (row) => Number(row.dataset.dluxSortableItem) });
    out.own = [DluxSortable.get(list).move('5', 0), DluxSortable.get(list).order().slice(0, 2)];
    return out;
  });
  assert.deepEqual(seen, { set: '5,4,3,1', moved: true, own: [true, [5, 4]] });
  await reports();
});

test('the methods: move, order, destroy', async () => {
  await open();
  const seen = await page.evaluate(() => {
    const list = document.getElementById('left');
    const sortable = DluxSortable.get(list);
    const out = { moved: sortable.move('Red', 9), same: sortable.move('Red', 3), unknown: sortable.move('None', 0) };
    out.told = window.e2eReports.splice(0).length;
    out.set = sortable.order(['Blue', 'Red']).join();
    out.silent = window.e2eReports.length;
    out.across = sortable.move('Blue', 0, document.getElementById('right'));
    out.back = sortable.order(['Blue']).join();
    sortable.destroy();
    out.after = { get: DluxSortable.get(list), left: list.querySelectorAll('.dlux-sortable-handle, [aria-describedby]').length };
    return out;
  });
  assert.deepEqual(seen, {
    moved: true, same: false, unknown: false, told: 1, set: 'Blue,Red,Green,Locked', silent: 0,
    across: true, back: 'Blue,Red,Green,Locked', after: { get: null, left: 0 },
  });
  await grip('left', 'Red').focus();
  await reports();
  await page.keyboard.press('ArrowDown');
  assert.deepEqual(await reports(), []);
});

test('a finger: the handle drags at once, an entry without one after a long press, else the page scrolls', async () => {
  const phone = await browser.newContext({ viewport: { width: 390, height: 780 }, hasTouch: true, isMobile: true, storageState: await ctx.storageState() });
  const on = await phone.newPage();
  const failures = [];
  on.on('pageerror', (error) => failures.push(String(error)));
  try {
    await open(on);
    const touch = await finger(on);
    await touch.slide(await centre(grip('simple', 'Apple', on)), await centre(item('simple', 'Cheese', on), 0.8));
    assert.equal(await order('simple', on), 'Bread,Cheese,Apple,Dates,Eggs');
    assert.deepEqual((await reports(on)).map((report) => report.source), ['pointer']);

    await on.evaluate(() => document.getElementById('scroll').scrollIntoView({ block: 'center' }));
    await touch.slide(await centre(item('scroll', '4', on)), await centre(item('scroll', '2', on)));
    await on.waitForTimeout(300);
    assert.equal(await order('scroll', on), Array.from({ length: 40 }, (_, index) => index + 1).join(), 'a quick slide scrolls');
    assert.ok(await on.evaluate(() => document.getElementById('scroll').scrollTop) > 20);

    await on.evaluate(() => { document.getElementById('scroll').scrollTop = 0; });
    await touch.slide(await centre(item('scroll', '3', on)), await centre(item('scroll', '2', on), 0.2), { rest: 600 });
    assert.equal((await order('scroll', on)).slice(0, 7), '1,3,2,4');
    await reports(on);

    await touch.slide(await centre(item('scroll', '1', on)), await centre(item('scroll', '2', on), 0.8), { rest: 600, lift: false });
    assert.equal(await on.locator('#scroll.dlux-sortable-active').count(), 1);
    await touch.cancel();
    await on.waitForFunction(() => !document.querySelector('.dlux-sortable-active'));
    assert.equal((await order('scroll', on)).slice(0, 7), '1,3,2,4', 'a cancelled touch changes nothing');
    assert.deepEqual(await reports(on), []);
    assert.deepEqual(await nothingLeft(on), CLEAN);
    assert.deepEqual(failures, []);
  } finally {
    await phone.close();
  }
});

test('a finger holds a handle with `hold`, and slides over it to scroll', async () => {
  const phone = await browser.newContext({ viewport: { width: 390, height: 780 }, hasTouch: true, isMobile: true, storageState: await ctx.storageState() });
  const on = await phone.newPage();
  try {
    await open(on);
    await on.evaluate(() => {
      const list = document.getElementById('scroll');
      list.innerHTML = Array.from({ length: 40 }, (_, index) => `<li data-dlux-sortable-item="${index + 1}"><button type="button" class="grip">Row ${index + 1}</button></li>`).join('');
      DluxSortable.create(list, { handle: '.grip', hold: true, onChange: ({ order }) => window.e2eReports.push(order.slice(0, 3).join()) });
      list.scrollIntoView({ block: 'center' });
      list.addEventListener('click', () => { window.e2eClicks += 1; });
    });
    const row = (key) => item('scroll', key, on).locator('.grip');
    const touch = await finger(on);
    await touch.slide(await centre(row('3')), await centre(row('2'), 0.2), { rest: 600 });
    assert.deepEqual(await reports(on), ['1,3,2']);
    await on.waitForTimeout(200);
    await row('1').tap();
    assert.equal(await on.evaluate(() => window.e2eClicks), 1, 'a tap stays a tap');
    await touch.slide(await centre(row('4')), await centre(row('2')));
    await on.waitForTimeout(300);
    assert.deepEqual(await reports(on), []);
    assert.ok(await on.evaluate(() => document.getElementById('scroll').scrollTop) > 20);
    assert.deepEqual(await nothingLeft(on), CLEAN);
  } finally {
    await phone.close();
  }
});

test('a finger keeps its drag when a list is drawn again, with and without handles', async () => {
  const phone = await browser.newContext({ viewport: { width: 390, height: 780 }, hasTouch: true, isMobile: true, storageState: await ctx.storageState() });
  const on = await phone.newPage();
  try {
    await open(on);
    const cdp = await phone.newCDPSession(on);
    const send = (type, points) => cdp.send('Input.dispatchTouchEvent', { type, touchPoints: points });
    for (const handle of ['', '.grip']) {
      for (const early of [false, true]) {
        await on.evaluate((selector) => {
          document.getElementById('redrawn')?.remove();
          document.querySelector('h1').insertAdjacentHTML('afterend', '<ul id="redrawn" class="e2e-column"></ul>');
          const list = document.getElementById('redrawn');
          window.e2eAgain = () => {
            list.innerHTML = ['a', 'b', 'c', 'd', 'e', 'f'].map((key) => `<li data-dlux-sortable-item="${key}"><button type="button" class="grip" aria-label="Move ${key}">::</button><span>${key}</span></li>`).join('');
          };
          window.e2eAgain();
          DluxSortable.create(list, { handle: selector, onChange: ({ order }) => window.e2eReports.push(order.join()) });
        }, handle);
        const start = await centre(item('redrawn', 'a', on).locator(handle || 'span'));
        const end = await centre(item('redrawn', 'd', on), 0.8);
        const half = { x: start.x, y: start.y + 30 };
        await send('touchStart', [start]);
        if (early) await on.evaluate(() => window.e2eAgain());
        await on.waitForTimeout(600);
        await send('touchMove', [{ ...start, y: start.y + 15 }]);
        await send('touchMove', [half]);
        await on.waitForSelector('#redrawn.dlux-sortable-active');
        if (!early) await on.evaluate(() => window.e2eAgain());
        for (let step = 1; step <= 8; step += 1) {
          await send('touchMove', [{ x: start.x, y: half.y + ((end.y - half.y) * step) / 8 }]);
          await on.waitForTimeout(30);
        }
        await send('touchEnd', []);
        const which = `handle "${handle}", drawn again ${early ? 'before' : 'during'} the drag`;
        assert.equal(await order('redrawn', on), 'b,c,d,a,e,f', which);
        assert.deepEqual(await reports(on), ['b,c,d,a,e,f'], which);
      }
    }
    assert.deepEqual(await nothingLeft(on), CLEAN);
  } finally {
    await phone.close();
  }
});

test('in Arabic left and right turn round, and the position is said in Arabic', async () => {
  await setLanguage('ar');
  try {
    await open();
    assert.equal(await page.getAttribute('html', 'dir'), 'rtl');
    await item('strip', 'One').focus();
    await page.keyboard.press('ArrowLeft');
    assert.equal(await order('strip'), 'Two,One,Three,Four');
    await said('One: الموضع 2 من 4');
    await page.keyboard.press('ArrowRight');
    assert.equal(await order('strip'), 'One,Two,Three,Four');
    // The left half of an entry is the one read last.
    await drag(item('strip', 'One'), item('strip', 'Three'), [0.2, 0.5]);
    assert.equal(await order('strip'), 'Two,Three,One,Four');
    await drag(grip('grid', 'A'), item('grid', 'B'), [0.2, 0.5]);
    assert.equal(await order('grid'), 'B,A,C,D,E,F');
    await reports();
  } finally {
    await setLanguage('en');
  }
});

test('an ordinary page does not load the component', async () => {
  const fetched = [];
  const track = (request) => { if (request.url().includes('/helpers/sortable/')) fetched.push(request.url()); };
  page.on('request', track);
  await page.goto(`${BASE}/sys/users/`, { waitUntil: 'networkidle' });
  await page.waitForTimeout(400);
  page.off('request', track);
  assert.deepEqual(fetched, []);
});

const cards = (on = page) => on.$$eval('#dluxOptionsGrid [data-options-card]', (all) => all.map((card) => card.dataset.optionsCard));
const ORDER_KEY = 'dlux.options.card-order.v1';

test('the cards of Options: the order kept by an earlier version is read, and mouse, keys and touch change it', async () => {
  execFileSync(path.join(HERE, '..', '.venv', 'bin', 'python'), ['-c', `
import django; django.setup()
from dlux.models import SystemSettings
s = SystemSettings.load()
s.layout_config = {**(s.layout_config or {}), 'options_style': 'cards'}
s.options_style_rev = 1
s.save()`], { cwd: HERE, env: { ...process.env, PYTHONPATH: '..:.', DJANGO_SETTINGS_MODULE: 'settings' } });
  await page.addInitScript(() => document.addEventListener('dlux:options-ready', (event) => { window.e2eReady = event.detail.cardIds; }));
  const load = async (on = page) => {
    await on.goto(`${BASE}/sys/options/`, { waitUntil: 'load' });
    await on.waitForSelector('.dlux-options-card-handle.dlux-sortable-handle');
    await on.waitForFunction(() => document.documentElement.classList.contains('dlux-reveal-done'));
  };
  await load();
  const first = await cards();
  assert.ok(first.length > 3);
  assert.equal(await page.evaluate((key) => localStorage.getItem(key), ORDER_KEY), null);

  const kept = [first[2], first[0], first[1], ...first.slice(3)];
  await page.evaluate(([key, value]) => localStorage.setItem(key, JSON.stringify(value)), [ORDER_KEY, kept]);
  await load();
  assert.deepEqual(await cards(), kept);
  assert.deepEqual(await page.evaluate(() => window.e2eReady), kept);

  const handle = (key, on = page) => on.locator(`[data-options-card="${key}"] [data-options-card-handle]`);
  const stored = (on = page) => on.evaluate((key) => JSON.parse(localStorage.getItem(key)), ORDER_KEY);
  await handle(kept[0]).focus();
  await page.keyboard.press('ArrowDown');
  const second = [kept[1], kept[0], ...kept.slice(2)];
  assert.deepEqual(await cards(), second);
  assert.deepEqual(await stored(), second);
  assert.equal(await page.evaluate(() => document.activeElement.closest('[data-options-card]')?.dataset.optionsCard), kept[0]);

  await handle(second[1]).scrollIntoViewIfNeeded();
  await drag(handle(second[1]), page.locator(`[data-options-card="${second[0]}"]`), [0.1, 0.3]);
  assert.deepEqual(await cards(), kept);
  assert.deepEqual(await stored(), kept);

  const phone = await browser.newContext({ viewport: { width: 390, height: 780 }, hasTouch: true, isMobile: true, storageState: await ctx.storageState() });
  try {
    const on = await phone.newPage();
    await load(on);
    const before = await cards(on);
    await on.evaluate((key) => document.querySelector(`[data-options-card="${key}"]`).scrollIntoView({ block: 'start' }), before[1]);
    await on.waitForTimeout(200);
    const touch = await finger(on);
    const from = await centre(handle(before[1], on));
    // Up to just below the titlebar: the page scrolls until the first card is under the finger.
    await touch.slide(from, { x: from.x, y: 65 }, { lift: false });
    await on.waitForFunction((key) => document.querySelector(`[data-options-card="${key}"]`).getBoundingClientRect().top > 0, before[0], { timeout: 15000 });
    await on.waitForFunction(() => !document.querySelector('.dlux-sortable-line').hidden);
    await on.waitForTimeout(600);
    const top = await on.evaluate((key) => document.querySelector(`[data-options-card="${key}"]`).getBoundingClientRect().top, before[0]);
    assert.ok(top > 60 && top < 160, `the page stops where the first card shows: ${top}`);
    await touch.lift();
    assert.deepEqual((await cards(on)).slice(0, 2), [before[1], before[0]]);
  } finally {
    await phone.close();
  }
  assert.deepEqual(errors, []);
});
