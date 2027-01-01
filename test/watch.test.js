import { test, beforeEach } from 'node:test';
import assert from 'node:assert/strict';
import { setupBrowser, stubFetch } from './helpers.js';

setupBrowser();
const state = (await import('../www/js/store.js')).default().state;
const watch = (await import('../www/js/watch.js')).default();

const NOW = 1_000_000;
const recording = (over = {}) => ({ id: 5, program_id: 77, terminal_id: 't1', channel_id: '10', record_start: NOW - 1000, record_end: NOW + 60000, ...over });
const box = () => ({ terminal_id: 't1', state: { channel_id: '10' }, current_program: { title: 'News' } });
const instantly = { sleep: async () => {}, now: () => NOW };
const dependencies = (calls) => ({ ...instantly, request: (path, params) => fetch(path + '?' + new URLSearchParams(params)) });

beforeEach(async () => {
    await watch.idle();
    state.player.cleanup = null;
    watch.closePlayer();
    await watch.idle();
    state.player.title = '';
});

test('streamUrl', () => {
    assert.equal(watch.streamUrl('100|AA', 7), 'stream?terminal_id=100%7CAA&recording_id=7');
});

test('findLiveRecording picks the latest recording in progress on the channel of the box', () => {
    const find = (recs, channel = '10') => watch.findLiveRecording(recs, 't1', channel, NOW);
    assert.equal(find([]), null);
    assert.equal(find(null), null);
    assert.equal(find([recording({ id: 1, record_start: NOW - 5000 }), recording({ id: 2 })]).id, 2);
    assert.equal(find([recording({ channel_id: 11 })]), null, 'other channel');
    assert.equal(find([recording({ channel_id: 10 })]).id, 5, 'number or string channel ids match');
    assert.equal(find([recording({ terminal_id: 'other' })]), null, 'other box');
    assert.equal(find([recording({ record_end: NOW - 1 })]), null, 'already finished');
    assert.equal(find([recording({ record_start: NOW + 1 })]), null, 'not started yet');
});

const SIGNED = 'stream?terminal_id=t1&recording_id=3&expires=9&token=ab';

test('watching a recording opens the player on its signed stream, which can be seeked', async () => {
    const calls = stubFetch(() => ({ url: SIGNED, duration: 600, seekable: true }));
    const opening = watch.watchRecording({ id: 3, terminal_id: 't1', name: 'Show', episode_title: 'Pilot' });
    assert.equal(state.player.title, 'Show - Pilot');
    assert.equal(state.player.status, 'Opening the recording...');
    assert.equal(state.player.open, true);
    await opening;
    assert.equal(state.player.src, SIGNED);
    assert.deepEqual(state.player.seek, { url: SIGNED, duration: 600, offset: 0, breaks: [] });
    assert.equal(state.player.live, false);
    assert.equal(state.player.status, '');
    assert.deepEqual(calls[0], { path: 'stream_info', params: { terminal_id: 't1', recording_id: '3' } });
});

test('a recording that cannot be seeked, or whose details are unavailable, still plays', async () => {
    stubFetch(() => ({ url: SIGNED, duration: null, seekable: false }));
    await watch.watchRecording({ id: 3, terminal_id: 't1', name: 'Movie' });
    assert.equal(state.player.title, 'Movie');
    assert.equal(state.player.src, SIGNED);
    assert.equal(state.player.seek, null);
    stubFetch(() => ({ ok: false, status: 502, json: { error: 'x' } }));
    await watch.watchRecording({ id: 4, terminal_id: 't1', name: 'Movie' });
    assert.equal(state.player.src, 'stream?terminal_id=t1&recording_id=4');
    stubFetch(() => { throw new Error('offline'); });
    await watch.watchRecording({ id: 4, terminal_id: 't1', name: 'Movie' });
    assert.equal(state.player.src, 'stream?terminal_id=t1&recording_id=4');
});

test('a recording closed while it was opening does not start playing', async () => {
    let answer;
    stubFetch(() => new Promise((resolve) => { answer = resolve; }));
    const opening = watch.watchRecording({ id: 3, terminal_id: 't1', name: 'Show' });
    await new Promise((resolve) => setImmediate(resolve));
    watch.closePlayer();
    answer({ url: SIGNED, duration: 600, seekable: true });
    await opening;
    assert.equal(state.player.src, '');
    assert.equal(state.player.seek, null);
});

