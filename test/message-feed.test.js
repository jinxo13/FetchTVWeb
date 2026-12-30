import { test } from 'node:test';
import assert from 'node:assert/strict';

const { createFeed, handleMessage } = (await import('../www/js/message-feed.js')).default();

const msg = (sequence, over = {}) => ({ sequence, time: 100, group: 'STATE', command: 'PLAYING', terminal_id: 't1', message: {}, ...over });

/** A feed against a server whose kept messages are `server.kept`; it fails while `server.down` is set */
function feedFor(server) {
    const seen = { processed: [], reloads: 0, asked: [] };
    const request = async (path, params) => {
        seen.asked.push(params);
        if (server.down) {
            throw new Error('offline');
        }
        let after = Number(params.after ?? 0);
        if (after > Math.max(0, ...server.kept.map((m) => m.sequence))) {
            after = 0;  // as app.py: the numbering began again, so all that are kept
        }
        const list = server.kept.filter((m) => m.sequence > after);
        return { ok: true, json: async () => list };
    };
    const feed = createFeed({
        request,
        processMessage: (m) => seen.processed.push(m.sequence),
        reload: () => seen.reloads++,
        log: () => {},
    });
    return { feed, seen };
}

test('the first poll only notes where the messages are: the page loads everything as it opens', async () => {
    const server = { kept: [msg(1), msg(2), msg(3)] };
    const { feed, seen } = feedFor(server);
    await feed.poll();
    assert.equal(feed.last, 3);
    assert.deepEqual(seen.processed, []);
    assert.equal(seen.reloads, 0);
});

test('messages in the same second are all taken, in order, each once', async () => {
    const server = { kept: [msg(1)] };
    const { feed, seen } = feedFor(server);
    await feed.poll();
    server.kept.push(msg(2), msg(3));
    await feed.poll();
    await feed.poll();
    assert.deepEqual(seen.processed, [2, 3]);
    assert.deepEqual(seen.asked.slice(1), [{ after: 1 }, { after: 3 }]);
    assert.equal(seen.reloads, 0);
});

test('a missed sequence reloads everything and carries on from the newest', async () => {
    const server = { kept: [msg(1)] };
    const { feed, seen } = feedFor(server);
    await feed.poll();
    server.kept = [msg(3), msg(4)];  // 2 fell out of the kept messages
    await feed.poll();
    assert.equal(seen.reloads, 1);
    assert.deepEqual(seen.processed, [], 'the reload covers them');
    assert.equal(feed.last, 4);
    server.kept.push(msg(5));
    await feed.poll();
    assert.deepEqual(seen.processed, [5]);
});

test('a server that restarted, its numbering begun again at 1, is a gap too', async () => {
    const server = { kept: [msg(40)] };
    const { feed, seen } = feedFor(server);
    await feed.poll();
    server.kept = [msg(1), msg(2)];
    await feed.poll();
    assert.equal(seen.reloads, 1);
    assert.deepEqual(seen.processed, []);
    assert.equal(feed.last, 2);
});

test('polling that works again after failing reloads everything, asked from the start', async () => {
    const server = { kept: [msg(1)] };
    const { feed, seen } = feedFor(server);
    await feed.poll();
    server.down = true;
    await feed.poll();
    await feed.poll();
    assert.equal(seen.reloads, 0);
    server.down = false;
    server.kept = [msg(1), msg(2)];
    await feed.poll();
    assert.equal(seen.reloads, 1);
    assert.deepEqual(seen.asked.at(-1), {}, 'all that are kept, as the numbering may have begun again');
    assert.equal(feed.last, 2);
    assert.deepEqual(seen.processed, []);
});

test('a first poll that fails reloads once polling works', async () => {
    const server = { kept: [msg(1)], down: true };
    const { feed, seen } = feedFor(server);
    await feed.poll();
    server.down = false;
    await feed.poll();
    assert.equal(seen.reloads, 1);
});

