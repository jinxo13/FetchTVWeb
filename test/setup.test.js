import { test } from 'node:test';
import assert from 'node:assert/strict';
import { setupBrowser, stubFetch, mount, tick } from './helpers.js';

setupBrowser();
const { default: setup } = await import('../www/js/setup.js');

const check = (state, message, more = {}) => ({state, message, fix: null, detail: '', progress: null, ...more});
const step = (id, state, checks = [check(state, id + ' says ' + state)]) =>
    ({id, title: 'Title of ' + id, optional: id !== 'box', state, checks});
const HAVE = {box: 'phoenix', epg: 'setup', pictures: 'enhanced', iptv: 'build'};
const STATUS = {path: 'phoenix', have: HAVE, skipped: [], dispatcharr_url: 'http://192.0.2.10:9191', relay_url: '',
    report: 'FetchTVWeb test\nbox: ok',
    steps: [step('box', 'ok'), step('pictures', 'todo', [check('todo', 'Add a key', {fix: './setup.sh'})]),
        step('guide', 'todo'), step('iptv', 'todo')]};
const settle = async () => {
    for (let i = 0; i < 3; i++) {
        await new Promise((resolve) => setImmediate(resolve));
        await tick();
    }
};

async function open(status = STATUS, replies = {}) {
    const calls = stubFetch((path, params, options) => {
        const key = (options.method || 'GET') + ' ' + path;
        return replies[key] ?? (key === 'GET setup/status' ? status : key === 'GET settings' ? {type: 'phoenix',
            address: '192.0.2.20', port: 9981, username: 'admin', has_password: true} : {available: false});
    });
    const page = mount(setup().setupElement);
    await settle();
    return {calls, ...page};
}

test('shows each step, and opens only what is needed', async () => {
    const page = await open();
    assert.match(page.root.querySelector('#step-box').textContent, /1\. Title of box.*Done/s);
    assert.match(page.root.querySelector('#step-pictures').textContent, /To do · optional.*\.\/setup\.sh/s);
    assert.equal(page.root.querySelector('#address'), null);  // the box works, so its form is closed
    assert.equal(page.root.querySelector('#dispatcharrUrl'), null);  // and IPTV only when asked for
    assert.equal(page.root.querySelector('#needsPhoenix'), null);
    page.root.querySelector('#step-box .toggle').click();
    await settle();
    assert.equal(page.root.querySelector('#address').value, '192.0.2.20');
    page.unmount();
});

test('says IPTV needs Phoenix for a Fetch box', async () => {
    const page = await open({...STATUS, path: 'fetch', have: {...HAVE, box: 'fetch'}, steps: [step('box', 'ok')]});
    assert.equal(page.root.querySelector('#iptv-build'), null);  // only a Phoenix box has these
    assert.ok(page.root.querySelector('#needsPhoenix'));
    page.unmount();
});

test('skips an optional step, and takes it back', async () => {
    const skipped = {...STATUS, skipped: ['pictures'], steps: [step('box', 'ok'), step('pictures', 'skipped')]};
    const page = await open(STATUS, {'POST setup/choices': skipped});
    page.root.querySelector('#step-pictures .skip').click();
    await settle();
    assert.deepEqual(page.calls.at(-1).body, {skipped: ['pictures']});
    assert.match(page.root.querySelector('#step-pictures').textContent, /Skipped/);
    page.root.querySelector('#step-pictures .skip').click();
    await settle();
    assert.deepEqual(page.calls.at(-1).body, {skipped: []});
    page.unmount();
});

test('saves the IPTV addresses, and says why not', async () => {
    const page = await open(STATUS, {'POST setup/choices': {ok: false, status: 400, json: {error: 'Not an address'}}});
    page.root.querySelector('#step-iptv .toggle').click();
    await tick();
    const field = page.root.querySelector('#relayUrl');
    field.value = 'nonsense';
    field.dispatchEvent(new Event('input'));
    page.root.querySelector('#step-iptv form').dispatchEvent(new Event('submit'));
    await settle();
    assert.deepEqual(page.calls.at(-1).body, {dispatcharr_url: 'http://192.0.2.10:9191', relay_url: 'nonsense'});
    assert.match(page.root.querySelector('.alert-danger').textContent, /Not an address/);
    page.unmount();
});

