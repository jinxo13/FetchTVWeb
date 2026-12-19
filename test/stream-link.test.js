import { test, afterEach } from 'node:test';
import assert from 'node:assert/strict';
import { setupBrowser, stubFetch, mount, tick } from './helpers.js';

setupBrowser();
const { streamLinkElement, LINK_FRESH_MSEC } = (await import('../www/js/components/stream-link.js')).default();
const LINK = 'https://tv.example.lan/ts?terminal_id=t1&recording_id=5&expires=1&token=abc';

let view;
afterEach(() => { view?.unmount(); view = null; });
const link = () => view.root.querySelector('a.stream-link');
const settle = async () => { await new Promise((resolve) => setTimeout(resolve, 0)); await tick(); };

test('the signed link is fetched when the pointer reaches it, so a right-click can copy it', async () => {
    const calls = stubFetch(() => ({ url: 'stream?x', player_url: LINK }));
    view = mount(streamLinkElement, { terminalId: 't1', recordingId: 5 });
    assert.equal(link().getAttribute('href'), '#');
    link().dispatchEvent(new window.Event('mouseenter'));
    await settle();
    assert.equal(link().getAttribute('href'), LINK);
    assert.deepEqual(calls, [{ path: 'stream_info', params: { terminal_id: 't1', recording_id: '5' } }]);
    link().dispatchEvent(new window.Event('focus'));
    await settle();
    assert.equal(calls.length, 1, 'a fresh link is not fetched again');
});

test('an old link is fetched again', async () => {
    const calls = stubFetch(() => ({ player_url: LINK }));
    view = mount(streamLinkElement, { terminalId: 't1', recordingId: 5 });
    await view.vm.load();
    view.vm.fetchedAt = Date.now() - LINK_FRESH_MSEC - 1;
    await view.vm.load();
    assert.equal(calls.length, 2);
});

test('clicking copies the link and never follows it', async () => {
    stubFetch(() => ({ player_url: LINK }));
    const copied = [];
    Object.defineProperty(window.navigator, 'clipboard', { configurable: true, value: { writeText: async (t) => copied.push(t) } });
    view = mount(streamLinkElement, { terminalId: 't1', recordingId: 5 });
    const click = new window.MouseEvent('click', { bubbles: true, cancelable: true });
    link().dispatchEvent(click);
    assert.equal(click.defaultPrevented, true, 'following it would download the whole recording');
    await settle();
    assert.deepEqual(copied, [LINK]);
    assert.match(link().title, /Link copied/);
});

test('without a clipboard the link is shown to copy by hand', async () => {
    const shown = [];
    const prompt = globalThis.prompt;
    globalThis.prompt = (message, value) => shown.push(value);
    Object.defineProperty(window.navigator, 'clipboard', { configurable: true, value: { writeText: async () => { throw new Error('not allowed'); } } });
    try {
        view = mount(streamLinkElement, { url: LINK, label: 'Stream link' });
        assert.equal(link().getAttribute('href'), LINK, 'a given link is used as it is');
        assert.match(link().textContent, /Stream link/);
        await view.vm.copy();
        assert.deepEqual(shown, [LINK]);
    } finally {
        globalThis.prompt = prompt;
    }
});

test('a recording the box cannot give says so, and nothing is copied', async () => {
    stubFetch(() => ({ ok: false, status: 502, json: { error: 'no' } }));
    const copied = [];
    Object.defineProperty(window.navigator, 'clipboard', { configurable: true, value: { writeText: async (t) => copied.push(t) } });
    view = mount(streamLinkElement, { terminalId: 't1', recordingId: 5 });
    await view.vm.copy();
    await settle();
    assert.deepEqual(copied, []);
    assert.match(link().title, /could not be made/);
    assert.equal(link().getAttribute('href'), '#');
});
