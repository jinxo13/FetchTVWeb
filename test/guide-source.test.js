import { test } from 'node:test';
import assert from 'node:assert/strict';
import { setupBrowser, stubFetch, mount, tick } from './helpers.js';

setupBrowser();
const { default: guideSource } = await import('../www/js/guide-source.js');

const NONE = {available: true, guide: '', chosen: false, setting: '', changing: false, can_change: true,
    guides: ['Australia: Darwin', 'Australia: Perth']};
const settle = async () => {
    await new Promise((resolve) => setTimeout(resolve, 0));
    await tick();
};

async function open(source, reply = {}) {
    const calls = stubFetch((path, params, options) => options.method === 'POST' ? reply : source);
    const page = mount(guideSource().guideSourceElement);
    await settle();
    return {calls, ...page, find: (selector) => page.root.querySelector(selector)};
}

test('asks for a guide when there is none, and uses the one picked', async () => {
    const page = await open(NONE, {...NONE, guide: 'Australia: Perth', chosen: true});
    assert.ok(page.find('#noGuide'));
    assert.equal(page.find('#useGuide').disabled, true);
    page.vm.picked = 'Australia: Perth';
    await tick();
    page.find('form').dispatchEvent(new Event('submit', {cancelable: true}));
    await settle();
    assert.deepEqual(page.calls.at(-1).body, {action: 'select', guide: 'Australia: Perth'});
    assert.equal(page.find('#noGuide'), null);
    assert.match(page.root.textContent, /In use: Australia: Perth/);
    assert.match(page.root.textContent, /being rebuilt/);
    page.unmount();
});

test('takes another address, and goes back to the setting', async () => {
    const own = {...NONE, guide: 'guide.example.lan', chosen: true, setting: 'Australia: Darwin'};
    const page = await open(own, own);
    assert.match(page.find('#guideUrl').placeholder, /Now from guide\.example\.lan/);
    page.vm.url = ' http://other.example.lan/x.xml ';
    await page.vm.save();
    assert.deepEqual(page.calls.at(-1).body, {action: 'enter', url: 'http://other.example.lan/x.xml'});
    await settle();
    page.find('#guideSetting').click();
    await settle();
    assert.deepEqual(page.calls.at(-1).body, {action: 'setting'});
    page.unmount();
});

test('says when a guide was picked for the user, and suggests one when it is not sure', async () => {
    let page = await open({...NONE, guide: 'Australia: Darwin', picked: true});
    assert.ok(page.find('#guidePicked'));
    page.unmount();
    page = await open({...NONE, suggested: 'Australia: Perth'});
    assert.match(page.find('#guideSuggested').textContent, /Australia: Perth/);
    assert.equal(page.vm.picked, 'Australia: Perth');
    assert.equal(page.find('#useGuide').disabled, false);
    page.unmount();
});

test('says why a guide was not taken', async () => {
    const page = await open(NONE, {ok: false, status: 422, json: {error: 'Not an XMLTV guide'}});
    page.vm.picked = 'Australia: Perth';
    await page.vm.save();
    await tick();
    assert.match(page.find('.alert-danger').textContent, /Not an XMLTV guide/);
    globalThis.fetch = async () => { throw new Error('offline'); };
    await page.vm.save();
    assert.equal(page.vm.error, 'The server could not be reached');
    page.unmount();
});

test('says what to set first, and shows nothing without an enhancer', async () => {
    let page = await open({...NONE, can_change: false});
    assert.ok(page.find('#noAddress'));
    assert.equal(page.find('#guideName'), null);
    page.unmount();
    page = await open({available: false});
    assert.equal(page.find('section'), null);
    page.unmount();
});

test('a Fetch box needs no guide: it is folded away, without a warning', async () => {
    let page = await open({...NONE, for_phoenix: false});
    assert.equal(page.find('details').open, false);
    assert.equal(page.find('.alert-warning'), null);
    page.unmount();
    page = await open({...NONE, for_phoenix: true});
    assert.equal(page.find('details').open, true);
    assert.ok(page.find('#noGuide.alert-warning'));
    assert.equal(page.find('#usePhoenix'), null);
    page.unmount();
    page = await open({...NONE, for_phoenix: true, guide: 'Australia: Perth'});
    assert.ok(page.find('#usePhoenix'));
    page.unmount();
});

test('says how to turn on pictures only when they are known to be off', async () => {
    for (const [pictures, shown] of [[false, true], [true, false], [null, false]]) {
        const page = await open({...NONE, pictures});
        assert.equal(!!page.find('#noPictures'), shown);
        page.unmount();
    }
});

test('looks again when a box is saved', async () => {
    const page = await open(NONE);
    globalThis.dispatchEvent(new Event('box-saved'));
    await settle();
    assert.equal(page.calls.length, 2);
    page.unmount();
});

test('shows where the guide is, and where to add IPTV listings, for a Phoenix box', async () => {
    const guide = {...NONE, for_phoenix: true, guide: 'Australia: Perth'};
    let page = await open({...guide, address: 'http://192.0.2.10:5008'});
    assert.equal(page.find('#guideAddress a').getAttribute('href'), 'http://192.0.2.10:5008/guide.xml');
    assert.equal(page.find('#iptv a').getAttribute('href'), 'http://192.0.2.10:5008/guide');
    page.unmount();
    page = await open({...guide, address: ''});
    assert.equal(page.find('#guideAddress'), null);
    assert.equal(page.root.querySelectorAll('#iptv a').length, 1);
    page.unmount();
    page = await open({...guide, for_phoenix: false, address: 'http://192.0.2.10:5008'});
    assert.equal(page.find('#iptv'), null);
    page.unmount();
});

test('gives the command for the TV, to copy', async () => {
    const page = await open({...NONE, for_phoenix: true, guide: 'Australia: Perth', address: 'http://192.0.2.10:5006',
        phoenix_command: 'ssh root@192.0.2.20 example'});
    assert.equal(page.find('#command').value, 'ssh root@192.0.2.20 example');
    let copied = '';
    Object.defineProperty(navigator, 'clipboard', {configurable: true, value: {writeText: async (text) => { copied = text; }}});
    await page.vm.copy();
    await tick();
    assert.equal(copied, 'ssh root@192.0.2.20 example');
    assert.match(page.find('#copyCommand').textContent, /Copied/);
    delete navigator.clipboard;  // as on a page without https
    await page.vm.copy();
    await tick();
    assert.match(page.find('#copyCommand').textContent, /Selected: press Ctrl\+C/);
    page.unmount();
});

test('a guide of one\'s own is an address alone, with no area to choose', async () => {
    const area = {...NONE, guide: 'Australia: Perth', for_phoenix: true};
    stubFetch(() => area);
    let page = mount(guideSource().guideSourceElement, {ownGuide: true, hidePictures: true});
    await settle();
    assert.equal(page.root.querySelector('#guideName'), null);
    assert.equal(page.root.querySelector('details'), null);  // the step's title says what it is
    assert.ok(page.root.querySelector('#guideUrl'));
    assert.match(page.root.querySelector('#ownGuide').textContent, /Give the address/);
    assert.doesNotMatch(page.root.textContent, /Perth|for your area/);
    page.unmount();
    stubFetch(() => ({...area, guide: 'guide.example.lan'}));
    page = mount(guideSource().guideSourceElement, {ownGuide: true});
    await settle();
    assert.match(page.root.querySelector('#ownGuide').textContent, /comes from guide\.example\.lan/);
    page.unmount();
});