test('seeking starts the stream again from the new time', async () => {
    stubFetch(() => ({ url: SIGNED, duration: 600, seekable: true }));
    await watch.watchRecording({ id: 3, terminal_id: 't1', name: 'Show' });
    watch.seekTo(90.04);
    assert.equal(state.player.src, SIGNED + '&start=90');
    assert.equal(state.player.seek.offset, 90.04);
    watch.seekTo(9999);
    assert.equal(state.player.src, SIGNED + '&start=599');
    watch.seekTo(-5);
    assert.equal(state.player.src, SIGNED);
    assert.equal(state.player.seek.offset, 0);
    watch.closePlayer();
    assert.equal(state.player.seek, null);
    watch.seekTo(30);  // nothing to seek in
    assert.equal(state.player.src, '');
});

test('seekUrl', () => {
    assert.equal(watch.seekUrl('stream?a=1', 0), 'stream?a=1');
    assert.equal(watch.seekUrl('stream?a=1', 12.345), 'stream?a=1&start=12.3');
});

test('closing the player drops the source so the server stops ffmpeg', () => {
    watch.watchRecording({ id: 3, terminal_id: 't1', name: 'Show' });
    state.player.error = 'x';
    assert.equal(state.player.open, true);
    watch.closePlayer();
    assert.deepEqual([state.player.src, state.player.status, state.player.error], ['', '', '']);
    assert.equal(state.player.open, false, 'and the player window closes');
});

test('live: an existing recording of the program is used without recording again', async () => {
    const calls = stubFetch((path) => {
        if (path === 'active_recordings') return [recording()];
        if (path === 'stream_info') return { url: 'stream?signed=5', duration: null, seekable: false };
        return assert.fail(path);
    });
    assert.equal(await watch.watchLive(box(), dependencies(calls)), true);
    assert.equal(state.player.src, 'stream?signed=5');
    assert.equal(state.player.live, true);
    assert.equal(state.player.seek, null, 'live TV plays from the start of the recording');
    assert.deepEqual(calls.map((c) => c.path), ['active_recordings', 'stream_info']);
    assert.equal(calls[0].params.terminal_id, 't1');
});

test('live: records the current program and waits for the recording to appear', async () => {
    let lookups = 0;
    const calls = stubFetch((path) => {
        if (path === 'send_remote_key') return { result: 'key sent' };
        return ++lookups < 3 ? [] : [recording({ id: 9 })];  // not there on the first two looks
    });
    assert.equal(await watch.watchLive(box(), dependencies(calls)), true);
    assert.equal(state.player.src, 'stream?terminal_id=t1&recording_id=9');
    const record = calls.find((c) => c.path === 'send_remote_key');
    assert.deepEqual(record.params, { terminal_id: 't1', remote_key: 'Record' });
    assert.match(state.player.status, /deleted when you close/);
    assert.deepEqual(state.player.cleanup, { terminal_id: 't1', program_id: 77, recording_id: 9 });
});

test('live: nothing is playing on the box', async () => {
    stubFetch(() => assert.fail('no request expected'));
    const idle = { ...box(), state: { channel_id: '' }, current_program: {} };
    assert.equal(await watch.watchLive(idle, instantly), false);
    assert.match(state.player.error, /not showing a channel/);
    assert.equal(state.player.title, 'Live TV');
    assert.equal(state.player.src, '');
});

test('live: the server refuses to record', async () => {
    stubFetch((path) => (path === 'send_remote_key' ? { ok: false, status: 422, json: { error: 'There is no current program to record' } } : []));
    assert.equal(await watch.watchLive(box(), instantly), false);
    assert.equal(state.player.error, 'There is no current program to record');
    assert.equal(state.player.src, '');
});

test('live: a refusal that is not JSON still gives a message', async () => {
    globalThis.fetch = async (url) => (String(url).startsWith('active_recordings')
        ? { ok: true, json: async () => [] }
        : { ok: false, status: 502, json: async () => { throw new Error('html'); } });
    assert.equal(await watch.watchLive(box(), instantly), false);
    assert.equal(state.player.error, 'Server returned 502');
});

