// Unit tests for the geometry of dlux/static/dlux/helpers/sortable/js/main.js: which
// entry and which half of it a point falls on, and what a key asks for. Dragging itself
// needs a browser: tests-e2e/sortable.test.mjs.
//
// Run:  node --test 'tests-js/*.test.mjs'

import { test } from 'node:test';
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';

const require = createRequire(import.meta.url);
const { geometry } = require('../dlux/static/dlux/helpers/sortable/js/main.js');

const box = (left, top, width, height) => ({ left, top, right: left + width, bottom: top + height });
const column = [box(0, 0, 200, 40), box(0, 50, 200, 40), box(0, 100, 200, 40)];
const grid = [box(0, 0, 100, 80), box(110, 0, 100, 80), box(0, 90, 100, 80)];

test('the nearest entry is measured along the axis only', () => {
  assert.equal(geometry.nearest(column, { x: 900, y: 60 }, 'y'), 1, 'a hand that drifts sideways stays on its row');
  assert.equal(geometry.nearest(column, { x: 10, y: 900 }, 'y'), 2);
  assert.equal(geometry.nearest([box(0, 0, 50, 20), box(60, 0, 50, 20)], { x: 100, y: 500 }, 'x'), 1);
  assert.equal(geometry.nearest([], { x: 0, y: 0 }, 'grid'), -1);
});

test('a grid takes both directions, also in the gaps and past the last entry', () => {
  assert.equal(geometry.nearest(grid, { x: 150, y: 40 }, 'grid'), 1);
  assert.equal(geometry.nearest(grid, { x: 50, y: 87 }, 'grid'), 2);
  assert.equal(geometry.nearest(grid, { x: 130, y: 165 }, 'grid'), 2);
});

test('before or after goes by the half that is read first', () => {
  const entry = box(100, 100, 100, 40);
  assert.equal(geometry.before(entry, { x: 110, y: 135 }, true, false), false);
  assert.equal(geometry.before(entry, { x: 190, y: 105 }, true, true), true);
  assert.equal(geometry.before(entry, { x: 110, y: 135 }, false, false), true);
  assert.equal(geometry.before(entry, { x: 110, y: 135 }, false, true), false);
  assert.equal(geometry.before(entry, { x: 190, y: 105 }, false, true), true);
});

test('a grid entry as wide as its grid is one of a column', () => {
  assert.equal(geometry.stacked(box(0, 0, 100, 80), 'grid', 210), false);
  assert.equal(geometry.stacked(box(0, 0, 210, 80), 'grid', 210), true);
  assert.equal(geometry.stacked(box(0, 0, 210, 80), 'x', 210), false);
  assert.equal(geometry.stacked(box(0, 0, 10, 80), 'y', 210), true);
});

test('left and right follow the reading direction, up and down do not', () => {
  assert.deepEqual(geometry.step('ArrowRight', 'x', false), { by: 1 });
  assert.deepEqual(geometry.step('ArrowRight', 'x', true), { by: -1 });
  assert.deepEqual(geometry.step('ArrowLeft', 'grid', true), { by: 1 });
  assert.deepEqual(geometry.step('ArrowDown', 'grid', true), { by: 1 });
  assert.deepEqual(geometry.step('ArrowUp', 'y', true), { by: -1 });
});

test('keys that mean nothing for the axis are left to the page', () => {
  assert.equal(geometry.step('ArrowLeft', 'y', false), null);
  assert.equal(geometry.step('ArrowUp', 'x', false), null);
  assert.equal(geometry.step('Enter', 'grid', false), null);
  assert.deepEqual(geometry.step('Home', 'x', true), { end: -1 });
  assert.deepEqual(geometry.step('PageDown', 'y', true), { list: 1 });
});

test('a scroll box is pushed near its ends and beyond them, not in between', () => {
  assert.equal(geometry.push(200, 0, 400, 50), 0);
  assert.ok(geometry.push(20, 0, 400, 50) < 0);
  assert.equal(geometry.push(-30, 0, 400, 50), -1);
  assert.equal(geometry.push(900, 0, 400, 50), 1);
  assert.ok(geometry.push(30, 0, 60, 50) === 0, 'a small box keeps a quiet middle');
});
