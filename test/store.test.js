import { test, beforeEach } from 'node:test';
import assert from 'node:assert/strict';
import { setupBrowser } from './helpers.js';

setupBrowser();
const store = (await import('../www/js/store.js')).default();

beforeEach(() => {
    store.state.boxes = {};
    store.state.activeRecordings = null;
    store.state.seriesRecordings = null;
});

test('setBox adds the defaults the UI relies on', () => {
    store.setBox('t1', { label: 'Lounge' });
    const box = store.getBox('t1');
    assert.equal(box.label, 'Lounge');
    assert.deepEqual(box.channels, []);
    assert.deepEqual(box.current_program, {});
    assert.ok(box.lastReceived instanceof Date);
    assert.equal(store.getBox('nope'), null);
});

test('newly read space replaces only the space', () => {
    store.setBox('t1', { label: 'Lounge', storage: { free_space: 5, recordings_space: 10 } });
    store.getBox('t1').channels = [1];
    store.setSpace({ t1: { label: 'Other', storage: { free_space: 4, recordings_space: 10 } }, t2: { storage: {} } });
    assert.equal(store.getBox('t1').storage.free_space, 4);
    assert.equal(store.getBox('t1').label, 'Lounge');
    assert.deepEqual(store.getBox('t1').channels, [1]);
    assert.equal(store.getBox('t2'), null);
    store.setSpace(null);
    store.setSpace({ t1: {} });
    assert.equal(store.getBox('t1').storage.free_space, 4);
});

test('recording and series lookups', () => {
    assert.deepEqual(store.getRecordingIds(), {});
    assert.deepEqual(store.getSeriesLinks(), {});
    store.state.activeRecordings = [{ program_id: 7, terminal_id: 't1' }];
    store.state.seriesRecordings = [{ id: 'S1', terminal_id: 't1' }];
    assert.deepEqual(store.getRecordingIds(), { 7: 't1' });
    assert.deepEqual(store.getSeriesLinks(), { S1: 't1' });
});

test('the player starts closed', () => {
    assert.deepEqual(store.state.player, { external: false, playlist: '', link: '', open: false, title: '', src: '', status: '', error: '', live: false, channel: false, channelId: '', channelSource: '', cleanup: null, keep: false, seek: null, recording: null, watched: null, resume: null });
});

test('a box that has gone quiet is not counted as just heard from', () => {
    store.setBox('quiet', { silent_for: 600 });
    assert.ok(Date.now() - store.getBox('quiet').lastReceived >= 600000);
    delete store.state.boxes.quiet;
});