test('live: gives up when the box never starts recording', async () => {
    const calls = stubFetch((path) => (path === 'send_remote_key' ? {} : []));
    assert.equal(await watch.watchLive(box(), dependencies(calls)), false);
    assert.match(state.player.error, /did not start recording/);
    assert.equal(calls.filter((c) => c.path === 'active_recordings').length, 1 + watch.LIVE_POLL_COUNT);
});

test('live: an unavailable list of recordings counts as none', async () => {
    stubFetch((path) => (path === 'active_recordings' ? { ok: false, status: 503, json: {} } : {}));
    assert.equal(await watch.watchLive(box(), instantly), false);
});

test('live: closing the player while waiting stops the lookup and cancels a recording that appears later', async () => {
    let lookups = 0;
    const calls = stubFetch((path) => {
        if (path === 'active_recordings') return ++lookups < 2 ? [] : [recording()];
        return {};
    });
    const deps = { ...dependencies(calls), sleep: async () => watch.closePlayer() };
    assert.equal(await watch.watchLive(box(), deps), false);
    await watch.idle();
    assert.equal(state.player.src, '');
    assert.equal(lookups, 2, 'one lookup from the wait, one to find what to cancel');
    assert.deepEqual(calls.find((c) => c.path === 'cancel_recording').params, { terminal_id: 't1', program_id: '77' });  // as sent in a query string
    assert.deepEqual(calls.find((c) => c.path === 'delete_recording').params, { terminal_id: 't1', recording_id: '5' });
});

test('live: closing the player before the first answer stops the lookup', async () => {
    const calls = stubFetch(() => []);
    const deps = { ...instantly, request: async (path, params) => { watch.closePlayer(); return fetch(path); } };
    assert.equal(await watch.watchLive(box(), deps), false);
    await watch.idle();
    assert.deepEqual(calls.map((c) => c.path), ['active_recordings'], 'nothing was recorded, so nothing to cancel');
});

test('live: closing the player while the record request is sent still cancels the recording', async () => {
    let sent = false;
    const calls = stubFetch((path) => (path === 'active_recordings' ? (sent ? [recording()] : []) : {}));
    const deps = { ...instantly, request: async (path, params) => {
        if (path === 'send_remote_key') { sent = true; watch.closePlayer(); }
        return fetch(path + '?' + new URLSearchParams(params));
    } };
    assert.equal(await watch.watchLive(box(), deps), false);
    await watch.idle();
    assert.equal(state.player.src, '');
    assert.deepEqual(calls.filter((c) => /_recording$/.test(c.path) && c.path !== 'active_recordings').map((c) => c.path), ['cancel_recording', 'delete_recording']);
});

test('live: a refused record request is not cleaned up', async () => {
    const calls = stubFetch((path) => (path === 'send_remote_key' ? { ok: false, status: 422, json: { error: 'no' } } : []));
    const deps = { ...instantly, request: async (path, params) => {
        const response = await fetch(path + '?' + new URLSearchParams(params));
        if (path === 'send_remote_key') watch.closePlayer();
        return response;
    } };
    assert.equal(await watch.watchLive(box(), deps), false);
    await watch.idle();
    assert.equal(calls.some((c) => c.path.endsWith('_recording')), false);
});

test('live: closing the player during the last lookup does not play', async () => {
    let lookups = 0;
    const deps = { ...instantly, request: async (path) => {
        if (path === 'active_recordings' && ++lookups === 1 + watch.LIVE_POLL_COUNT) watch.closePlayer();
        return fetch(path);
    } };
    const calls = stubFetch((path) => (path === 'send_remote_key' ? {} : (lookups >= 1 + watch.LIVE_POLL_COUNT ? [recording()] : [])));
    assert.equal(await watch.watchLive(box(), deps), false);
    await watch.idle();
    assert.equal(state.player.src, '');
    assert.deepEqual(calls.filter((c) => c.path.endsWith('_recording')).map((c) => c.path), ['cancel_recording', 'delete_recording'], 'the recording that did start is removed');
});

