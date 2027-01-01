import { test } from 'node:test';
import assert from 'node:assert/strict';
import { setupBrowser, stubFetch, mount, tick } from './helpers.js';

setupBrowser();
const { default: settings } = await import('../www/js/settings.js');

const SAVED = {type: 'phoenix', address: '192.0.2.10', port: 9981, username: 'viewer', has_password: true,
    has_fetch_login: true, saved: true};
const settle = async () => {
    await new Promise((resolve) => setTimeout(resolve, 0));
    await tick();
};

async function open(replies = {}) {
    const calls = stubFetch((path, params, options) => {
        const key = (options.method || 'GET') + ' ' + path;
        return replies[key] ?? (key === 'GET settings' ? SAVED : {});
    });
    const page = mount(settings().settingsElement);
    await settle();
    return {calls, ...page};
}

test('shows what is saved, but no password', async () => {
    const page = await open();
    assert.equal(page.root.querySelector('#address').value, '192.0.2.10');
    assert.equal(page.root.querySelector('#password').value, '');
    assert.match(page.root.querySelector('#password').placeholder, /leave blank/);
    page.unmount();
});

test('finds a box and fills in its address', async () => {
    const found = [{address: '192.0.2.20', port: 9981, name: 'Tvheadend', version: '4.3'}];
    const page = await open({'POST settings/find': {found, network: '192.0.2.0/24'}});
    await page.vm.find();
    await tick();
    // the only one found is filled in without a click
    assert.equal(page.root.querySelector('#address').value, '192.0.2.20');
    page.vm.found = [];
    await tick();
    assert.match(page.root.textContent, /No box found on 192\.0\.2\.0\/24/);
    page.unmount();
});

test('with more than one box found, the one clicked is filled in', async () => {
    const found = ['192.0.2.20', '192.0.2.30'].map((address) => ({address, port: 9981, name: 'Tvheadend', version: '4.3'}));
    const page = await open({'POST settings/find': {found, network: '192.0.2.0/24'}});
    await page.vm.find();
    await tick();
    assert.equal(page.root.querySelector('#address').value, '192.0.2.10');
    page.root.querySelectorAll('.found')[1].click();
    await tick();
    assert.equal(page.root.querySelector('#address').value, '192.0.2.30');
    page.unmount();
});

test('shows each step of a test', async () => {
    const result = {ok: false, error: 'WRONG_LOGIN', message: 'The username or password is not right',
        steps: {reached: true, login: false, channels: false, record: false}};
    // (the stub's envelope, as the result has an `ok` of its own)
    const page = await open({'POST settings/test': {ok: true, json: result}});
    page.root.querySelector('#test').click();
    await settle();
    assert.match(page.root.textContent, /Box found: yes/);
    assert.match(page.root.textContent, /Login accepted: no/);
    assert.match(page.root.textContent, /not right/);
    page.unmount();
});

test('saves, then forgets the typed password', async () => {
    const page = await open({'POST settings': SAVED});
    page.vm.form.password = 'typed';
    await page.vm.save();
    await tick();
    assert.equal(page.calls.at(-1).body.password, 'typed');
    assert.equal(page.vm.form.password, '');
    assert.match(page.root.textContent, /Saved/);
    page.unmount();
});

test('says why something failed', async () => {
    const page = await open({'POST settings': {ok: false, status: 422, json: {error: 'No answer'}}});
    await page.vm.save();
    await tick();
    assert.match(page.root.querySelector('.alert-danger').textContent, /No answer/);
    globalThis.fetch = async () => { throw new Error('offline'); };
    await page.vm.runTest();
    assert.equal(page.vm.error, 'The server could not be reached');
    page.unmount();
});

test('a Fetch box asks for its own login', async () => {
    const page = await open({'GET settings': {...SAVED, type: 'fetch', fetch_address: '', fetch_port: 49152}});
    assert.ok(page.root.querySelector('#code'));
    assert.equal(page.root.querySelector('#username'), null);
    assert.equal(page.root.querySelector('#address').required, false);
    assert.ok(page.root.querySelector('#test'), 'can be tested, as a Phoenix box can');
    page.unmount();
});

