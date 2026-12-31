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

test('a change goes to its own address, with its own method', async () => {
    const sent = [];
    globalThis.fetch = async (url, options) => { sent.push([options.method, url, options.body, options.keepalive]); return { ok: true, status: 200 }; };
    const box = { terminal_id: '100|AA:BB' };
    await utils.request('delete_recording', { ...box, recording_id: 7 });
    await utils.request('delete_recordings', { ...box, recording_ids: '7,8' });
    await utils.request('cancel_series', { ...box, series_link: 'a/b?c', program_id: '' });
    await utils.request('set_standby', { ...box, standby: 'true' });
    await utils.request('save_position', { ...box, recording_id: 7, position: 61 }, { keepalive: true });
    await utils.request('record_program', { program_id: 5 });
    await utils.request('stop_channel_scan', {});
    await utils.request('boxes');
    const at = 'boxes/100%7CAA%3ABB/';
    assert.deepEqual(sent, [
        ['DELETE', at + 'recordings/7', undefined, undefined],
        ['DELETE', at + 'recordings?recording_ids=7%2C8', undefined, undefined],
        ['DELETE', at + 'series?series_link=a%2Fb%3Fc&program_id=', undefined, undefined],
        ['PUT', at + 'standby', '{"standby":"true"}', undefined],
        ['PUT', at + 'recordings/7/position', '{"position":61}', true],
        ['POST', 'bookings', '{"program_id":5}', undefined],
        ['DELETE', 'channel_scan', undefined, undefined],
        ['GET', 'boxes?', undefined, undefined],
    ]);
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
