// The pictures in docs/images/ and the invented sites they are taken from.
//
// A picture: `name` (the file), `site`, `path`, and optionally `size` (desktop), `signedIn`
// (true), `preferences` ({ theme, language }), `do` (what to open first), `part` (one element
// instead of the window) and `retake`, when it has to be taken again.

export const SITES = {
  library: { project: 'library', username: 'mara.lindqvist', theme: 'light', language: 'en' },
  shop: { project: 'shop', username: 'elif.marsh', theme: 'gold', language: 'en' },
  clinic: { project: 'clinic', username: 'salma', theme: 'green', language: 'ar' },
  studio: { project: 'studio', username: 'ruth.salgado', theme: 'blue', language: 'en' },
  school: { project: 'school', username: 'laila', theme: 'light', language: 'ar' },
  // The same projects after an administrator changed their look in System Settings (LOOKS in projects/data.py).
  'library-restyled': { project: 'library', username: 'mara.lindqvist', theme: 'aether', language: 'en' },
  'shop-look': { project: 'shop', username: 'elif.marsh', theme: 'gold', language: 'en' },
  'studio-look': { project: 'studio', username: 'ruth.salgado', theme: 'prism', language: 'en' },
  'school-look': { project: 'school', username: 'laila', theme: 'retro', language: 'ar' },
  setup: { project: 'library', username: 'mara.lindqvist', arguments: ['--unconfigured'] },
};

export const SIZES = {
  desktop: { viewport: { width: 1280, height: 800 }, deviceScaleFactor: 1.5 },
  wide: { viewport: { width: 1440, height: 900 }, deviceScaleFactor: 1.5 },
  widest: { viewport: { width: 1640, height: 960 }, deviceScaleFactor: 1.25 },
  tall: { viewport: { width: 1280, height: 1080 }, deviceScaleFactor: 1.5 },
  narrow: { viewport: { width: 760, height: 1300 }, deviceScaleFactor: 1.5 },
  phone: { viewport: { width: 390, height: 780 }, deviceScaleFactor: 2, isMobile: true, hasTouch: true },
};

/** Wait until nothing loads any more. Options asks the server again and again, so not for long. */
export const quiet = (page) => page.waitForLoadState('networkidle', { timeout: 2500 }).catch(() => {});


const MODAL = '#universalDynamicModal';

/** Open a window by its address, as a row action or a button does. */
const openWindow = (address, title, ready = '') => async (page) => {
  await page.evaluate(([url, name]) => document.dispatchEvent(new CustomEvent('dlux:dynamic_modal:open', {
    detail: { data: { url, title: name } },
  })), [address, title]);
  await page.locator(`${MODAL}.show`).waitFor();
  await page.waitForFunction((selector) => document.querySelector(`${selector} .modal-body`)?.children.length > 0
    && !document.querySelector(`${selector} .modal-body .spinner-border`), MODAL);
  if (ready) await page.locator(`${MODAL} ${ready}`).first().waitFor();
  await quiet(page);
};

/** The window of one System Settings step, from its tile in Options. */
const settings = (step, then) => async (page) => {
  const tile = page.locator(`.dlux-system-settings-tile[data-dlux-settings-step="${step}"]`);
  await tile.evaluate((node) => node.click());
  await page.locator(`${MODAL}.show .dlux-system-setup-form`).waitFor();
  await quiet(page);
  await then?.(page);
};

const click = (selector) => async (page) => { await page.locator(selector).first().click(); await quiet(page); };
/** The pages of a PDF are drawn after the window opens. */
const drawn = async (page) => { await page.locator(`${MODAL} canvas`).first().waitFor(); await page.waitForTimeout(1200); };
const both = (...steps) => async (page) => { for (const step of steps) await step(page); };

/** Scroll a window to its foot. */
const toEnd = (page) => page.locator(`${MODAL} .modal-body`).evaluate((body) => {
  [body, ...body.querySelectorAll('*')].forEach((node) => { node.scrollTop = node.scrollHeight; });
});
const inEnglish = async (page) => { await page.locator('[data-lang="en"], a[href*="lang=en"], button[value="en"]').first().click(); await quiet(page); };
const DIALOG = `${MODAL} .modal-content`;
const FILE = '/sys/files/studio/contract/1/pdf_file/';