test('finds a Fetch box and saves its address and port', async () => {
    const found = [{address: '192.0.2.20', port: 49152, name: 'STB 192.0.2.20', version: 'DMS'}];
    const saved = {type: 'fetch', address: '', port: 9981, fetch_address: '', fetch_port: 49152, fetch_seen: '192.0.2.9'};
    const page = await open({'GET settings': saved, 'POST settings': saved,
        'POST settings/find': {found, network: '192.0.2.0/24'}});
    await page.vm.find();
    await Vue.nextTick();
    assert.equal(page.calls.at(-1).body.type, 'fetch');
    assert.equal(page.vm.form.fetch_address, '192.0.2.20');
    assert.equal(page.root.querySelector('#address').value, '192.0.2.20');
    assert.match(page.root.querySelector('.found').textContent, /STB 192\.0\.2\.20/);
    await page.vm.save();
    assert.deepEqual([page.calls.at(-1).body.address, page.calls.at(-1).body.port], ['192.0.2.20', 49152]);
    page.vm.form.type = 'phoenix';
    await Vue.nextTick();
    assert.equal(page.vm.found, null);
});

test('a Fetch connection is tested, showing the steps tried', async () => {
    const test = {ok: true, steps: {login: true, channels: true, reached: false}, name: '', channels: 12,
        message: 'No Fetch box answered at 192.0.2.9'};
    const page = await open({'GET settings': {type: 'fetch', fetch_address: '', fetch_port: 49152},
        'POST settings/test': {ok: true, json: test}});
    await page.vm.runTest();
    await Vue.nextTick();
    assert.equal(page.calls.at(-1).body.type, 'fetch');
    assert.equal(page.root.querySelectorAll('ul li.text-success, ul li.text-danger').length, 3);
    assert.match(page.root.textContent, /12 channels/);
    page.unmount();
});

test('pairs with the code on the TV', async () => {
    const page = await open({'POST settings/pair': {result: 'paired', version: '2026.01.31 build 7'}});
    assert.equal(page.root.querySelector('#pairCode'), null, 'no code asked for yet');
    page.root.querySelector('#showCode').click();
    await settle();
    page.vm.code = ' 123456 ';
    await tick();
    page.root.querySelector('#pair').click();
    await settle();
    assert.deepEqual(page.calls.at(-1).body, {code: '123456'});
    assert.match(page.root.querySelector('.alert-success').textContent, /Phoenix 2026\.01\.31 build 7/);
    assert.equal(page.root.querySelector('#pairCode'), null);
    assert.match(page.root.querySelector('#showCode').textContent, /Pair again/);
    page.vm.form.address = '192.0.2.99';
    await tick();
    assert.equal(page.root.querySelector('.pairing'), null, 'only with the box saved');
    page.unmount();
});

test('says why the box was not paired', async () => {
    const refused = (error) => ({ok: false, status: 502, json: {error}});
    const page = await open({'POST settings/pair/start': refused('The box is in standby.'),
        'POST settings/pair': refused('That code is not right.')});
    await page.vm.showCode();
    assert.equal(page.vm.error, 'The box is in standby.');
    assert.equal(page.vm.codeShown, false);
    await page.vm.pair();
    assert.equal(page.vm.error, 'That code is not right.');
    page.unmount();
});

test('asks for the network when the home network is not known', async () => {
    const page = await open({'POST settings/find': {found: [], network: ''}});
    await page.vm.find();
    await tick();
    assert.ok(page.root.querySelector('#whichNetwork'));
    page.unmount();
});

test('says where each login comes from, and leads to the app once saved', async () => {
    const replies = {'POST settings': SAVED, 'GET settings': {...SAVED, fetch_address: '', fetch_port: 49152}};
    const page = await open(replies);
    replies['GET settings'] = {...SAVED, type: 'fetch', fetch_address: '', fetch_port: 49152};
    assert.match(page.root.querySelector('#whichLogin').textContent, /admin/);
    page.vm.form.type = 'fetch';
    await tick();
    assert.match(page.root.querySelector('#whereCode').textContent, /Device Info/);
    assert.equal(page.root.querySelector('#openApp'), null);
    await page.vm.save();
    await tick();
    assert.equal(page.root.querySelector('#openApp').getAttribute('href'), 'index.html');
    page.unmount();
});

test('offers a box of the other type when there is none of the type chosen', async () => {
    const others = [{address: '192.0.2.20', port: 9981, name: 'Tvheadend', version: '4.3'}];
    const page = await open({'GET settings': {type: 'fetch', address: '', port: 9981, fetch_address: '', fetch_port: 49152},
        'POST settings/find': {found: [], others, network: '192.0.2.0/24'}});
    await page.vm.find();
    await tick();
    assert.match(page.root.querySelector('#otherType').textContent, /moved to Phoenix/);
    assert.doesNotMatch(page.root.textContent, /No box found/);
    page.root.querySelector('.use-other').click();
    await settle();
    assert.equal(page.vm.form.type, 'phoenix');
    assert.equal(page.root.querySelector('#address').value, '192.0.2.20');
    assert.ok(page.root.querySelector('#username'));
    assert.equal(page.root.querySelector('#otherType'), null);
    page.unmount();
});