test('live: closing the player on the last wait does not play', async () => {
    let waits = 0;
    const calls = stubFetch((path) => (path === 'send_remote_key' ? {} : (waits >= 2 ? [recording()] : [])));
    const deps = { ...dependencies(calls), sleep: async () => { waits++; if (waits === 2) watch.closePlayer(); } };
    assert.equal(await watch.watchLive(box(), deps), false);
    await watch.idle();
    assert.equal(state.player.src, '');
});

// ---- the box is full, and clean-up ----

const failureMessage = (over = {}) => ({ sequence: 200, command: 'RECORD_PROGRAM_FAILURE', terminal_id: 't1', ...over });

test('live: a failure reported by the box is shown at once', async () => {
    let messageCalls = 0;
    const calls = stubFetch((path) => {
        if (path === 'messages') return ++messageCalls === 1 ? [{ sequence: 100, command: 'PONG', terminal_id: 't1' }] : [failureMessage()];
        return path === 'send_remote_key' ? {} : [];
    });
    assert.equal(await watch.watchLive(box(), dependencies(calls)), false);
    assert.match(state.player.error, /could not start a recording/);
    assert.equal(calls.filter((c) => c.path === 'active_recordings').length, 2, 'it did not keep waiting');
    assert.equal(calls.find((c) => c.path === 'messages' && c.params.after === '100') !== undefined, true,
        'only messages after the ones that already existed are considered');
});

test('live: failures that are old, or from another box, are not mine', async () => {
    let messageCalls = 0;
    const calls = stubFetch((path) => {
        if (path === 'messages') {
            return ++messageCalls === 1 ? [{ sequence: 100, command: 'PONG', terminal_id: 't1' }]
                : [failureMessage({ sequence: 50 }), failureMessage({ terminal_id: 'other', sequence: 300 })];
        }
        return path === 'send_remote_key' ? {} : [];
    });
    assert.equal(await watch.watchLive(box(), dependencies(calls)), false);
    assert.match(state.player.error, /did not start recording/, 'it waited the whole time');
});

test('messages that cannot be read count as no failure', async () => {
    const request = async () => { throw new Error('offline'); };
    assert.equal(await watch.latestMessageSequence(request), 0);
    assert.equal(await watch.recordingFailed(request, 't1', 0), false);
    const notList = async () => ({ ok: true, json: async () => ({}) });
    assert.equal(await watch.latestMessageSequence(notList), 0);
    const bad = async () => ({ ok: false, status: 500, json: async () => [] });
    assert.equal(await watch.recordingFailed(bad, 't1', 0), false);
});

test('live: a recording started for the player is cancelled when it closes', async () => {
    const calls = stubFetch((path) => (path === 'send_remote_key' ? {} : (path === 'active_recordings' ? [recording()] : [])));
    // the first look finds nothing, so the app records
    let first = true;
    const deps = { ...dependencies(calls), request: (path, params) => {
        if (path === 'active_recordings' && first) { first = false; return Promise.resolve({ ok: true, json: async () => [] }); }
        return fetch(path + '?' + new URLSearchParams(params));
    } };
    assert.equal(await watch.watchLive(box(), deps), true);
    const cancel = [];
    watch.closePlayer(async (path, params) => { cancel.push([path, params]); return {}; });
    await watch.idle();
    assert.deepEqual(cancel, [['cancel_recording', { terminal_id: 't1', program_id: 77 }],
                              ['delete_recording', { terminal_id: 't1', recording_id: 5 }]]);
    assert.equal(state.player.cleanup, null);
    watch.closePlayer(async () => assert.fail('only once'));
});

test('live: a recording the user chose to keep is left alone', async () => {
    state.player.cleanup = { terminal_id: 't1', program_id: 77, recording_id: 5 };
    state.player.keep = true;
    watch.closePlayer(async () => assert.fail('must not cancel'));
    await watch.idle();
    assert.equal(state.player.cleanup, null);
});

test('live: an existing recording is never cancelled', async () => {
    stubFetch((path) => (path === 'active_recordings' ? [recording()] : (path === 'stream_info' ? { url: 'stream?signed=5', duration: null, seekable: false } : assert.fail(path))));
    assert.equal(await watch.watchLive(box(), instantly), true);
    assert.equal(state.player.cleanup, null);
    watch.closePlayer(async () => assert.fail('must not cancel'));
});