test('shows progress, and looks again until it is done', async (t) => {
    const scanning = {...STATUS, steps: [step('box', 'ok'), step('channels', 'todo',
        [check('todo', 'Testing channel 3 of 8', {progress: {done: 2, total: 8}})]),
        step('guide', 'todo', [check('todo', 'Building', {progress: {done: 0, total: 0}})])]};
    const replies = {};
    t.mock.timers.enable({apis: ['setTimeout']});
    const page = await open(scanning, replies);
    const bar = page.root.querySelector('#step-channels .progress-bar');
    assert.equal(bar.style.width, '25%');
    assert.equal(bar.textContent, '25%');
    assert.ok(page.root.querySelector('#step-guide .progress-bar-animated'));
    replies['GET setup/status'] = STATUS;
    t.mock.timers.tick(3000);
    await settle();
    assert.equal(page.root.querySelector('.progress'), null);
    const asked = page.calls.filter((call) => call.path === 'setup/status').length;
    t.mock.timers.tick(30000);
    await settle();
    assert.equal(page.calls.filter((call) => call.path === 'setup/status').length, asked);
    page.unmount();
});

test('checks again when the box is saved, and says when the server is away', async () => {
    const page = await open();
    globalThis.fetch = async () => { throw new Error('offline'); };
    globalThis.dispatchEvent(new Event('box-saved'));
    await settle();
    assert.match(page.root.querySelector('.alert-danger').textContent, /could not be reached/);
    await page.vm.choose({skipped: []});
    assert.match(page.vm.error, /could not be reached/);
    page.unmount();
});

test('copies the report, or selects it', async () => {
    const page = await open();
    const copied = [];
    Object.defineProperty(globalThis.navigator, 'clipboard',
        {value: {writeText: async (text) => copied.push(text)}, configurable: true});
    await page.vm.copyReport();
    assert.deepEqual(copied, [STATUS.report]);
    assert.equal(page.vm.copyLabel, 'Copied');
    Object.defineProperty(globalThis.navigator, 'clipboard', {value: undefined, configurable: true});
    await page.vm.copyReport();
    assert.match(page.vm.copyLabel, /Selected/);
    page.unmount();
});

test('a change made during a check is checked again after it', async () => {
    const page = await open();
    const asked = () => page.calls.filter((call) => call.path === 'setup/status').length;
    const before = asked();
    const first = page.vm.load();
    await page.vm.load();  // as when the box is saved while a check runs
    await first;
    await settle();
    assert.equal(asked(), before + 2);
    page.unmount();
});

test('says what is chosen, and changes it', async () => {
    const existing = {...STATUS, have: {...HAVE, iptv: 'existing', epg: 'own'}};
    const page = await open(STATUS, {'POST setup/choices': existing});
    assert.equal(page.root.querySelector('#iptv-build').getAttribute('aria-pressed'), 'true');
    page.root.querySelector('#iptv-existing').click();
    await settle();
    assert.deepEqual(page.calls.filter((call) => call.body).at(-1).body, {iptv: 'existing'});
    assert.equal(page.root.querySelector('#iptv-existing').getAttribute('aria-pressed'), 'true');
    assert.equal(page.root.querySelector('#step-iptv .toggle'), null);  // nothing to fill in for it
    page.unmount();
});

test('asks only about the box until it is known', async () => {
    const page = await open({...STATUS, path: '', have: {...HAVE, box: ''}, steps: [step('box', 'todo')]});
    assert.ok(page.root.querySelector('#box-phoenix'));
    assert.equal(page.root.querySelector('#pictures-normal'), null);
    page.unmount();
});
