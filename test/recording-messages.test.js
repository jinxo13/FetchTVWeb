import { test } from 'node:test';
import assert from 'node:assert/strict';
import { setupBrowser } from './helpers.js';

setupBrowser();
const { applyRecordingMessage } = (await import('../www/js/recording-messages.js')).default();

const rec = (id, over = {}) => ({ id, name: 'Show ' + id, size: 100, ...over });

test('a deletion marks the recordings it names, and never adds anything', () => {
    const list = [rec(1), rec(2)];
    applyRecordingMessage(list, { group: 'RECORDINGS', command: 'RECORDINGS_DELETE', message: [] });
    assert.deepEqual(list, [rec(1), rec(2)], 'the box sends an empty list too: it used to be added as a recording');
    applyRecordingMessage(list, { group: 'RECORDINGS', command: 'RECORDINGS_DELETE', message: [rec(2), rec(9)] });
    assert.equal(list.length, 2, 'one not in the list is not added');
    assert.equal(list[1].pending_delete, true);
    applyRecordingMessage(list, { group: 'RECORDINGS', command: 'RECORDINGS_DELETE', message: { 1: rec(1) } });
    assert.equal(list[0].pending_delete, true, 'keyed by id works too');
    applyRecordingMessage(list, { group: 'RECORDINGS', command: 'RECORDINGS_DELETE', message: null });
    applyRecordingMessage(list, { group: 'RECORDINGS', command: 'RECORDINGS_DELETE', message: [{}] });
    assert.equal(list.length, 2);
});

test('a reported recording is updated, or added once it has data', () => {
    const list = [rec(1)];
    applyRecordingMessage(list, { group: 'RECORDING', command: 'RECORDINGS_UPDATE', message: rec(1, { size: 500 }) });
    assert.equal(list[0].size, 500);
    applyRecordingMessage(list, { group: 'RECORDING', command: 'RECORDINGS_UPDATE', message: rec(1, { size: 0 }) });
    assert.equal(list[0].size, 500, 'an update without data keeps what is known');
    applyRecordingMessage(list, { group: 'RECORDING', command: 'RECORD_PROGRAM_START', message: rec(2, { size: 0 }) });
    assert.equal(list.length, 1, 'just started, no data yet (as /recordings leaves it out)');
    applyRecordingMessage(list, { group: 'RECORDING', command: 'RECORDINGS_UPDATE', message: rec(2) });
    assert.deepEqual(list.map((r) => r.id), [1, 2]);
});

test('anything that is not a recording is ignored', () => {
    const list = [rec(1)];
    for (const message of [null, undefined, 'text', [], [rec(3)], {}, { name: 'no id' }]) {
        applyRecordingMessage(list, { group: 'RECORDING', command: 'RECORDINGS_UPDATE', message });
    }
    applyRecordingMessage(list, null);
    assert.deepEqual(list, [rec(1)]);
});