test('opening another video tidies up the previous live recording', async () => {
    state.player.cleanup = { terminal_id: 't1', program_id: 77, recording_id: 5 };
    const calls = stubFetch(() => ({}));
    await watch.watchRecording({ id: 3, terminal_id: 't1', name: 'Show' });
    await watch.idle();
    assert.deepEqual(calls.map((c) => c.path).filter((p) => p !== 'stream_info'), ['cancel_recording', 'delete_recording']);
    assert.equal(state.player.cleanup, null);
});

test('a failed clean-up is only logged, and a failed stop does not prevent the delete', async () => {
    const log = console.log;
    const logged = [];
    const paths = [];
    console.log = (...args) => logged.push(args.join(' '));
    try {
        state.player.cleanup = { terminal_id: 't1', program_id: 77, recording_id: 5 };
        watch.closePlayer(async (path) => {
            paths.push(path);
            throw new Error('offline');
        });
        await watch.idle();
    } finally {
        console.log = log;
    }
    assert.deepEqual(paths, ['cancel_recording', 'delete_recording']);
    assert.match(logged.join('\n'), /Could not stop the live recording: Error: offline/);
    assert.match(logged.join('\n'), /Could not delete the live recording: Error: offline/);
});

// ---- watching a programme from the guide ----

const guideProgram = { title: 'Film', episode_title: '', epg_program_id: 'E7', program_id: 7001 };
const option = { epgChannelId: '42', programId: 7001, channel: { id: 4201 } };

test('findProgramRecording finds the booking of the programme, or a recording on its channel now', () => {
    const find = (recs) => watch.findProgramRecording(recs, 't1', 7001, 4201, NOW);
    assert.equal(find([recording({ id: 1, program_id: '7001', channel_id: '1' })]).id, 1, 'by programme');
    assert.equal(find([recording({ id: 2, program_id: 1, channel_id: 4201 })]).id, 2, 'by channel');
    assert.equal(find([recording({ program_id: 7001, record_start: NOW + 1 })]), null, 'booked but not started');
    assert.equal(find([recording({ program_id: 7001, terminal_id: 'other' })]), null);
});

test('guide: books the programme on its channel, without changing the TV, and plays it', async () => {
    let booked = false;
    const calls = stubFetch((path) => {
        if (path === 'record_program') { booked = true; return { result: 'program recording' }; }
        if (path === 'active_recordings') return booked ? [recording({ id: 9, program_id: 7001, channel_id: 4201 })] : [];
        return [];
    });
    assert.equal(await watch.watchProgram(guideProgram, option, { ...dependencies(calls), box: box() }), true);
    assert.equal(state.player.title, 'Film');
    assert.deepEqual(calls.find((c) => c.path === 'record_program').params, { epg_program_id: 'E7', program_id: '7001', epg_channel_id: '42' });
    assert.equal(calls.some((c) => c.path === 'send_remote_key'), false);
    assert.equal(state.player.src, 'stream?terminal_id=t1&recording_id=9');
    assert.deepEqual(state.player.cleanup, { terminal_id: 't1', program_id: 7001, recording_id: 9 });
});

test('guide: a recording already being made of it is played and left alone', async () => {
    const calls = stubFetch((path) => (path === 'active_recordings' ? [recording({ program_id: 7001 })] : {}));
    assert.equal(await watch.watchProgram(guideProgram, option, { ...dependencies(calls), box: box() }), true);
    assert.equal(calls.some((c) => c.path === 'record_program'), false);
    assert.equal(state.player.cleanup, null);
});

test('guide: closing the player before the booking shows up cancels it when it does', async () => {
    let lookups = 0;
    const calls = stubFetch((path) => {
        if (path === 'active_recordings') return ++lookups < 3 ? [] : [recording({ id: 4, program_id: 7001, channel_id: 4201 })];
        return {};
    });
    const deps = { ...dependencies(calls), box: box(), sleep: async () => watch.closePlayer() };
    assert.equal(await watch.watchProgram(guideProgram, option, deps), false);
    await watch.idle();
    assert.deepEqual(calls.find((c) => c.path === 'delete_recording').params, { terminal_id: 't1', recording_id: '4' });
});