/** The page of each settings step in docs/settings/, and the step it shows. */
const STEPS = {
  branding: 'branding', languages: 'languages', email: 'email', 'access-and-security': 'security', 'themes-and-fonts': 'appearance',
  titlebar: 'titlebar', sidebar: 'sidebar', 'bottom-bar': 'bottom_bar', navbar: 'navbar', ribbon: 'ribbon', tables: 'tables', components: 'layout',
  'home-and-public-pages': 'homepage', 'login-page': 'login_page', 'profile-page': 'profile', 'global-search': 'search',
  notifications: 'notifications', logging: 'logging', 'system-backup': 'backups', 'extra-features': 'extras',
};

/** Steps whose controls are grey while the main switch is off: switched on in the window, not saved. */
const switchOn = (name) => (page) => page.locator(`${MODAL} [name="${name}"]`).evaluate((input) => {
  input.checked = true;
  input.dispatchEvent(new Event('change', { bubbles: true }));
});
const SWITCHED_ON = {
  navbar: switchOn('navbar_enabled'),
  bottom_bar: async (page) => {
    await switchOn('bottom_bar_enabled')(page);
    await page.locator(`${MODAL} label:has([name="bottom_bar_source"][value="own"])`).first().click();
    await page.locator(`${MODAL} [data-bottom-bar-copy]`).click();
  },
};

