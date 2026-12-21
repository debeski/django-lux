// ScanLink proves itself to a linked site (R2-053), in a real browser.
//
// A stand-in ScanLink answers `/health?nonce=` and `/link` like ScanLink 1.0,
// like 0.8.1 (no token), or like another program on the port (a wrong proof).
// The page runs the shipped client (`helpers/scanlink/js/main.js`) against it.
//
// Run:  node --test --test-concurrency=1 'tests-e2e/*.test.mjs'

import { test, before, after, describe } from 'node:test';
import assert from 'node:assert/strict';
import http from 'node:http';
import crypto from 'node:crypto';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { chromium } from 'playwright';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const CLIENT = fs.readFileSync(path.join(HERE, '..', 'dlux', 'static', 'dlux', 'helpers', 'scanlink', 'js', 'main.js'), 'utf8');
const PAGE_PORT = 8764;
const HELPER_PORT = 8765;
const PAGE = `http://localhost:${PAGE_PORT}`;
const TOKEN = 'a1'.repeat(32);

// mode: 'v1' (proves with TOKEN), 'v08' (no token support), 'impostor' (claims support, wrong proof)
const helper = { mode: 'v1', linked: true, links: 0 };

function cors(res, origin) {
  res.setHeader('Access-Control-Allow-Origin', origin || '*');
  res.setHeader('Access-Control-Allow-Headers', 'Content-Type');
  res.setHeader('Access-Control-Allow-Methods', 'GET, POST, OPTIONS');
}

let pageServer;
let helperServer;
let browser;

before(async () => {
  pageServer = http.createServer((req, res) => {
    if (req.url === '/main.js') {
      res.setHeader('Content-Type', 'text/javascript');
      res.end(CLIENT);
      return;
    }
    res.setHeader('Content-Type', 'text/html');
    res.end('<!doctype html><html><body><script src="/main.js"></script></body></html>');
  }).listen(PAGE_PORT);
  helperServer = http.createServer((req, res) => {
    const origin = req.headers.origin;
    cors(res, origin);
    if (req.method === 'OPTIONS') { res.statusCode = 204; res.end(); return; }
    const url = new URL(req.url, `http://localhost:${HELPER_PORT}`);
    res.setHeader('Content-Type', 'application/json');
    if (url.pathname === '/health') {
      const body = { status: 'ok', version: helper.mode === 'v08' ? '0.8.1' : '1.0.0', link: { linked: helper.linked, sites: [origin] } };
      if (helper.mode !== 'v08') body.token_supported = true;
      const nonce = url.searchParams.get('nonce') || '';
      if (helper.mode === 'v1' && helper.linked && /^[0-9a-f]{32,128}$/.test(nonce)) {
        body.link.proof = crypto.createHmac('sha256', Buffer.from(TOKEN, 'hex')).update(`${origin}\n${nonce}`).digest('hex');
      } else if (helper.mode === 'impostor') {
        body.link.proof = 'f'.repeat(64);
      }
      res.end(JSON.stringify(body));
      return;
    }
    if (url.pathname === '/link') {
      let raw = '';
      req.on('data', (chunk) => { raw += chunk; });
      req.on('end', () => {
        helper.links += 1;
        helper.lastLink = JSON.parse(raw || '{}');
        helper.linked = true;
        const answer = { linked: true, prompted: true, sites: [origin] };
        if (helper.mode === 'v1' && helper.lastLink.token === true) answer.token = TOKEN;
        res.end(JSON.stringify(answer));
      });
      return;
    }
    res.statusCode = 404;
    res.end('{}');
  }).listen(HELPER_PORT);
  browser = await chromium.launch();
});

after(async () => {
  if (browser) await browser.close();
  pageServer?.close();
  helperServer?.close();
});

async function page(storedToken = '') {
  const ctx = await browser.newContext();
  const tab = await ctx.newPage();
  await tab.goto(PAGE);
  await tab.evaluate((token) => {
    if (token) localStorage.setItem('dlux.scanlink.token', token); else localStorage.clear();
  }, storedToken);
  return { ctx, tab };
}

const health = (tab) => tab.evaluate(async (port) => {
  const client = new window.ScanLink({ httpUrl: `http://localhost:${port}`, httpsUrl: null });
  const result = await client.checkHealth(true);
  return { result, error: client.connectionError ? client.connectionError.code : null };
}, HELPER_PORT);

describe('ScanLink proves itself to the page', { concurrency: 1 }, () => {
  test('a browser with the token accepts ScanLink 1.0 only with the right proof', async () => {
    helper.mode = 'v1';
    const { ctx, tab } = await page(TOKEN);
    const ok = await health(tab);
    assert.equal(ok.result.verified, true);
    helper.mode = 'impostor';
    const fake = await health(tab);
    assert.equal(fake.result, null);
    assert.equal(fake.error, 'helper_unverified');
    await ctx.close();
  });

  test('a browser with the token refuses an answer without proof, as 0.8 would give', async () => {
    helper.mode = 'v08';
    const { ctx, tab } = await page(TOKEN);
    assert.equal((await health(tab)).error, 'helper_unverified');
    await ctx.close();
  });

  test('without a token, 0.8.1 keeps working and a linked 1.0 is marked for its token', async () => {
    helper.mode = 'v08';
    const { ctx, tab } = await page('');
    const older = await health(tab);
    assert.equal(older.result.status, 'ok');
    assert.equal(older.result.tokenMissing, false);
    helper.mode = 'v1';
    assert.equal((await health(tab)).result.tokenMissing, true);
    await ctx.close();
  });

  test('linking asks for the token, keeps it, and then the proof is checked', async () => {
    helper.mode = 'v1';
    const { ctx, tab } = await page('');
    const stored = await tab.evaluate(async (port) => {
      const client = new window.ScanLink({ httpUrl: `http://localhost:${port}`, httpsUrl: null });
      await client.link([]);
      return localStorage.getItem('dlux.scanlink.token');
    }, HELPER_PORT);
    assert.equal(helper.lastLink.token, true);
    assert.equal(stored, TOKEN);
    assert.equal((await health(tab)).result.verified, true);
    await ctx.close();
  });

  test('an approved link from 0.8 forgets the token, so that browser goes back to today\'s checks', async () => {
    helper.mode = 'v08';
    const { ctx, tab } = await page(TOKEN);
    const stored = await tab.evaluate(async (port) => {
      const client = new window.ScanLink({ httpUrl: `http://localhost:${port}`, httpsUrl: null });
      await client.link([]);
      return localStorage.getItem('dlux.scanlink.token');
    }, HELPER_PORT);
    assert.equal(stored, null);
    assert.equal((await health(tab)).result.status, 'ok');
    await ctx.close();
  });
});