test('guide: without a box there is nothing to record on', async () => {
    stubFetch(() => assert.fail('no request expected'));
    state.boxes = {};
    assert.equal(await watch.watchProgram(guideProgram, option, instantly), false);
    assert.match(state.player.error, /No Fetch box/);
});

// ---- the computer's own player ----

test('own player: a recording opens as a playlist, and the page\'s player stays closed', async () => {
    const opened = [];
    state.ownPlayer = true;
    try {
        stubFetch(() => assert.fail('no request expected'));
        await watch.watchRecording({ id: 3, terminal_id: 't1', name: 'Show' }, { open: (url) => opened.push(url) });
        assert.deepEqual(opened, ['play.m3u?terminal_id=t1&recording_id=3']);
        assert.equal(state.player.open, false);
        assert.equal(state.player.src, '');
    } finally {
        state.ownPlayer = false;
    }
});

test('own player: live TV opens the growing recording there, and closing the panel removes it', async () => {
    const opened = [];
    state.ownPlayer = true;
    try {
        const calls = stubFetch((path) => (path === 'send_remote_key' ? {} : (path === 'active_recordings' ? [recording()] : [])));
        let first = true;
        const deps = { ...dependencies(calls), open: (url) => opened.push(url), request: (path, params) => {
            if (path === 'active_recordings' && first) { first = false; return Promise.resolve({ ok: true, json: async () => [] }); }
            return fetch(path + '?' + new URLSearchParams(params));
        } };
        const watching = watch.watchLive(box(), deps);
        assert.equal(state.player.external, true, 'the small panel shows from the start');
        assert.equal(await watching, true);
        assert.deepEqual(opened, ['play.m3u?terminal_id=t1&recording_id=5']);
        assert.equal(state.player.playlist, opened[0]);
        assert.equal(state.player.src, '', 'nothing plays in the page');
        assert.equal(calls.some((c) => c.path === 'stream_info'), true, 'it waits until the box has data for it');
        assert.match(state.player.status, /Close this when you have finished watching/);
        const cancel = [];
        watch.closePlayer(async (path, params) => { cancel.push(path); return {}; });
        await watch.idle();
        assert.deepEqual(cancel, ['cancel_recording', 'delete_recording']);
        assert.equal(state.player.external, false);
    } finally {
        state.ownPlayer = false;
    }
});

test('own player: a programme already being recorded is opened and left alone', async () => {
    state.ownPlayer = true;
    try {
        stubFetch((path) => (path === 'active_recordings' ? [recording()] : (path === 'stream_info' ? { url: 'stream?signed=5', duration: null, seekable: false } : assert.fail(path))));
        assert.equal(await watch.watchLive(box(), { ...instantly, open: () => {} }), true);
        assert.equal(state.player.cleanup, null);
        assert.match(state.player.status, /already being recorded/);
    } finally {
        state.ownPlayer = false;
    }
});

test('own player: a channel that needs no recording opens there, and the page\'s player closes', async () => {
    const opened = [];
    Object.assign(state.player, { open: true, src: 'live?channel_id=4', channel: true });
    state.ownPlayer = true;
    try {
        const request = () => assert.fail('no request expected');
        assert.equal(await watch.watchChannel(5, 'Example One', { request, open: (url) => opened.push(url) }), true);
        assert.deepEqual(opened, ['live.m3u?channel_id=5']);
        assert.equal(state.player.open, false);
        assert.equal(state.player.src, '');
    } finally {
        state.ownPlayer = false;
    }
});

test('the playlist is opened through a link, so the browser hands it to the player', () => {
    let clicked = '';
    const click = window.HTMLAnchorElement.prototype.click;
    window.HTMLAnchorElement.prototype.click = function () { clicked = this.getAttribute('href'); };
    try {
        assert.equal(watch.openInOwnPlayer('t1', 9), 'play.m3u?terminal_id=t1&recording_id=9');
        assert.equal(clicked, 'play.m3u?terminal_id=t1&recording_id=9');
        assert.equal(document.querySelectorAll('a').length, 0, 'the link is removed again');
    } finally {
        window.HTMLAnchorElement.prototype.click = click;
    }
});

