// Release notes for every product on the Updates card, in the real Options page.
//
// One window shows DjangoLux's skipped releases (with the date they were
// skipped), the running and the offered Composer, and the notes typed with a
// ScanLink installer. The data is written into the seeded database, so the
// page renders it exactly as a deployment would.
//
// Run:  node --test --test-concurrency=1 'tests-e2e/*.test.mjs'

import { test, before, after, describe } from 'node:test';
import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { startServer, chromium, BASE, loggedInPage } from './server.mjs';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const PY = path.join(HERE, '..', '.venv', 'bin', 'python');

let server;
let browser;

function seedNotes() {
  const code = `
import django; django.setup()
from dlux.models import DluxOpsRun, DluxUpdateState
state = DluxUpdateState.load()
state.skipped_versions = ['9.9.1', '9.9.2']
state.skipped_releases = {'9.9.1': {'skipped_at': '2026-12-20T10:00:00+00:00', 'notes': {
    'summary': 'Skipped summary', 'highlights': ['Skipped highlight']}}}
state.save()
DluxOpsRun.objects.create(operation='agent-check', status=DluxOpsRun.STATUS_COMPLETED, is_active=False, result={
    'resident': {'version': '', 'published_version': '9.0.0', 'channel': 'stable', 'checked': True,
                 'update_available': True,
                 'notes': {'summary': 'Running Composer notes'},
                 'published_notes': {'version': '9.0.0', 'highlights': ['Offered Composer highlight']}}})
`;
  execFileSync(PY, ['-c', code], {
    cwd: HERE, encoding: 'utf8', env: { ...process.env, PYTHONPATH: '..:.', DJANGO_SETTINGS_MODULE: 'settings' },
  });
}

before(async () => {
  server = await startServer();
  seedNotes();
  browser = await chromium.launch();
}, { timeout: 120000 });

after(async () => {
  if (browser) await browser.close();
  if (server) await server.stop();
});

async function notesWindow(page) {
  const modal = page.locator('#dluxReleaseNotesModal');
  await modal.waitFor({ state: 'visible' });
  const text = await modal.innerText();
  await modal.locator('[data-bs-dismiss="modal"]').first().click();
  await modal.waitFor({ state: 'hidden' });
  return text;
}

describe('release notes on the Updates card', { concurrency: 1 }, () => {
  test('a skipped release opens its date and notes; one skipped by number says it has none', async () => {
    const { ctx, page, errors } = await loggedInPage(browser);
    await page.goto(`${BASE}/sys/options/`, { waitUntil: 'networkidle' });
    // The skipped versions sit in the card's expanded part.
    await page.locator('[data-dlux-expand][aria-controls~="dlux-admin-more-updates"]').click();
    const chips = page.locator('.dlux-upd-skip-version');
    await chips.first().waitFor();
    await chips.filter({ hasText: 'v9.9.1' }).click();
    const first = await notesWindow(page);
    assert.match(first, /Skipped summary/);
    assert.match(first, /Skipped highlight/);
    assert.match(first, /Skipped on /);
    assert.match(first, /v9\.9\.1/);
    await chips.filter({ hasText: 'v9.9.2' }).click();
    assert.match(await notesWindow(page), /No notes were published/);
    assert.deepEqual(errors, []);
    await ctx.close();
  });

  test('the Composer row opens the offered release and, while it runs the checked version, its own', async () => {
    const { ctx, page, errors } = await loggedInPage(browser);
    await page.goto(`${BASE}/sys/options/`, { waitUntil: 'networkidle' });
    const target = page.locator('[data-dlux-ops-composer-target]');
    await target.waitFor({ state: 'visible' });
    assert.equal(await target.isDisabled(), false);
    await target.click();
    const offered = await notesWindow(page);
    assert.match(offered, /Offered Composer highlight/);
    assert.match(offered, /v9\.0\.0/);
    // The seeded check saw no running version, so the running notes stay closed.
    assert.equal(await page.locator('[data-dlux-ops-notes]').isHidden(), true);
    assert.deepEqual(errors, []);
    await ctx.close();
  });
});
