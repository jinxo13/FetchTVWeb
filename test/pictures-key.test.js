import { test } from 'node:test';
import assert from 'node:assert/strict';
import { setupBrowser, stubFetch, mount, tick } from './helpers.js';

setupBrowser();
const { default: picturesKey } = await import('../www/js/pictures-key.js');
const { default: guideSource } = await import('../www/js/guide-source.js');

const settle = async () => {
    for (let i = 0; i < 3; i++) {
        await new Promise((resolve) => setImmediate(resolve));
        await tick();
    }
};

async function open(component, replies = {}, info = {available: true, can_set_key: true, pictures: false}) {
    const calls = stubFetch((path, params, options) => replies[(options.method || 'GET') + ' ' + path] ?? info);
    const page = mount(component);
    await settle();
    return {calls, ...page};
}

const type = async (page, id, value) => {
    const field = page.root.querySelector(id);
    field.value = value;
    field.dispatchEvent(new Event('input'));
    await tick();
};

test('saves a key, and shows a sample poster', async () => {
    const page = await open(picturesKey().picturesKeyElement, {'POST settings/pictures': {result: 'saved'}});
    await type(page, '#tmdbKey', ' a-made-up-key-0123 ');
    page.root.querySelector('#saveKey').click();
    await settle();
    assert.deepEqual(page.calls.at(-1).body, {key: 'a-made-up-key-0123'});
    assert.equal(page.root.querySelector('#tmdbKey').value, '');
    assert.match(page.root.querySelector('img').getAttribute('src'), /^artwork\?kind=poster/);
    page.root.querySelector('img').dispatchEvent(new Event('error'));
    await tick();
    assert.equal(page.root.querySelector('img'), null);
    page.unmount();
});

test('says why a key was not saved', async () => {
    const page = await open(picturesKey().picturesKeyElement,
        {'POST settings/pictures': {ok: false, status: 422, json: {error: 'TMDB does not accept that key'}}});
    await type(page, '#tmdbKey', 'a-made-up-key-0123');
    await page.vm.save();
    await tick();
    assert.match(page.root.querySelector('.alert-danger').textContent, /does not accept/);
    globalThis.fetch = async () => { throw new Error('offline'); };
    await page.vm.save();
    assert.equal(page.vm.error, 'The server could not be reached');
    page.vm.key = '';
    assert.equal(await page.vm.save(), undefined);
    await page.vm.load();
    assert.equal(page.vm.error, 'The server could not be reached');
    page.unmount();
});

test('an older picture service is set up on the server', async () => {
    const page = await open(picturesKey().picturesKeyElement, {}, {available: true, can_set_key: false});
    assert.match(page.root.querySelector('#keyOnServer').textContent, /setup\.sh/);
    assert.equal(page.root.querySelector('#tmdbKey'), null);
    page.unmount();
});

test('adds and stops the listings of IPTV channels', async () => {
    const info = {available: true, for_phoenix: true, guide: 'Area', guides: ['Area'], can_change: true,
        iptv: 'tv.example.lan', pictures: true};
    const page = await open(guideSource().guideSourceElement, {'POST settings/guide': {...info, iptv: ''}}, info);
    assert.match(page.root.querySelector('#iptv').textContent, /now from tv\.example\.lan/);
    await page.vm.addIptv();  // nothing typed: nothing sent
    assert.equal(page.calls.length, 1);
    await type(page, '#iptvUrl', 'http://tv.example.lan/epg');
    page.root.querySelector('#addIptv').click();
    await settle();
    assert.deepEqual(page.calls.at(-1).body, {action: 'iptv', url: 'http://tv.example.lan/epg'});
    assert.equal(page.root.querySelector('#stopIptv'), null);
    page.vm.source = info;
    await tick();
    page.root.querySelector('#stopIptv').click();
    await settle();
    assert.deepEqual(page.calls.at(-1).body, {action: 'iptv-none'});
    page.unmount();
});