// ---- the box takes a booking but never records it ----

function neverRecorded(existing) {
    let listed = existing;
    return stubFetch((path) => {
        if (path === 'active_recordings') {
            const answer = listed ? [recording()] : [];
            listed = true;
            return answer;
        }
        if (path === 'stream_info') return { ok: false, status: 502, json: { error: 'cannot be read' } };
        return {};
    });
}

test('live: one the user chose to keep while waiting is left alone, readable or not', async () => {
    const calls = neverRecorded(false);
    let waits = 0;
    const sleep = async () => { if (++waits === 3) state.player.keep = true; };
    assert.equal(await watch.watchLive(box(), { ...instantly, sleep }), false);
    assert.equal(state.player.error, watch.KEPT_UNREAD);
    watch.closePlayer();
    await watch.idle();
    assert.equal(calls.some((c) => c.path === 'cancel_recording' || c.path === 'delete_recording'), false);
});

// ---- only a recording made for the player may be deleted ----

/** The box's list as each look finds it (the last one from then on); returns what was sent */
function lists(...answers) {
    return stubFetch((path) => {
        if (path === 'active_recordings') return answers.length > 1 ? answers.shift() : answers[0];
        if (path === 'stream_info') return { url: 'stream?signed=5', duration: null, seekable: false };
        return path === 'messages' ? [] : {};
    });
}
const removals = (calls) => calls.filter((c) => ['cancel_recording', 'delete_recording'].includes(c.path))
    .map((c) => c.params.recording_id || c.params.program_id);
const booked = (over = {}) => recording({ id: 8, program_id: 80, record_start: NOW + 1, ...over });
const begun = (over = {}) => booked({ record_start: NOW - 500, ...over });

test('live: a booking that starts just after the check is played, never deleted', async () => {
    const calls = lists([booked()], [begun()]);
    assert.equal(await watch.watchLive(box(), instantly), true);
    assert.equal(state.player.cleanup, null, 'there is nothing to keep or delete');
    watch.closePlayer();
    await watch.idle();
    assert.deepEqual(removals(calls), []);
});

test('live: with a booking and ours both running, ours is played and removed', async () => {
    const calls = lists([booked()], [begun(), recording()]);
    assert.equal(await watch.watchLive(box(), instantly), true);
    watch.closePlayer();
    await watch.idle();
    assert.deepEqual(removals(calls), ['77', '5']);
});

test('live: closing early removes only what was asked for, not a booking that started', async () => {
    for (const [then, removed] of [[[begun()], []], [[begun(), recording()], ['77', '5']]]) {
        const calls = lists([booked()], then);
        const sleep = async () => { if (state.player.open) watch.closePlayer(); };
        assert.equal(await watch.watchLive(box(), { ...instantly, sleep }), false);
        await watch.idle();
        assert.deepEqual(removals(calls), removed);
    }
});

test('live: nothing is recorded or deleted when the recordings cannot be listed', async () => {
    const offline = async (path) => { if (path === 'active_recordings') throw new Error('offline'); return fetch(path); };
    for (const deps of [instantly, { ...instantly, request: offline }]) {
        const calls = lists({ ok: false, status: 503, json: { error: 'unavailable' } }, [recording()]);
        assert.equal(await watch.watchLive(box(), deps), false);
        assert.equal(state.player.error, watch.CANNOT_LIST);
        watch.closePlayer();
        await watch.idle();
        assert.equal(calls.some((c) => c.path === 'send_remote_key'), false);
        assert.deepEqual(removals(calls), []);
    }
});

test('live: a look that fails while waiting is tried again', async () => {
    lists([], { ok: false, status: 503, json: { error: 'unavailable' } }, [recording()]);
    assert.equal(await watch.watchLive(box(), instantly), true);
    assert.equal(state.player.cleanup.recording_id, 5);
});

