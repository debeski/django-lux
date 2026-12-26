// The stylesheets a theme needs, for tests that build their own page: the seven
// large themes link the rules they share (components.css) ahead of their own file.
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const DIR = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../dlux/static/dlux/themes/css');
const LARGE = new Set(Array.from(
  fs.readFileSync(path.join(DIR, 'components.css'), 'utf8').match(/:root:is\(([^)]*)\)/)[1].matchAll(/\.theme-([a-z]+)/g),
  (match) => match[1],
));

export const themes = fs.readdirSync(DIR)
  .filter((file) => file.endsWith('.css') && !['previews.css', 'components.css'].includes(file))
  .map((file) => file.slice(0, -4));

export const sheetsOf = (theme) => [
  ...(LARGE.has(theme) ? ['dlux/themes/css/components.css'] : []),
  `dlux/themes/css/${theme}.css`,
];