test('the tab shown again reloads everything', async () => {
    const server = { kept: [msg(1)] };
    const { feed, seen } = feedFor(server);
    feed.refresh();  // before the first poll: the page is loading anyway
    await feed.poll();
    assert.equal(seen.reloads, 0);
    feed.refresh();
    await feed.poll();
    assert.equal(seen.reloads, 1);
    await feed.poll();
    assert.equal(seen.reloads, 1, 'once');
});

test('a poll is not started while the last one is waiting', async () => {
    let release;
    let calls = 0;
    const request = () => { calls++; return new Promise((resolve) => { release = () => resolve({ ok: true, json: async () => [] }); }); };
    const feed = createFeed({ request, processMessage: () => {}, reload: () => {} });
    const first = feed.poll();
    await feed.poll();
    assert.equal(calls, 1);
    release();
    await first;
});

test('a bad answer is a failed poll', async () => {
    let reloads = 0;
    let answer = { ok: false, status: 500, json: async () => [] };
    const feed = createFeed({ request: async () => answer, processMessage: () => {}, reload: () => reloads++, log: () => {} });
    await feed.poll();
    answer = { ok: true, json: async () => ({}) };  // not a list: no messages
    await feed.poll();
    assert.equal(reloads, 1);
    assert.equal(feed.last, 0);
});

// ---- what each message does to the page ----

function page() {
    const calls = [];
    const box = { terminal_id: 't1' };
    const store = { state: { recordings: [{ id: 7, size: 5 }], activeRecordings: [] }, getBox: (id) => (id === 't1' ? box : undefined) };
    const context = { store, setData: (path, params) => calls.push(path), reloadAll: () => calls.push('ALL') };
    return { calls, box, store, context };
}

test('what changed while the connection was down, then BOX_FOUND, updates the page', () => {
    const { calls, store, context } = page();
    // as pyfetchtv 0.8.0 publishes them after a reconnect
    const events = [
        msg(1, { group: 'RECORDING', command: 'RECORD_PROGRAM_STOP', message: { id: 8, size: 9 } }),
        msg(2, { group: 'RECORDING', command: 'RECORD_PROGRAM_CANCEL', message: { id: 9 } }),
        msg(3, { group: 'RECORDING', command: 'RECORD_PROGRAM_SUCCESS', message: { id: 10 } }),
        msg(4, { group: 'RECORDING', command: 'RECORD_PROGRAM_START', message: { id: 11 } }),
        msg(5, { group: 'RECORDINGS', command: 'RECORDINGS_DELETE', message: [{ id: 7 }] }),
        msg(6, { group: 'SERIES', command: 'SERIES_ADDED', message: { series_link: 'S2' } }),
        msg(7, { group: 'SERIES', command: 'SERIES_CANCELLED', message: { series_link: 'S1' } }),
        msg(8, { group: 'BOX', command: 'BOX_FOUND' }),
    ];
    for (const event of events) {
        handleMessage(event, context);
    }
    assert.deepEqual(calls, ['active_recordings', 'active_recordings', 'active_recordings', 'active_recordings',
        'active_recordings', 'series_recordings', 'series_recordings', 'ALL']);
    assert.equal(store.state.recordings.find((r) => r.id === 8).size, 9, 'a finished recording is listed');
    assert.equal(store.state.recordings.find((r) => r.id === 7).pending_delete, true);
});

test('state and future recordings update the box; other boxes are ignored', () => {
    const { calls, box, store, context } = page();
    handleMessage(msg(1, { message: { play: 1 } }), context);
    assert.deepEqual(box.state, { play: 1 });
    assert.ok(box.lastReceived instanceof Date);
    assert.equal(context.store.getBox('t1').reachable, undefined, 'a Fetch box says nothing of it');
    handleMessage(msg(1, { message: { reachable: false } }), context);
    assert.equal(context.store.getBox('t1').reachable, false);
    handleMessage(msg(2, { group: 'FUTURE_RECORDINGS', message: [{ id: 3 }] }), context);
    assert.deepEqual(store.state.activeRecordings, [{ id: 3 }]);
    handleMessage(msg(3, { terminal_id: 'other' }), context);
    assert.deepEqual(calls, ['current_program', 'current_program']);
});
