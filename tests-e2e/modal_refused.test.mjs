// A refused save in a dynamic modal: the first error can be read, and the focus is in its field
// (helpers/dynamic_modal/js/main.js). The forms are real ones, the answers come from the test.
//
// Run:  node --test --test-concurrency=1 tests-e2e/modal_refused.test.mjs

import { test, before, after } from 'node:test';
import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import path from 'node:path';
import { startServer, loggedInPage, chromium, BASE } from './server.mjs';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const WINDOW = '#universalDynamicModal';
let server, browser, state, forms;

before(async () => {
  server = await startServer();
  browser = await chromium.launch();
  const { ctx } = await loggedInPage(browser);
  state = await ctx.storageState();
  await ctx.close();
  forms = JSON.parse(execFileSync(path.join(HERE, '../.venv/bin/python'), ['-c', `
import django, json; django.setup()
from crispy_forms.helper import FormHelper
from crispy_forms.utils import render_crispy_form
from django import forms
from dlux.forms import DluxLookupField
from dlux.models import Scope
from dlux.widgets import DluxChoiceSelectorWidget, DluxFileInput
CHOICES = [('1', 'One'), ('2', 'Two')]
TARGETS = {
    'date': lambda: forms.DateField(widget=forms.TextInput(attrs={'class': 'dlux-datepicker'})),
    'text': forms.CharField,
    'selector': lambda: forms.ChoiceField(choices=CHOICES, widget=DluxChoiceSelectorWidget()),
    'radio': lambda: forms.ChoiceField(choices=CHOICES, widget=forms.RadioSelect()),
    'file': lambda: forms.FileField(widget=DluxFileInput()),
    'lookup': lambda: DluxLookupField(queryset=Scope.objects.all()),
    'whole': lambda: forms.CharField(required=False),
}
def pair(name, field):
    class Form(forms.Form):
        def clean(self):
            if name == 'whole':
                raise forms.ValidationError('The two do not go together.')
    for number in range(9):
        Form.base_fields[f'a{number}'] = forms.CharField(required=False)
    Form.base_fields['target'] = field()
    for number in range(4):
        Form.base_fields[f'b{number}'] = forms.CharField(required=False)
    drawn = []
    for data in (None, {}):
        form = Form(data)
        form.helper = FormHelper()
        form.helper.disable_csrf = True
        form.helper.attrs = {'novalidate': ''}
        drawn.append(render_crispy_form(form).replace('</form>', '<div class="dlux-form-actions"><button type="submit" class="btn btn-success">Save</button></div></form>'))
    return drawn
print('FORMS' + json.dumps({name: pair(name, field) for name, field in TARGETS.items()}))`],
  { cwd: HERE, encoding: 'utf8', env: { ...process.env, PYTHONPATH: '..:.', DJANGO_SETTINGS_MODULE: 'settings' } }).split('FORMS')[1]);
}, { timeout: 120000 });
after(async () => { if (browser) await browser.close(); if (server) await server.stop(); });

/** Opens the form, saves it empty, and says what the person has before them. */
async function refused(width, name, { notice = '', scroll = 0 } = {}) {
  const [first, answer] = forms[name].map((html) => html.replace(/<form[^>]*>/, (tag) => tag + notice));
  const ctx = await browser.newContext({ viewport: { width, height: 640 }, storageState: state, hasTouch: width < 768, isMobile: width < 768 });
  const page = await ctx.newPage();
  const thrown = [];
  page.on('pageerror', (error) => thrown.push(error.message));
  try {
    await page.route('**/refused-form/', (route) => route.fulfill({ json: route.request().method() === 'POST' ? { success: false, html: answer } : { html: first } }));
    await page.goto(`${BASE}/accounts/overview/`, { waitUntil: 'networkidle' });
    await page.evaluate(() => document.dispatchEvent(new CustomEvent('dlux:dynamic_modal:open', { detail: { data: { url: '/refused-form/', title: 'T' } } })));
    await page.waitForSelector(`${WINDOW}.show [name="a0"]`);
    await page.waitForLoadState('networkidle');
    await page.waitForTimeout(400);
    const save = async () => {
      await page.evaluate(([selector, top]) => { document.querySelector(`${selector} .modal-body`).scrollTop = top; }, [WINDOW, scroll]);
      await page.click(`${WINDOW} [type="submit"]`);
      await page.waitForSelector(`${WINDOW} :is(.is-invalid, .alert-block)`, { state: 'attached' });
      await page.waitForTimeout(500);
    };
    const look = () => page.evaluate((selector) => {
      const root = document.querySelector(selector), body = root.querySelector('.modal-body').getBoundingClientRect();
      const error = Array.from(root.querySelectorAll('.alert-block, #div_id_target .invalid-feedback')).find((node) => node.checkVisibility());
      const box = error.getBoundingClientRect(), text = document.createRange();
      text.selectNodeContents(error.querySelector('strong, li') || error);
      const at = text.getBoundingClientRect(), top = document.elementFromPoint(at.left + at.width / 2, at.top + at.height / 2);
      return { text: error.textContent.trim(), inView: box.top >= body.top && box.bottom <= body.bottom, onTop: error.contains(top) || String(top?.className),
        focus: Boolean(document.activeElement.closest('#div_id_target')), calendar: Boolean(document.querySelector('.datepicker.active')) };
    }, WINDOW);
    await save();
    const once = await look();
    await save();
    assert.deepEqual(await look(), once, 'refused a second time');
    assert.deepEqual(thrown, []);
    return once;
  } finally { await ctx.close(); }
}

const FIELD = { text: 'This field is required.', inView: true, onTop: true, focus: true, calendar: false };
const NOTICE = '<p class="alert alert-danger">This letter was cancelled.</p>';

for (const width of [390, 1280]) {
  for (const name of ['date', 'text', 'selector', 'radio', 'file', 'lookup']) {
    test(`the error under a refused ${name} field can be read, with the focus in it (${width})`, async () => assert.deepEqual(await refused(width, name), FIELD));
  }

  test(`a red notice the form was opened with is no error (${width})`, async () => assert.deepEqual(await refused(width, 'text', { notice: NOTICE }), FIELD));

  test(`an error of the whole form comes into view (${width})`, async () => {
    const seen = await refused(width, 'whole', { notice: NOTICE, scroll: 9999 });
    assert.deepEqual([seen.text, seen.inView, seen.onTop], ['The two do not go together.', true, true]);
  });
}

test('an error under a field at the lower edge is not left below it', async () => {
  for (const scroll of [260, 300, 340, 380, 420]) assert.deepEqual(await refused(390, 'text', { scroll }), FIELD, `${scroll}`);
});