export const PICTURES = [
  // Lists, windows and themes: one invented project each
  { name: 'library-books', site: 'library', path: '/books/' },
  { name: 'shop-orders', site: 'shop', path: '/orders/' },
  { name: 'clinic-appointments-arabic', site: 'clinic', path: '/appointments/' },
  { name: 'clinic-home-arabic', site: 'clinic', path: '/overview/' },
  { name: 'studio-contracts-dark', site: 'studio', path: '/contracts/', preferences: { theme: 'dark' } },
  { name: 'school-courses', site: 'school', path: '/courses/', preferences: { theme: 'neon' } },
  { name: 'phone-shop', site: 'shop', path: '/orders/', size: 'phone', retake: 'before 1.22.0' },
  { name: 'phone-clinic-arabic', site: 'clinic', path: '/overview/', size: 'phone', retake: 'before 1.22.0' },
  { name: 'row-menu', site: 'shop', path: '/orders/', do: async (page) => { await page.locator('table tbody tr').nth(2).click({ button: 'right', position: { x: 420, y: 20 } }); } },
  { name: 'record-form', site: 'shop', path: '/orders/', do: openWindow('/sys/modals/manager/shop/Order/12/', 'Edit SO-4111') },
  { name: 'ribbon', site: 'library', path: '/books/', do: click('.dlux-ribbon-header button:has-text("Advanced")'), part: '.dlux-ribbon-header' },
  { name: 'table-columns-personal', site: 'shop', path: '/orders/', do: click('[data-personal-columns-launch]') },
  { name: 'global-search', site: 'library', path: '/books/', do: async (page) => {
    await page.keyboard.press('Control+k');
    await page.keyboard.type('orla venn 2022', { delay: 30 });
    await page.waitForTimeout(900);
  } },
  { name: 'search-words', site: 'library', path: '/books/?keyword=orla+garden+venn' },
  { name: 'entry-clipboard', site: 'shop', path: '/products/', do: both(openWindow('/sys/modals/manager/shop/Product/new/', 'Add product'), async (page) => {
    const open = () => page.locator(`${MODAL} .dlux-entry-clipboard-trigger`).click();
    for (const [field, text] of [['maker', 'Halden Weavers'], ['name', 'Linen napkins, set of 6'], ['code', 'JC-']]) {
      await page.locator(`${MODAL} [name="${field}"]`).fill(text);
      await open();
      await page.locator('.dlux-entry-clipboard-popover:popover-open').getByRole('button', { name: /^Copy/ }).click();
      await page.keyboard.press('Escape');
    }
    await page.locator(`${MODAL} [name="maker"]`).focus();
    await open();
  }) },
  // Documents
  { name: 'document-window', retake: 'after 1.21.1', site: 'studio', path: '/contracts/', size: 'wide', do: both(openWindow('/contracts/1/window/', 'CB-2026-118 · Design and site supervision'), drawn) },
  { name: 'document-editor', site: 'studio', path: '/contracts/', size: 'wide', do: both(openWindow(`${FILE}edit/`, 'Edit pages'), drawn) },
  { name: 'document-file-card', site: 'studio', path: '/contracts/', size: 'tall', do: both(openWindow('/contracts/1/form/', 'Edit CB-2026-118'), toEnd), part: DIALOG },
  { name: 'document-history', site: 'studio', path: '/contracts/', do: openWindow(`${FILE}history/`, 'File history'), part: DIALOG },
  // Accounts
  { name: 'sign-in', site: 'setup', path: '/accounts/login/', signedIn: false },
  { name: 'sign-in-providers', site: 'school', path: '/accounts/login/', signedIn: false, size: 'tall', do: inEnglish },
  { name: 'sign-up', site: 'school', path: '/accounts/register/', signedIn: false, size: 'tall', do: inEnglish },
  { name: 'registrations', site: 'school', path: '/sys/registrations/', preferences: { language: 'en' } },
  { name: 'profile', site: 'library', path: '/accounts/profile/', size: 'tall' },
  { name: 'links', site: 'library', path: '/sys/options/', do: openWindow('/sys/links/', 'Links'), part: DIALOG },
  // The showcase of docs/system-settings: one page, then other projects, changed only in System Settings
  { name: 'look-library-default', site: 'library', path: '/loans/' },
  { name: 'look-library-restyled', retake: 'after 1.21.1', site: 'library-restyled', path: '/loans/' },
  { name: 'look-shop', site: 'shop-look', path: '/products/' },
  { name: 'look-studio', site: 'studio-look', path: '/jobs/' },
  { name: 'look-school', site: 'school-look', path: '/students/' },
  { name: 'look-sign-in-centered', site: 'shop-look', path: '/accounts/login/', signedIn: false },
  { name: 'look-sign-in-fullpage', site: 'library-restyled', path: '/accounts/login/', signedIn: false },
  { name: 'look-sign-in-floating', site: 'school-look', path: '/accounts/login/', signedIn: false },
  // Running a site
  { name: 'setup-wizard', site: 'setup', path: '/sys/setup/', size: 'widest', retake: 'before 1.22.0', do: async (page) => {
    await page.locator('.dlux-setup-language-form [data-setup-language-start]').first().click();
    await page.locator('.dlux-system-setup-form').waitFor();
    await quiet(page);
  } },
  ...Object.entries(STEPS).map(([name, step]) => ({
    name: `settings-${name}`, site: 'library', path: '/sys/options/', size: 'tall', do: settings(step, SWITCHED_ON[step]), part: DIALOG, retake: 'before 1.22.0',
  })),
  { name: 'table-downloads', site: 'studio', path: '/sys/options/', size: 'tall', part: `${MODAL} .dlux-inspector-shell__panel`, do: settings('tables', async (page) => {
    await page.locator('[data-table-model="studio.contract"] [data-table-select]').click();
    for (const kind of ['excel_page', 'files_page']) await page.locator(`[data-downloads-kind="${kind}"]`).check();
    await page.locator('[data-downloads-fold="names"] summary').click();
    await page.locator('[data-downloads-before]').selectOption('model');
    await page.waitForTimeout(900);
    await page.evaluate(() => document.activeElement.blur());
  }) },
  { name: 'settings-project-settings', site: 'library', path: '/sys/options/', retake: 'before 1.22.0', part: DIALOG,
    do: openWindow('/sys/options/app-settings/library.loans/', 'Loan Rules') },
  { name: 'options', site: 'library', path: '/sys/options/', size: 'wide', retake: 'before 1.22.0' },
  { name: 'updates-card', site: 'library', path: '/sys/options/', do: click('[data-dlux-expand][aria-controls~="dlux-admin-more-updates"]'), part: '.dlux-admin-tile--update', size: 'narrow', retake: 'before 1.22.0' },
  { name: 'operations-window', retake: 'after 1.21.1', site: 'library', path: '/sys/options/', do: openWindow('/sys/operations/', 'Operations'), part: DIALOG },
  { name: 'users', site: 'library', path: '/sys/users/', size: 'widest' },
  { name: 'user-permissions', site: 'library', path: '/sys/users/', do: openWindow('/sys/modals/users/4/permissions/', 'Noor Haddad'), part: DIALOG },
  { name: 'activity-log', site: 'library', path: '/sys/logs/', size: 'wide' },
  { name: 'reports', site: 'library', path: '/sys/reports/?window=all', size: 'wide' },
  { name: 'reports-print', site: 'library', path: '/sys/reports/print/?window=quarter', size: 'tall' },
  { name: 'backups', site: 'library', path: '/sys/backup/', size: 'wide' },
  { name: 'assets', site: 'shop', path: '/sys/options/', do: openWindow('/sys/assets/', 'Assets'), part: DIALOG },
  { name: 'weather-card', site: 'library', path: '/overview/' },
];

