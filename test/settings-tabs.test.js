import { test } from 'node:test';
import assert from 'node:assert/strict';
import { setupBrowser, stubFetch, mount, tick } from './helpers.js';

const dom = setupBrowser();
globalThis.history = dom.window.history;  // as in a browser
const { default: settingsTabs } = await import('../www/js/settings-tabs.js');

async function open(hash = '', guide = {available: false}) {
    dom.reconfigure({url: 'http://192.168.1.10:5002/settings.html' + hash});
    stubFetch((path) => path === 'settings' ? {type: 'fetch'} : guide);
    const page = mount(settingsTabs().settingsTabsElement);
    for (let i = 0; i < 3; i++) {
        await new Promise((resolve) => setImmediate(resolve));
        await tick();
    }
    return page;
}

const hidden = (page, id) => page.root.querySelector('#panel-' + id).style.display === 'none';

test('starts on the box, and changes tabs keeping both loaded', async () => {
    const page = await open();
    assert.deepEqual([hidden(page, 'box'), hidden(page, 'guide')], [false, true]);
    assert.equal(page.root.querySelector('#checkSetup').getAttribute('href'), 'setup.html');
    page.root.querySelector('#tab-guide').click();
    await tick();
    assert.deepEqual([hidden(page, 'box'), hidden(page, 'guide')], [true, false]);
    assert.ok(page.root.querySelector('#typeFetch'));
    assert.equal(globalThis.location.hash, '#guide');
    assert.equal(page.root.querySelector('#tab-guide').getAttribute('aria-current'), 'page');
    page.unmount();
});

test('opens on the tab in the address, and says why it is empty', async () => {
    const page = await open('#guide');
    assert.equal(hidden(page, 'guide'), false);
    assert.match(page.root.querySelector('#noEnhancer').textContent, /setup\.sh/);
    page.unmount();
});
