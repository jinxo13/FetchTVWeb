import { test } from 'node:test';
import assert from 'node:assert/strict';
import { setupBrowser, stubFetch } from './helpers.js';

setupBrowser();
const utils = (await import('../www/js/utils.js')).default();

test('escapeHtml neutralises markup and quotes', () => {
    assert.equal(utils.escapeHtml('<img src=x onerror="a()">&\'x'), '&lt;img src=x onerror=&quot;a()&quot;&gt;&amp;&#39;x');
    assert.equal(utils.escapeHtml(undefined), '');
    assert.equal(utils.escapeHtml(5), '5');
});

test('getFileSize', () => {
    assert.equal(utils.getFileSize(0), '0 B');
    assert.equal(utils.getFileSize(undefined), '0 B');
    assert.equal(utils.getFileSize(512), '512 B');
    assert.equal(utils.getFileSize(1536), '1.5 kB');
    assert.equal(utils.getFileSize(5 * 1024 ** 3), '5 GB');
    assert.equal(utils.getFileSize(2 * 1024 ** 5), '2048 TB');
});

test('times and dates come from the locale, not from splitting a string', () => {
    const ms = new Date(2026, 11, 17, 18, 5).getTime();
    assert.match(utils.getTime(ms), /^0?6:05\s?(pm|PM)$|^18:05$/);
    assert.equal(utils.getDate(ms), new Date(ms).toLocaleDateString());
    assert.equal(utils.getDateTime(ms), utils.getDate(ms) + ' ' + utils.getTime(ms));
    assert.equal(utils.getDay(ms), 'Thursday');
});

test('request sends a GET with the parameters and logs failures', async () => {
    const calls = stubFetch(() => ({ ok: false, status: 503, json: {} }));
    const logged = [];
    const log = console.log;
    console.log = (m) => logged.push(m);
    try {
        const response = await utils.request('boxes', { a: '1', b: 'x y' });
        assert.equal(response.ok, false);
    } finally {
        console.log = log;
    }
    assert.deepEqual(calls[0], { path: 'boxes', params: { a: '1', b: 'x y' } });
    assert.match(logged[0], /503/);
});

test('displayData opens the JSON from a blob, not a data: URL', () => {
    const opened = [];
    window.open = (url) => opened.push(url);
    URL.createObjectURL = () => 'blob:fake';
    utils.displayData({ a: 1 });
    assert.deepEqual(opened, ['blob:fake']);
});

test('sleep waits', async () => {
    const start = Date.now();
    await utils.sleep(20);
    assert.ok(Date.now() - start >= 15);
});