test('live: a recording the box never writes is given up on, stopped and deleted', async () => {
    const calls = neverRecorded(false);
    assert.equal(await watch.watchLive(box(), instantly), false);
    await watch.idle();
    assert.equal(calls.filter((c) => c.path === 'stream_info').length, watch.READY_POLL_COUNT);
    assert.equal(state.player.error, watch.NOT_RECORDING);
    assert.equal(state.player.src, '', 'nothing is played');
    assert.equal(state.player.cleanup, null);
    assert.deepEqual(calls.map((c) => c.path).filter((p) => ['cancel_recording', 'delete_recording'].includes(p)),
        ['cancel_recording', 'delete_recording']);
});

test('live: one that was already being recorded is only reported, never removed', async () => {
    const calls = neverRecorded(true);
    assert.equal(await watch.watchLive(box(), instantly), false);
    await watch.idle();
    assert.equal(state.player.error, watch.NOT_RECORDING);
    assert.equal(calls.some((c) => c.path === 'cancel_recording' || c.path === 'delete_recording'), false);
});

test('own player: nothing is opened when the box never writes the recording', async () => {
    const opened = [];
    state.ownPlayer = true;
    try {
        neverRecorded(false);
        assert.equal(await watch.watchLive(box(), { ...instantly, open: (url) => opened.push(url) }), false);
        assert.deepEqual(opened, []);
        assert.equal(state.player.error, watch.NOT_RECORDING);
    } finally {
        state.ownPlayer = false;
    }
});

test('live: closing the player while waiting for data stops the wait', async () => {
    const calls = neverRecorded(false);
    let polls = 0;
    const deps = { ...instantly, sleep: async () => { if (++polls === 20) watch.closePlayer(async () => ({})); } };
    assert.equal(await watch.watchLive(box(), deps), false);
    await watch.idle();
    assert.ok(calls.filter((c) => c.path === 'stream_info').length < watch.READY_POLL_COUNT);
    assert.equal(state.player.error, '');
});

test('a channel of a Phoenix box is played from its link, or says why not', async () => {
    const reply = (ok, json) => async () => ({ok, status: ok ? 200 : 502, json: async () => json});
    assert.equal(await watch.watchChannel(5, 'Example One', {request: reply(true, {url: 'live?channel_id=5'})}), true);
    assert.equal(state.player.src, 'live?channel_id=5');
    assert.equal(state.player.live, true);
    assert.equal(await watch.watchChannel(5, 'Example One', {request: reply(false, {error: 'Tuners busy'})}), false);
    assert.equal(state.player.error, 'Tuners busy');
    assert.equal(await watch.watchChannel(5, 'Example One', {request: async () => { throw new Error('offline'); }}), false);
    watch.closePlayer();
});

test('on a Phoenix box, watching what is on now tunes to the channel and records nothing', async () => {
    const asked = [];
    const request = async (path) => {
        asked.push(path);
        return {ok: true, status: 200, json: async () => ({url: 'live?channel_id=5'})};
    };
    const phoenixBox = {terminal_id: 'phoenix', capabilities: {live: true}};
    await watch.watchProgram({title: 'News'}, {channel: {id: 5}}, {box: phoenixBox, request});
    assert.deepEqual(asked, ['live_info']);
    assert.equal(state.player.src, 'live?channel_id=5');
    watch.closePlayer();
});

test('keeps what has been played, the latest first', async () => {
    state.played = [];
    const watch = (await import('../www/js/watch.js')).default();
    const saved = {played: [{terminal_id: 't', recording_id: '1', position: 100, duration: 1000}]};
    await watch.loadPlayed(async () => ({ok: true, json: async () => saved}));
    assert.equal(state.played.length, 1);
    const play = (id, watched) => {
        state.player.recording = {terminalId: 't', recordingId: id};
        state.player.seek = {duration: 1000};
        state.player.watched = watched;
        watch.savePosition(async () => ({}));
    };
    play('2', 950);
    assert.deepEqual(state.played.map((p) => [p.recording_id, p.position]), [['2', 1000], ['1', 100]]);
    play('1', 10);  // started again, and hardly
    assert.deepEqual(state.played.map((p) => p.recording_id), ['2']);
    await watch.loadPlayed(async () => {
        throw new Error('offline');
    });
    assert.equal(state.played.length, 1);
    state.played = [];
});
