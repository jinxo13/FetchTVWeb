import { test, beforeEach } from 'node:test';
import assert from 'node:assert/strict';
import { setupBrowser, stubFetch } from './helpers.js';

setupBrowser();
const { check, show } = (await import('../www/js/app-release.js')).default();
const url = 'https://example.com/releases';
let brand;
beforeEach(() => {
    document.body.innerHTML = '<a class="navbar-brand"></a>';
    brand = document.querySelector('.navbar-brand');
});

test('the app says that it is up to date', () => {
    show(brand, { latest: '2.1.0', url, update: false });
    assert.equal(brand.nextSibling.textContent, 'Up to date');
    assert.equal(brand.nextSibling.tagName, 'SPAN');
});

test('a newer release is linked to', () => {
    show(brand, { latest: '2.2.0', url, update: true });
    const link = brand.nextSibling;
    assert.equal(link.textContent, 'Update available');
    assert.equal(link.getAttribute('href'), url);
    assert.equal(link.title, 'FetchTVWeb 2.2.0');
    assert.equal(link.getAttribute('aria-label'), 'Update available: FetchTVWeb 2.2.0');
});

test('nothing is shown while the newest release is not known', () => {
    for (const release of [null, undefined, {}]) {
        show(brand, release);
    }
    assert.equal(brand.nextSibling, null);
});

test('the server is asked, and no answer shows nothing', async () => {
    stubFetch(() => ({ ok: false, status: 401, json: {} }));
    await check(brand);
    stubFetch(() => { throw new Error('offline'); });
    await check(brand);
    assert.equal(brand.nextSibling, null);
    const calls = stubFetch(() => ({ latest: '2.1.0', url, update: false }));
    await check(brand);
    assert.equal(calls[0].path, 'app_release');
    assert.equal(brand.nextSibling.textContent, 'Up to date');
});
