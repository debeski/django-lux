// The ScanLink switch posts only for a person's click that moves it away from
// the saved state, and puts it back when the post fails.
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import vm from 'node:vm';

const root = process.argv[2];
const source = fs.readFileSync(path.join(root, 'dlux/static/dlux/system/js/scanlink_releases.js'), 'utf8');
let passed = 0;

function page(answer) {
    const listeners = {};
    const posts = [];
    const errors = [];
    const toggle = {
        checked: false,
        defaultChecked: false,
        closest: (selector) => (selector === '[name="scanlink_enabled"]' ? toggle : null),
    };
    const document = {
        addEventListener: (type, handler) => { (listeners[type] ||= []).push(handler); },
        querySelector: () => null,
        querySelectorAll: () => [],
    };
    class FormData {
        constructor() { this.values = {}; }
        append(key, value) { this.values[key] = value; }
    }
    const fetch = async (url, options) => {
        posts.push({ url, enabled: options.body.values.enabled });
        if (answer === 'network') throw new TypeError('offline');
        return { json: async () => answer };
    };
    const window = { DLUX_STRINGS: {}, dluxNotify: { error: (message) => errors.push(message) } };
    vm.runInContext(source, vm.createContext({ window, document, fetch, FormData, console }));
    const change = async (isTrusted) => {
        for (const handler of listeners.change || []) handler({ target: toggle, isTrusted });
        await new Promise((resolve) => setTimeout(resolve, 0));
    };
    return { toggle, posts, errors, change };
}

{
    const { toggle, posts, change } = page({ ok: true, enabled: true });
    toggle.checked = true;
    await change(false);
    assert.equal(posts.length, 0, 'a synthetic change event posted');
    passed += 1;
}

{
    const { toggle, posts, change } = page({ ok: true, enabled: false });
    toggle.checked = false;
    await change(true);
    assert.equal(posts.length, 0, 'a change back to the saved state posted');
    passed += 1;
}

{
    const { toggle, posts, change } = page({ ok: true, enabled: true });
    toggle.checked = true;
    await change(true);
    assert.deepEqual(posts, [{ url: '/scanlink/toggle/', enabled: 'true' }]);
    assert.equal(toggle.defaultChecked, true, 'the saved state did not follow the answer');
    await change(true);
    assert.equal(posts.length, 1, 'the same state posted twice');
    passed += 1;
}

for (const answer of [{ ok: false }, 'network']) {
    const { toggle, posts, errors, change } = page(answer);
    toggle.checked = true;
    await change(true);
    assert.equal(posts.length, 1);
    assert.equal(toggle.checked, false, 'a failed post left the switch on');
    assert.equal(errors.length, 1, 'a failed post said nothing');
    passed += 1;
}

process.stdout.write(JSON.stringify({ passed }));