/** The contracts of the engineering office. */
export function papers() {
  const page = (head, title, body) => `<!doctype html><meta charset="utf-8"><style>
    body { font: 12.5pt/1.55 Georgia, serif; color: #1c2733; margin: 14mm 16mm; }
    header { display: flex; justify-content: space-between; border-bottom: 3px solid #1f5fa8; padding-bottom: 8px; font: 10pt sans-serif; color: #44576b; }
    header b { font-size: 13pt; color: #1f5fa8; } h1 { font-size: 20pt; margin: 28px 0 6px; } h2 { font-size: 13pt; margin: 22px 0 4px; color: #1f5fa8; }
    table { border-collapse: collapse; width: 100%; font: 10.5pt sans-serif; } td, th { border: 1px solid #c4d0dc; padding: 6px 9px; text-align: left; }
    .next { page-break-before: always; } .sign { display: flex; gap: 60px; margin-top: 60px; font: italic 18pt "Snell Roundhand", cursive; }
    .sign div { flex: 1; border-top: 1px solid #44576b; padding-top: 4px; font: 10pt sans-serif; } </style>
    <header><span><b>Cobalt Bridge Engineering</b><br>12 Example Quay, Port Vessel</span><span>${head}<br>office@example.com</span></header>
    <h1>${title}</h1>${body}`;
  const terms = `<h2>1. Work</h2><p>The office designs the works named above, prepares the drawings and visits the site
    once a week until hand-over. Changes are agreed in writing before they are drawn.</p>
    <h2>2. Dates</h2><p>Work starts within ten days of signing. The client answers questions about drawings within five
    working days, so that the dates below can be kept.</p>
    <table><tr><th>Stage</th><th>Ready</th><th>Share of the fee</th></tr><tr><td>Survey and sketch</td><td>12 January 2027</td><td>20%</td></tr>
    <tr><td>Detailed drawings</td><td>30 March 2027</td><td>45%</td></tr><tr><td>Site supervision</td><td>15 September 2027</td><td>35%</td></tr></table>
    <div class="next"></div><h2>3. Fee</h2><p>The fee is paid stage by stage, thirty days after each invoice.</p>
    <h2>4. Drawings</h2><p>The client may use the drawings for this building only. The office keeps the originals for ten years.</p>
    <h2>5. Ending the contract</h2><p>Either side may end it with thirty days' notice. Finished stages are paid in full.</p>
    <div class="sign"><div>For the client</div><div>For Cobalt Bridge Engineering</div></div>`;
  return {
    'a-supervision': page('CB-2026-118', 'Design and site supervision', `<p>Between Harrowmere Parks Trust and Cobalt Bridge Engineering, for the Harrowmere footbridge.</p>${terms}`),
    'b-survey': page('Survey', 'Ground survey', `<p>Between the client and Cobalt Bridge Engineering.</p>${terms}`),
  };
}
