// Unit tests for the parts of the builders that need no page: where an entry stands
// (dlux/static/dlux/helpers/tree_builder/js/main.js) and the name fields
// (dlux/static/dlux/helpers/inspector/js/fields.js). What a person does with them is in
// tests-e2e/tree_builder.test.mjs.
//
// Run:  node --test 'tests-js/*.test.mjs'

import { test } from 'node:test';
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';

const require = createRequire(import.meta.url);
const { levels } = require('../dlux/static/dlux/helpers/tree_builder/js/main.js');
require('../dlux/static/dlux/helpers/inspector/js/fields.js');
const { names } = globalThis.DluxInspectorFields;

const twin = { id: 'page' };
const page = { id: 'page' };
const inner = { id: 'inner', items: [page] };
const outer = { id: 'outer', items: [twin, inner] };
const nodes = [outer, { id: 'last' }];

test('an entry is found by itself, not by its id', () => {
  assert.deepEqual(levels.find(nodes, page, 'items'), { siblings: inner.items, index: 0, parent: inner, level: 2 });
  assert.deepEqual(levels.find(nodes, twin, 'items'), { siblings: outer.items, index: 0, parent: outer, level: 1 });
  assert.deepEqual(levels.find(nodes, outer, 'items'), { siblings: nodes, index: 0, parent: null, level: 0 });
  assert.equal(levels.find(nodes, { id: 'page' }, 'items'), null);
});

test('the height of an entry counts what is in it', () => {
  assert.deepEqual([page, inner, outer].map((node) => levels.height(node, 'items')), [1, 2, 3]);
  assert.equal(levels.height({ children: [] }, 'children'), 1);
});

test('the name fields: one per language, and an emptied one takes its name away', () => {
  const given = { en: 'Work', fr: 'Travail' };
  const told = [];
  const fields = names({ languages: { en: { name: 'English' }, AR: { name: 'العربية' } }, labels: given, onChange: (labels) => told.push(labels) });
  assert.deepEqual(fields.map(({ id, label, value }) => [id, label, value]), [['label-en', 'English (en)', 'Work'], ['label-ar', 'العربية (ar)', '']]);
  fields[1].onInput({ value: ' العمل ' });
  fields[0].onInput({ value: '  ' });
  // A name in a language that has no field stays.
  assert.deepEqual(told, [{ en: 'Work', fr: 'Travail', ar: 'العمل' }, { fr: 'Travail', ar: 'العمل' }]);
  assert.deepEqual(given, { en: 'Work', fr: 'Travail' }, 'the names it was given are left alone');
  assert.equal(names({ onChange() {} })[0].id, 'label-en', 'a site without a list of languages has English');
});
