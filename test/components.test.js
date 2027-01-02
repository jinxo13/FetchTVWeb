import { test, beforeEach, afterEach } from 'node:test';
import assert from 'node:assert/strict';
import { setupBrowser, stubFetch, mount, tick, modal } from './helpers.js';

setupBrowser();
document.body.insertAdjacentHTML('beforeend', '<div id="playerModal"></div><div id="promptModal"></div>');
const store = (await import('../www/js/store.js')).default();
const state = store.state;
const prompt = (await import('../www/js/components/modal-prompt.js')).default();
const boxElement = (await import('../www/js/components/box-card.js')).default().boxElement;
const recordingElement = (await import('../www/js/components/recording-card.js')).default().recordingElement;
const playerModule = await import('../www/js/components/player-window.js');
const playerElement = playerModule.default().playerElement;
const watch = (await import('../www/js/watch.js')).default();
const programRecordElement = (await import('../www/js/components/program-record-card.js')).default().programRecordElement;
const seriesRecordingsElement = (await import('../www/js/components/series-recordings-card.js')).default().seriesElement;
const searchGuideElement = (await import('../www/js/components/search-guide-card.js')).default().searchGuideElement;
const actions = (await import('../www/js/actions.js')).default();
const toasts = () => actions.ui.toasts.map((t) => t.kind + ': ' + t.message);
const text = (root) => root.textContent.replace(/\s+/g, ' ');
const wait = (msec = 20) => new Promise((resolve) => setTimeout(resolve, msec));

const TID = '100|AA:BB';
const HOUR_MSEC = 60 * 60 * 1000;
const boxData = (over = {}) => ({
    terminal_id: TID, label: 'Lounge', ip_address: '192.0.2.10',
    hardware: { name: 'Gen4', type: 'PVR' }, about: 'Gen4 (PVR) - 192.0.2.10', storage: { free_space: 100, recordings_space: 400 },
    recordings: { items: 3, pending_delete: [] },
    state: { play_state: 'LIVE', channel_id: '10' },
    ...over,
});
// what a Phoenix box says it offers (phoenix.PhoenixClient.capabilities)
const PHOENIX_CAN = { remote: false, live: true, pending_delete: false, storage: false,
    series_one_channel: true, regions: false, scan_records: false, channel_from_menu: true };
const addBox = (over = {}) => {
    store.setBox(TID, boxData(over));
    // the box's channels arrive after it does
    if (over.channels) {
        state.boxes[TID].channels = over.channels;
    }
    return state.boxes[TID];
};
const recordingData = (over = {}) => ({
    id: 1, terminal_id: TID, name: 'Show', season: '2', episode: '3', episode_title: 'Pilot', channel_id: '10',
    program_start: 1_700_000_000_000, record_start: 1_700_000_000_000, record_end: 1_700_000_600_000,
    size: 2048, description: 'About', dlna_url: 'http://box/web/7', ...over,
});

let view;
beforeEach(() => {
    state.boxes = {};
    state.prompt.text = '';
    modal.shown = 0;
    watch.closePlayer();
    actions.reset();
    state.activeRecordings = null;
    state.seriesRecordings = null;
    state.recordings = [];
});
afterEach(() => { view?.unmount(); view = null; });

// a channel in the channel list: "number name"
const channelLabel = (item) => item.querySelector('span').textContent.trim() + ' ' + item.querySelector('img').getAttribute('title');
const buttons = (label) => view.root.querySelector(`button[aria-label="${label}"]`);

test('box versions are distinct from the account release', () => {
    view = mount(boxElement, { box: addBox({ sui_version: '4.8', api_version: 2,
        account_release: { software_version: '4.9 Jervis Bay', firmware_version: '3.7.12261' } }) });
    assert.match(view.root.textContent, /Box · UI 4.8 · API 2/);
    assert.match(view.root.textContent, /Account release · 4.9 Jervis Bay · Firmware 3.7.12261/);
});

test('the box card shows the serial number', () => {
    view = mount(boxElement, { box: addBox({ serial_number: '100' }) });
    assert.match(view.root.textContent, /Serial number · 100/);
});

test('missing box versions and release information leave no empty labels', () => {
    view = mount(boxElement, { box: addBox() });
    assert.doesNotMatch(view.root.textContent, /Serial number ·|Box ·|Account release ·/);
});

test('the record button is red and the other remote buttons are not', async () => {
    stubFetch(() => ({}));
    view = mount(boxElement, { box: addBox() });
    assert.match(buttons('record').className, /\bbtn-danger\b/);
    for (const name of ['channel', 'pause', 'play', 'stop']) {
        assert.match(buttons(name).className, /btn-outline-secondary/);
        assert.doesNotMatch(buttons(name).className, /btn-danger/);
    }
});

test('remote buttons follow the play state sent by the server (upper case)', async () => {
    const disabled = (playState) => {
        view?.unmount();
        view = mount(boxElement, { box: addBox({ state: { play_state: playState, channel_id: '10' } }) });
        return ['pause', 'play', 'stop', 'record'].map((name) => buttons(name).disabled);
    };
    assert.deepEqual(disabled('LIVE'), [false, true, true, false]);
    assert.deepEqual(disabled('PLAYING'), [false, true, false, false]);
    assert.deepEqual(disabled('PAUSED'), [true, false, false, false]);
    assert.deepEqual(disabled('IDLE'), [true, true, true, true]);
});

test('now on the TV shows the programme\'s poster, with its details, the channel logo and Watch live beside it', async () => {
    stubFetch(() => ({}));
    state.artworkEnabled = true;
    try {
        const box = addBox({ channels: { 10: { id: 10, image_url: 'abc.png', name: 'ABC' } } });
        // it arrives after the box does, from /current_program
        box.current_program = { title: 'Bluey', genre: 'Children', start: 1_700_000_000_000, end: 1_700_000_600_000,
            series_no: 2, episode_no: 5, synopsis: 'Bingo gets lost.' };
        view = mount(boxElement, { box });
        await tick();
        const img = view.root.querySelector('img.program-poster');
        assert.equal(img.getAttribute('src'), 'artwork?kind=poster&title=Bluey');
        assert.ok(img.classList.contains('program-poster-lg'), 'twice the list size');
        const column = img.nextElementSibling;
        assert.match(column.textContent, /Now on the TV/);
        assert.equal(column.querySelector('.h5').textContent, 'Bluey');
        assert.match(column.textContent, /S2 E5/);
        assert.match(column.textContent, /Bingo gets lost\./);
        const bottom = column.lastElementChild;
        assert.equal(bottom.querySelector('img').getAttribute('src'), 'abc.png');
        assert.ok(bottom.querySelector('button[aria-label="watch live"]'), 'watch live beside the channel logo');
    } finally {
        state.artworkEnabled = false;
    }
});

test('pressing record sends the Record key to the box', async () => {
    const calls = stubFetch(() => ({ result: 'key sent' }));
    view = mount(boxElement, { box: addBox() });
    buttons('record').click();
    await tick();
    assert.deepEqual(calls[0], { path: 'send_remote_key', params: { terminal_id: TID, remote_key: 'Record' } });
});

test('standby asks first while the TV shows something, then waits for the box to report it', async () => {
    const calls = stubFetch(() => ({ result: 'key sent', standby: true }));
    view = mount(boxElement, { box: addBox() });
    assert.equal(text(buttons('standby')).trim(), 'Standby');
    buttons('standby').click();
    await tick();
    assert.equal(state.prompt.title, 'Put the box in standby?');
    assert.match(state.prompt.text, /Scheduled recordings still happen/);
    state.prompt.action('Leave it on');
    await wait();
    assert.equal(calls.length, 0, 'leaving it on sends nothing');

    buttons('standby').click();
    await tick();
    state.prompt.action('Standby');
    await wait();
    assert.deepEqual(calls, [{ path: 'set_standby', params: { terminal_id: TID, standby: 'true' } }]);
    assert.match(text(view.root), /Going to standby…/);
    state.boxes[TID].is_in_standby = true;  // the box reports it
    await wait();
    assert.ok(toasts().includes('success: The box is in standby. Scheduled recordings still happen.'));
    assert.equal(text(buttons('wake')).trim(), 'Wake');
    assert.match(text(view.root), /Standby/);
});

test('waking a box in standby, or putting an idle one in standby, needs no confirmation', async () => {
    const calls = stubFetch(() => ({ result: 'key sent' }));
    view = mount(boxElement, { box: addBox({ is_in_standby: true, state: { play_state: 'IDLE', channel_id: '' } }) });
    assert.match(buttons('wake').className, /btn-success/);
    buttons('wake').click();
    await wait();
    assert.deepEqual(calls.map((c) => c.params.standby), ['false']);
    state.boxes[TID].is_in_standby = false;
    await wait();
    assert.ok(toasts().includes('success: The box is awake'));
    buttons('standby').click();
    await wait();
    assert.deepEqual(calls.map((c) => c.params.standby), ['false', 'true'], 'idle: nobody to warn');
});

test('a box that does not answer is reported, and nothing waits', async () => {
    stubFetch(() => ({ ok: false, status: 504, json: { error: 'The box did not say whether it is in standby. Try again.' } }));
    view = mount(boxElement, { box: addBox({ state: { play_state: 'IDLE', channel_id: '' } }) });
    buttons('standby').click();
    await wait();
    assert.deepEqual(toasts(), ['danger: Could not put the box in standby: The box did not say whether it is in standby. Try again.']);
    assert.equal(buttons('standby').disabled, false);
});

test('play and pause both send PlayPause', async () => {
    const calls = stubFetch(() => ({}));
    view = mount(boxElement, { box: addBox({ state: { play_state: 'PAUSED', channel_id: '10' } }) });
    buttons('play').click();
    view.unmount();
    view = mount(boxElement, { box: addBox({ state: { play_state: 'PLAYING', channel_id: '10' } }) });
    buttons('pause').click();
    assert.deepEqual(calls.map((c) => c.params.remote_key), ['PlayPause', 'PlayPause']);
});

test('a key press shows a spinner while it is sent, and says why it failed', async () => {
    let reply;
    stubFetch(() => new Promise((resolve) => { reply = resolve; }));
    view = mount(boxElement, { box: addBox() });
    buttons('record').click();
    await tick();
    assert.ok(buttons('record').querySelector('.spinner-border'), 'the button shows it is working');
    assert.equal(buttons('record').disabled, true, 'and cannot be pressed twice');
    reply({ ok: false, status: 422, json: { error: 'Remote key is not recognised' } });
    await wait();
    assert.equal(buttons('record').querySelector('.spinner-border'), null);
    assert.deepEqual(toasts(), ['danger: The box did not take the record key: Remote key is not recognised']);
});

test('the box card shows counts, storage and play state', async () => {
    view = mount(boxElement, { box: addBox({ recordings: { items: 3, pending_delete: 1 } }) });
    const text = view.root.textContent;
    assert.match(text, /Lounge/);
    assert.match(text, /Gen4 \(PVR\) - 192\.0\.2\.10/);
    assert.match(text, /300 GB used \(75%\)/);
    assert.match(text, /100 GB free of 400 GB/);
    assert.match(text, /Online/);
    assert.deepEqual([...view.root.querySelectorAll('.box-counts strong')].map((e) => e.textContent), ['2', '1']);
    assert.match(view.root.querySelector('.badge.rounded-pill').className, /text-bg-primary/);
    assert.equal(view.root.querySelector('.badge.rounded-pill').textContent, 'Live');
});

test('an empty pending delete list is shown as 0 and a box without storage as 0%', async () => {
    view = mount(boxElement, { box: addBox({ storage: { free_space: 0, recordings_space: 0 } }) });
    assert.deepEqual([...view.root.querySelectorAll('.box-counts strong')].map((e) => e.textContent), ['3', '0']);
    assert.match(view.root.textContent, /0%/);
    assert.doesNotMatch(view.root.textContent, /NaN/);
});

test('an idle box has a grey status badge', async () => {
    view = mount(boxElement, { box: addBox({ state: { play_state: 'IDLE', channel_id: '' } }) });
    assert.match(view.root.querySelector('.badge.rounded-pill').className, /text-bg-secondary/);
    assert.equal(view.root.querySelector('.badge.rounded-pill').textContent, 'Idle');
});

test('changing channel says it worked and closes the list', async () => {
    const calls = stubFetch(() => ({ result: 'channel changed' }));
    let hidden = 0;
    const getInstance = bootstrap.Modal.getInstance;
    bootstrap.Modal.getInstance = () => ({ hide() { hidden++; } });
    try {
        view = mount(boxElement, { box: addBox({ channels: {
            2001: { id: 2001, number: 2, name: 'ABC', description: 'ABC TV', image_url: 'abc.png', channel_type: 'Television' },
            1030: { id: 1030, number: 30, name: 'SBS', description: 'SBS', image_url: 'sbs.png', channel_type: 'Television' } } }) });
        await tick();
        const list = () => [...view.root.querySelectorAll('.modal .list-group-item')];
        assert.deepEqual(list().map(channelLabel), ['2 ABC TV', '30 SBS']);
        const input = view.root.querySelector('input[aria-label="Find a channel"]');
        input.value = 'sbs';
        input.dispatchEvent(new window.Event('input'));
        await tick();
        assert.equal(list().length, 1);
        list()[0].click();
        await wait();
        assert.deepEqual(calls[0], { path: 'change_channel', params: { terminal_id: TID, channel_id: '1030' } });
        assert.deepEqual(toasts(), ['success: Changed to SBS']);
        assert.equal(hidden, 1);
    } finally {
        bootstrap.Modal.getInstance = getInstance;
    }
});

test('the channel list shows only the best id of each channel, with radio under its own button', async () => {
    state.bestChannels = { considered: { channel_ids: ['2', '20', '30'], epg_ids: [200, 300] },
        channels: [{ channel_id: '2', epg_id: 200, number: '2' }, { channel_id: '30', epg_id: 300, number: '30' }] };
    try {
        view = mount(boxElement, { box: addBox({ channels: {
            2: { id: 2, number: 2, name: 'ABC', epg_id: 200, channel_type: 'Television' },
            20: { id: 20, number: 20, name: 'ABC HD', epg_id: 200, channel_type: 'Television' },
            30: { id: 30, number: 30, name: 'SBS', epg_id: 300, channel_type: 'Television' },
            31: { id: 31, number: 31, name: 'No guide', epg_id: 0, channel_type: 'Television' },
            200: { id: 200, number: 200, name: 'Radio One', epg_id: 0, channel_type: 'Radio' } } }) });
        await tick();
        const names = () => [...view.root.querySelectorAll('.modal .list-group-item')].map(channelLabel);
        assert.deepEqual(names(), ['2 ABC', '30 SBS'], 'not the other ids, nor those the choice left out');
        [...view.root.querySelectorAll('.modal button')].find((b) => b.textContent.trim() === 'Radio').click();
        await tick();
        assert.deepEqual(names(), ['200 Radio One']);
        store.setShowAllChannels(true);
        [...view.root.querySelectorAll('.modal button')].find((b) => b.textContent.trim() === 'All').click();
        await tick();
        assert.equal(names().length, 5, 'every id when asked for');
    } finally {
        store.setShowAllChannels(false);
        state.bestChannels = null;
    }
});

test('the channel list shows what is on each channel, fetched when it opens', async () => {
    const now = Date.now();
    const calls = stubFetch((path) => (path === 'on_now' ? {
        200: { title: 'The News', start: now - 30 * 60000, end: now + 30 * 60000 },
        300: { title: 'Over', start: now - 60 * 60000, end: now - 1000 } } : {}));
    view = mount(boxElement, { box: addBox({ channels: {
        2: { id: 2, number: 2, name: 'ABC', epg_id: 200, channel_type: 'Television' },
        30: { id: 30, number: 30, name: 'SBS', epg_id: 300, channel_type: 'Television' } } }) });
    await tick();
    assert.equal(calls.length, 0, 'nothing is fetched until the list opens');
    view.root.querySelector('.modal').dispatchEvent(new window.Event('show.bs.modal'));
    await wait();
    assert.deepEqual(calls.map((c) => c.path), ['on_now']);
    const items = [...view.root.querySelectorAll('.modal .list-group-item')];
    const titles = () => [...view.root.querySelectorAll('.modal .list-group-item .programme-title')].map((e) => e.textContent.trim());
    assert.deepEqual(titles(), ['The News', 'SBS'], 'the programme leads; with nothing on, the channel name');
    assert.equal(items[0].querySelector('img').getAttribute('title'), 'ABC', 'the channel name is on its logo');
    assert.match(text(items[0]), /Until /);
    assert.equal(items[0].querySelector('.progress-bar').style.width, '50%');
    assert.doesNotMatch(text(items[1]), /Over/, 'a programme that has ended is not shown');
    const input = view.root.querySelector('input[aria-label="Find a channel"]');
    input.value = 'news';
    input.dispatchEvent(new window.Event('input'));
    await tick();
    assert.deepEqual(titles(), ['The News'], 'found by what is on');
    view.root.querySelector('.modal').dispatchEvent(new window.Event('hidden.bs.modal'));
});

test('the watch button starts live TV', async () => {
    const calls = stubFetch((path) => (path === 'active_recordings'
        ? [{ id: 8, terminal_id: TID, channel_id: '10', record_start: 0, record_end: Date.now() + 60000 }] : {}));
    view = mount(boxElement, { box: addBox() });
    buttons('watch live').click();
    await new Promise((resolve) => setTimeout(resolve, 20));
    assert.equal(calls[0].path, 'active_recordings');
    assert.equal(state.player.src, `stream?terminal_id=${encodeURIComponent(TID)}&recording_id=8`);
    assert.equal(buttons('watch live').disabled, false);
});

test('the watch button is disabled while the box is idle', async () => {
    view = mount(boxElement, { box: addBox({ state: { play_state: 'IDLE', channel_id: '' } }) });
    assert.equal(buttons('watch live').disabled, true);
});

// ---- recordings ----

const mountRecording = (recording, type) => {
    addBox({ channels: { 10: { image_url: 'abc.png', description: 'ABC' } } });
    view = mount(recordingElement, { recording, type });
    return view;
};

test('a stored recording can be watched, downloaded and deleted', async () => {
    mountRecording(recordingData(), 'stored');
    assert.ok(buttons('watch'));
    const download = view.root.querySelector('a[aria-label="download"]');
    assert.equal(download.getAttribute('href'), `download?terminal_id=${encodeURIComponent(TID)}&recording_id=1`);
    assert.ok(buttons('delete'), 'delete is in the menu');
    assert.match(view.root.textContent, /S2 E3 · Pilot/);
    assert.match(view.root.textContent, /2 MB/);
    assert.match(view.root.textContent, /10 min/);
    assert.equal(view.root.querySelector('img.channel-logo').getAttribute('src'), 'abc.png');
});

test('in a list grouped by show, a recording leads with its episode', async () => {
    addBox({ channels: { 10: { image_url: 'abc.png', description: 'ABC' } } });
    view = mount(recordingElement, { recording: recordingData(), type: 'stored', grouped: true });
    assert.equal(view.root.querySelector('.fw-semibold').textContent, 'S2 E3 · Pilot');
    assert.equal(view.root.querySelector('img.channel-logo').getAttribute('src'), 'abc.png',
        'each episode shows the channel it was recorded on');
});

test('a scheduled recording can be cancelled but not downloaded', async () => {
    mountRecording(recordingData(), 'record');
    assert.equal(view.root.querySelector('a[aria-label="download"]'), null);
    assert.ok(buttons('cancel'));
    assert.equal(buttons('watch'), null, 'nothing to watch before it starts');
    assert.match(view.root.textContent, /Scheduled|Today/);
});

test('a recording being made now says so and can be watched', async () => {
    const now = Date.now();
    mountRecording(recordingData({ record_start: now - 60000, record_end: now + 60000, program_start: now - 60000 }), 'record');
    assert.match(view.root.textContent, /Recording/);
    assert.ok(view.root.querySelector('.rec-dot'));
    assert.ok(buttons('watch'));
});

test('watching a recording opens the player on its stream', async () => {
    stubFetch(() => ({ url: 'stream?signed=1', duration: 60, seekable: true }));
    mountRecording(recordingData(), 'stored');
    buttons('watch').click();
    assert.equal(state.player.open, true);
    for (let i = 0; i < 10 && !state.player.src; i++) await tick();
    assert.equal(state.player.src, 'stream?signed=1');
});

test('the delete confirmation shows names as text, never as markup', async () => {
    mountRecording(recordingData({ name: '<img src=x onerror="window.__xss=1">Evil', episode_title: '<b>t</b>' }), 'stored');
    buttons('delete').click();
    assert.ok(!state.prompt.text.includes('<img'), state.prompt.text);
    assert.ok(state.prompt.text.includes('&lt;img'));
    assert.ok(state.prompt.text.includes('&lt;b&gt;'));
});

test('confirming a delete sends the request and a failure is reported', async () => {
    const calls = stubFetch(() => ({ ok: false, status: 500, json: {} }));
    mountRecording(recordingData(), 'stored');
    buttons('delete').click();
    assert.equal(state.prompt.title, 'Delete this recording?');
    assert.deepEqual(state.prompt.buttons.map((b) => b.label), ['Delete recording', 'Keep it']);
    state.prompt.action('Delete recording');
    await wait();
    assert.deepEqual(calls[0], { path: 'delete_recording', params: { terminal_id: TID, recording_id: '1' } });
    assert.deepEqual(toasts(), ['danger: Could not delete the recording']);
});

test('a delete shows it is waiting until the box removes the recording', async () => {
    stubFetch(() => ({ result: 'recording deleted' }));
    state.recordings = [recordingData()];
    mountRecording(state.recordings[0], 'stored');
    buttons('delete').click();
    state.prompt.action('Delete recording');
    await wait();
    assert.match(view.root.textContent, /Deleting…/);
    assert.ok(view.root.querySelector('.list-group-item').classList.contains('is-pending'));
    assert.equal(buttons('delete').disabled, true);
    assert.equal(view.root.textContent.includes('VLC'), false, 'no Open in VLC any more');
    state.recordings[0].pending_delete = true;   // what the box reports
    await wait();
    assert.doesNotMatch(view.root.textContent, /Deleting…/);
    assert.deepEqual(toasts(), ['success: Deleted: Show (S2 E3 · Pilot)']);
});

test('cancelling a recording asks first', async () => {
    const calls = stubFetch(() => ({}));
    state.activeRecordings = [recordingData({ program_id: 5 })];
    mountRecording(state.activeRecordings[0], 'record');
    buttons('cancel').click();
    assert.equal(state.prompt.title, 'Cancel this recording?');
    state.prompt.action('Keep it');
    await wait();
    assert.equal(calls.length, 0);
    buttons('cancel').click();
    state.prompt.action('Cancel recording');
    await wait();
    assert.equal(calls[0].path, 'cancel_recording');
    assert.match(view.root.textContent, /Cancelling…/);
});

test('a zero length recording has no NaN in its heading', async () => {
    mountRecording(recordingData({ record_end: 1_700_000_000_000, size: 0 }), 'stored');
    assert.doesNotMatch(view.root.textContent, /NaN|Infinity/);
});

// ---- prompt ----

test('buttons of an Ok-only prompt can be clicked', async () => {
    const element = prompt.promptElement;
    view = mount(element);
    const errors = [];
    view.app.config.errorHandler = (err) => errors.push(err);
    prompt.showModalOk('Title', 'Text');
    await tick();
    assert.equal(state.prompt.action, undefined);
    view.root.querySelector('.modal-footer button').click();   // used to throw "action is not a function"
    assert.deepEqual(errors, []);
    assert.equal(view.root.querySelector('.modal-title').textContent, 'Title');
});

// ---- player ----

const video = () => view.root.querySelector('video');

test('playing in the own player shows a small panel instead of the video, with Keep and Open it again', async () => {
    view = mount(playerElement);
    Object.assign(state.player, { open: true, external: true, title: 'News', playlist: 'play.m3u?x=1', status: 'Recording',
        cleanup: { terminal_id: TID, program_id: 1, recording_id: 2 } });
    await tick();
    const panel = view.root.querySelector('.own-player-panel');
    assert.ok(panel);
    assert.equal(view.root.querySelector('.player-window').style.display, 'none', 'no video window');
    assert.equal(panel.querySelector('a').getAttribute('href'), 'play.m3u?x=1');
    assert.match(text(panel), /Playing in your own player/);
    assert.ok(panel.querySelector('#keepOwnRecording'));
    state.player.keep = true;
    panel.querySelector('button[aria-label="Close"]').click();
    await tick();
    assert.equal(state.player.open, false);
    assert.equal(view.root.querySelector('.own-player-panel'), null);
    state.player.keep = false;
});

test('the top bar button switches the own player on and off, and is remembered', async () => {
    const toggle = (await import('../www/js/own-player-toggle.js')).default();
    const button = document.createElement('button');
    toggle.bind(button);
    toggle.bind(null);
    assert.equal(button.getAttribute('aria-pressed'), 'false');
    button.click();
    await tick();
    assert.equal(state.ownPlayer, true);
    assert.equal(localStorage.getItem('fetchtvweb.ownPlayer'), 'true');
    assert.equal(button.getAttribute('aria-pressed'), 'true');
    assert.match(button.title, /open in your own player/);
    button.click();
    await tick();
    assert.equal(state.ownPlayer, false);
    assert.match(button.title, /play on this page/);
});

test('the player plays the stream and stops when closed', async () => {
    view = mount(playerElement);
    state.player.title = 'Show';
    state.player.src = 'stream?x=1';
    await tick();
    assert.equal(video().getAttribute('src'), 'stream?x=1');
    assert.equal(video().__played, true);
    buttons('Close').click();
    await tick();
    assert.equal(state.player.src, '');
    assert.equal(video().hasAttribute('src'), false);
    assert.equal(video().__loaded, true);
});

test('a live recording made for the player can be kept, and closing the player removes it otherwise', async () => {
    view = mount(playerElement);
    await tick();
    assert.equal(view.root.querySelector('#keepRecording'), null, 'nothing to keep when watching a stored recording');
    state.player.cleanup = { terminal_id: TID, program_id: 77, recording_id: 5 };
    await tick();
    const keep = view.root.querySelector('#keepRecording');
    keep.click();
    await tick();
    assert.equal(state.player.keep, true);
    // keeping it means the player closing leaves it alone
    const calls = stubFetch(() => ({}));
    buttons('Close').click();
    await watch.idle();
    assert.deepEqual(calls, []);
    state.player.keep = false;
    state.player.cleanup = { terminal_id: TID, program_id: 77, recording_id: 5 };
    buttons('Close').click();
    await watch.idle();
    assert.deepEqual(calls.map((c) => c.path), ['cancel_recording', 'delete_recording']);
});

test('the seek bar follows the video and seeks from where it is dropped', async () => {
    view = mount(playerElement);
    await tick();
    assert.equal(view.root.querySelector('input[aria-label="Position in the recording"]'), null, 'no seek bar without a seekable recording');
    state.player.seek = { url: 'stream?s=1', duration: 3725, offset: 0 };
    state.player.src = 'stream?s=1';
    await tick();
    const bar = view.root.querySelector('input[aria-label="Position in the recording"]');
    assert.equal(bar.max, '3725');
    assert.match(view.root.textContent, /0:00 \/ 1:02:05/);
    Object.defineProperty(video(), 'currentTime', { value: 75, configurable: true });
    video().dispatchEvent(new window.Event('timeupdate'));
    await tick();
    assert.match(view.root.textContent, /1:15 \/ 1:02:05/);
    bar.value = '600';
    bar.dispatchEvent(new window.Event('input'));
    await tick();
    assert.match(view.root.textContent, /10:00 \//, 'shows where it is being dragged');
    bar.dispatchEvent(new window.Event('change'));
    await tick();
    assert.equal(state.player.src, 'stream?s=1&start=600');
    assert.equal(video().getAttribute('src'), 'stream?s=1&start=600');
    video().dispatchEvent(new window.Event('timeupdate'));  // the new stream counts from 0 again
    await tick();
    assert.match(view.root.textContent, /11:15 \//);
    buttons('Back 30 seconds').click();
    assert.equal(state.player.src, 'stream?s=1&start=645');
    buttons('Forward 30 seconds').click();
    assert.equal(state.player.src, 'stream?s=1&start=675');
});

// ---- the player window ----

const panel = () => view.root.querySelector('.player-window');
const shown = () => panel().style.display !== 'none';
const pointer = (target, type, x, y) => target.dispatchEvent(new window.MouseEvent(type, { bubbles: true, clientX: x, clientY: y, button: 0 }));

function viewport(t, width, height) {
    const before = [window.innerWidth, window.innerHeight];
    Object.defineProperty(window, 'innerWidth', { value: width, configurable: true });
    Object.defineProperty(window, 'innerHeight', { value: height, configurable: true });
    t.after(() => {
        Object.defineProperty(window, 'innerWidth', { value: before[0], configurable: true });
        Object.defineProperty(window, 'innerHeight', { value: before[1], configurable: true });
    });
}

test('the player window opens with the player and closes with it', async (t) => {
    window.localStorage.clear();
    view = mount(playerElement);
    await tick();
    assert.equal(shown(), false);
    watch.showPlayer('Show', 'stream?x=1');
    await tick();
    await tick();
    assert.equal(shown(), true);
    assert.equal(panel().getAttribute('role'), 'dialog');
    assert.equal(view.root.querySelector('#playerTitle').textContent, 'Show');
    assert.equal(document.activeElement, panel(), 'focused, so the keys work at once');
    buttons('Close').click();
    await tick();
    assert.equal(shown(), false);
    assert.equal(state.player.src, '');
});

test('the player first opens in the bottom right corner at 16:9, and fills a phone', async (t) => {
    window.localStorage.clear();
    viewport(t, 1280, 800);
    view = mount(playerElement);
    assert.deepEqual(view.vm.geometry, { x: 624, y: 314, w: 640, h: 470 });
    assert.equal(view.vm.maximised, false);
    assert.equal(panel().style.left, '624px');
    view.unmount();
    viewport(t, 390, 800);
    view = mount(playerElement);
    assert.equal(view.vm.maximised, true);
});

test('the player stays on the screen and at least its smallest size', () => {
    const { clampGeometry, defaultGeometry } = playerModule;
    assert.deepEqual(clampGeometry({ x: 2000, y: -50, w: 100, h: 5000 }, 1280, 800), { x: 960, y: 0, w: 320, h: 800 });
    assert.deepEqual(clampGeometry({ x: 10, y: 10, w: 640, h: 450 }, 300, 200), { x: 0, y: 0, w: 300, h: 200 });
    assert.deepEqual(defaultGeometry(300, 200), { x: 0, y: 0, w: 300, h: 200 });
});

test('dragging the title bar moves the player, the corner resizes it, and both are remembered', async (t) => {
    window.localStorage.clear();
    viewport(t, 1280, 800);
    view = mount(playerElement);
    await tick();
    const header = view.root.querySelector('.player-header');
    pointer(header, 'pointerdown', 700, 400);
    pointer(header, 'pointermove', 500, 300);
    pointer(header, 'pointerup', 500, 300);
    assert.deepEqual(view.vm.geometry, { x: 424, y: 214, w: 640, h: 470 });
    const grip = view.root.querySelector('.player-grip');
    pointer(grip, 'pointerdown', 0, 0);
    pointer(grip, 'pointermove', -200, -100);
    pointer(grip, 'pointerup', -200, -100);
    assert.deepEqual(view.vm.geometry, { x: 424, y: 214, w: 440, h: 370 });
    pointer(header, 'pointermove', 0, 0);   // released: no longer follows
    assert.equal(view.vm.geometry.x, 424);
    // it opens there next time
    view.unmount();
    view = mount(playerElement);
    assert.deepEqual(view.vm.geometry, { x: 424, y: 214, w: 440, h: 370 });
    // and is kept on the screen when the window gets smaller
    viewport(t, 600, 500);
    window.dispatchEvent(new window.Event('resize'));
    assert.deepEqual(view.vm.geometry, { x: 160, y: 130, w: 440, h: 370 });
});

test('a button on the title bar does not start a drag, nor does a maximised player move', async (t) => {
    window.localStorage.clear();
    viewport(t, 1280, 800);
    view = mount(playerElement);
    await tick();
    const before = { ...view.vm.geometry };
    pointer(buttons('Close'), 'pointerdown', 700, 400);
    pointer(view.root.querySelector('.player-header'), 'pointermove', 0, 0);
    assert.deepEqual(view.vm.geometry, before);
    buttons('Maximise').click();
    await tick();
    pointer(view.root.querySelector('.player-header'), 'pointerdown', 700, 400);
    pointer(view.root.querySelector('.player-header'), 'pointermove', 0, 0);
    assert.deepEqual(view.vm.geometry, before);
});

test('maximise fills the tab, and is remembered', async (t) => {
    window.localStorage.clear();
    viewport(t, 1280, 800);
    view = mount(playerElement);
    await tick();
    buttons('Maximise').click();
    await tick();
    assert.match(panel().className, /player-maximised/);
    assert.ok(buttons('Restore'));
    view.unmount();
    view = mount(playerElement);
    assert.equal(view.vm.maximised, true);
    view.root.querySelector('.player-header').dispatchEvent(new window.MouseEvent('dblclick', { bubbles: true }));
    await tick();
    assert.doesNotMatch(panel().className, /player-maximised/);
});

test('a broken saved position is ignored', async (t) => {
    viewport(t, 1280, 800);
    t.mock.method(console, 'log', () => {});
    window.localStorage.setItem('fetchtvweb.player', '{not json');
    view = mount(playerElement);
    assert.deepEqual(view.vm.geometry, playerModule.defaultGeometry(1280, 800));
    view.unmount();
    window.localStorage.setItem('fetchtvweb.player', '{"x": "a"}');
    view = mount(playerElement);
    assert.deepEqual(view.vm.geometry, playerModule.defaultGeometry(1280, 800));
    window.localStorage.clear();
});

test('full screen shows the whole player, with its seek bar', async (t) => {
    const requests = [];
    window.HTMLElement.prototype.requestFullscreen = function () { requests.push(this); return Promise.resolve(); };
    document.exitFullscreen = () => { requests.push('exit'); return Promise.resolve(); };
    t.after(() => { delete window.HTMLElement.prototype.requestFullscreen; delete document.exitFullscreen; });
    view = mount(playerElement);
    watch.showPlayer('Show', 'stream?x=1');
    await tick();
    buttons('Full screen').click();
    assert.deepEqual(requests, [panel()]);
    Object.defineProperty(document, 'fullscreenElement', { value: panel(), configurable: true });
    t.after(() => delete document.fullscreenElement);
    document.dispatchEvent(new window.Event('fullscreenchange'));
    await tick();
    assert.equal(view.vm.fullscreen, true);
    buttons('Leave full screen').click();
    assert.equal(requests[1], 'exit');
    Object.defineProperty(document, 'fullscreenElement', { value: null, configurable: true });
    document.dispatchEvent(new window.Event('fullscreenchange'));
    await tick();
    assert.equal(view.vm.fullscreen, false);
});

test('full screen shows only the picture while it plays, and the bars when the mouse or a key is used', async (t) => {
    t.mock.timers.enable({ apis: ['setTimeout'] });
    const hidden = () => panel().classList.contains('player-bars-hidden');
    const move = (x) => panel().dispatchEvent(new window.MouseEvent('pointermove', { bubbles: true, screenX: x, screenY: 5 }));
    view = mount(playerElement);
    watch.showPlayer('Show', 'stream?x=1');
    await tick();
    const video = view.root.querySelector('video');
    video.dispatchEvent(new window.Event('play'));
    move(1);
    await tick();
    assert.equal(hidden(), false);  // in its window the bars always show
    Object.defineProperty(document, 'fullscreenElement', { value: panel(), configurable: true });
    t.after(() => delete document.fullscreenElement);
    document.dispatchEvent(new window.Event('fullscreenchange'));
    await tick();
    assert.match(panel().className, /player-fullscreen/);
    assert.equal(hidden(), true);
    move(1);  // the pointer has not moved
    await tick();
    assert.equal(hidden(), true);
    move(2);
    await tick();
    assert.equal(hidden(), false);
    t.mock.timers.tick(3000);
    await tick();
    assert.equal(hidden(), true);
    panel().dispatchEvent(new window.KeyboardEvent('keydown', { key: 'Shift', bubbles: true }));
    await tick();
    assert.equal(hidden(), false);
    t.mock.timers.tick(3000);
    video.dispatchEvent(new window.Event('pause'));
    await tick();
    assert.equal(hidden(), false);  // paused, they stay
    video.dispatchEvent(new window.Event('play'));
    state.player.error = 'Lost the box';
    await tick();
    assert.equal(hidden(), false);  // and so does an error
});

test('a tap on a full screen picture shows the bars, and only the next one pauses', async (t) => {
    t.mock.timers.enable({ apis: ['setTimeout'] });
    view = mount(playerElement);
    watch.showPlayer('Show', 'stream?x=1');
    await tick();
    const video = view.root.querySelector('video');
    const toggled = t.mock.method(video, 'pause', () => {});
    Object.defineProperty(video, 'paused', { value: false, configurable: true });
    const tap = async (pointerType) => {
        const down = new window.MouseEvent('pointerdown', { bubbles: true });
        Object.defineProperty(down, 'pointerType', { value: pointerType });
        video.dispatchEvent(down);
        video.dispatchEvent(new window.MouseEvent('click', { bubbles: true }));
        await tick();
    };
    Object.defineProperty(document, 'fullscreenElement', { value: panel(), configurable: true });
    t.after(() => delete document.fullscreenElement);
    document.dispatchEvent(new window.Event('fullscreenchange'));
    video.dispatchEvent(new window.Event('play'));
    await tick();
    await tap('touch');
    assert.equal(panel().classList.contains('player-bars-hidden'), false);
    assert.equal(toggled.mock.callCount(), 0);
    await tap('touch');
    assert.equal(toggled.mock.callCount(), 1);
    t.mock.timers.tick(3000);
    await tick();
    assert.equal(panel().classList.contains('player-bars-hidden'), true);
    await tap('mouse');  // a click pauses, as its move has already shown them
    assert.equal(toggled.mock.callCount(), 2);
});

test('a seek bar put back where it was follows the picture again', async (t) => {
    t.mock.timers.enable({ apis: ['setTimeout'] });
    view = mount(playerElement);
    watch.showPlayer('Show', 'stream?x=1');
    state.player.seek = { url: 'stream?x=1', duration: 600, offset: 0, breaks: [] };
    await tick();
    const bar = view.root.querySelector('input[aria-label="Position in the recording"]');
    for (const release of ['pointerup', 'pointercancel']) {
        bar.dispatchEvent(new window.MouseEvent('pointerdown', { bubbles: true }));
        bar.value = '0';
        bar.dispatchEvent(new window.Event('input'));
        assert.equal(view.vm.dragging, 0);
        t.mock.timers.tick(1000);
        assert.equal(view.vm.dragging, 0);  // still held
        window.dispatchEvent(new window.Event(release));
        t.mock.timers.tick(250);
        assert.equal(view.vm.dragging, null);
    }
});

test('closing the player leaves full screen', async (t) => {
    let exited = 0;
    window.HTMLElement.prototype.requestFullscreen = () => Promise.resolve();
    document.exitFullscreen = () => { exited++; return Promise.resolve(); };
    t.after(() => { delete window.HTMLElement.prototype.requestFullscreen; delete document.exitFullscreen; });
    view = mount(playerElement);
    watch.showPlayer('Show', 'stream?x=1');
    await tick();
    Object.defineProperty(document, 'fullscreenElement', { value: panel(), configurable: true });
    t.after(() => delete document.fullscreenElement);
    document.dispatchEvent(new window.Event('fullscreenchange'));
    watch.closePlayer();
    await tick();
    assert.equal(exited, 1);
});

test('where only the video can go full screen (iPhone), it does; and a refusal is shown', async (t) => {
    let videoFullscreen = 0;
    window.HTMLVideoElement.prototype.webkitEnterFullscreen = () => { videoFullscreen++; };
    t.after(() => delete window.HTMLVideoElement.prototype.webkitEnterFullscreen);
    view = mount(playerElement);
    await tick();
    buttons('Full screen').click();
    assert.equal(videoFullscreen, 1);
    view.unmount();
    window.HTMLElement.prototype.requestFullscreen = () => Promise.reject(new Error('not allowed'));
    t.after(() => delete window.HTMLElement.prototype.requestFullscreen);
    view = mount(playerElement);
    await tick();
    buttons('Full screen').click();
    await new Promise((resolve) => setTimeout(resolve, 5));
    assert.equal(state.player.error, 'Full screen is not available: not allowed');
});

test('without full screen in the browser there is no button for it', async () => {
    view = mount(playerElement);
    await tick();
    assert.equal(view.vm.fullscreenSupported, false);
    assert.equal(buttons('Full screen'), null);
});

test('keys: arrows skip, F is full screen and Escape closes, but not while typing', async (t) => {
    let fullscreens = 0;
    window.HTMLElement.prototype.requestFullscreen = () => { fullscreens++; return Promise.resolve(); };
    t.after(() => delete window.HTMLElement.prototype.requestFullscreen);
    view = mount(playerElement);
    watch.showPlayer('Show', '');
    state.player.seek = { url: 'stream?s=1', duration: 3725, offset: 0 };
    state.player.src = 'stream?s=1';
    await tick();
    const key = (target, k, extra = {}) => target.dispatchEvent(new window.KeyboardEvent('keydown', { key: k, bubbles: true, ...extra }));
    key(panel(), 'ArrowRight');
    assert.equal(state.player.src, 'stream?s=1&start=30');
    key(panel(), 'ArrowLeft');
    assert.equal(state.player.src, 'stream?s=1', 'back at the start');
    key(view.root.querySelector('input[aria-label="Position in the recording"]'), 'ArrowRight');
    assert.equal(state.player.src, 'stream?s=1', 'the seek bar handles its own arrows');
    key(panel(), 'f');
    assert.equal(fullscreens, 1);
    key(panel(), 'f', { ctrlKey: true });
    assert.equal(fullscreens, 1, 'not with Ctrl');
    key(panel(), 'Escape');
    await tick();
    assert.equal(state.player.open, false);
});

test('the player has its own controls instead of the browser\'s', async (t) => {
    let paused = true;
    const media = window.HTMLMediaElement.prototype;
    const original = { paused: Object.getOwnPropertyDescriptor(media, 'paused'), pause: Object.getOwnPropertyDescriptor(media, 'pause') };
    Object.defineProperty(media, 'paused', { get: () => paused, configurable: true });
    media.pause = function () { paused = true; this.dispatchEvent(new window.Event('pause')); };
    t.after(() => {
        Object.defineProperty(media, 'paused', original.paused);
        Object.defineProperty(media, 'pause', original.pause);
    });
    view = mount(playerElement);
    watch.showPlayer('Live', 'stream?x=1');
    await tick();
    assert.equal(video().hasAttribute('controls'), false, 'one progress bar, not two');
    assert.equal(view.root.querySelector('input[type=range][aria-label="Position in the recording"]'), null, 'live: no seek bar');
    // play and pause
    video().__played = false;
    buttons('Play').click();
    assert.equal(video().__played, true);
    paused = false;
    video().dispatchEvent(new window.Event('play'));
    await tick();
    buttons('Pause').click();
    await tick();
    assert.equal(paused, true);
    assert.ok(buttons('Play'));
    // clicking the picture plays and pauses too
    video().__played = false;
    video().click();
    assert.equal(video().__played, true);
    // mute and volume
    buttons('Mute').click();
    assert.equal(video().muted, true);
    video().dispatchEvent(new window.Event('volumechange'));
    await tick();
    assert.ok(buttons('Unmute'));
    const volume = view.root.querySelector('input[aria-label="Volume"]');
    assert.equal(volume.value, '0');
    volume.value = '0.5';
    volume.dispatchEvent(new window.Event('input'));
    video().dispatchEvent(new window.Event('volumechange'));
    await tick();
    assert.deepEqual([video().volume, video().muted], [0.5, false]);
    assert.ok(buttons('Mute'));
    volume.value = '0';
    volume.dispatchEvent(new window.Event('input'));
    assert.equal(video().muted, true, 'no volume is muted');
});

test('keys: Space plays and pauses, M mutes, but not on a button or while typing', async (t) => {
    let plays = 0;
    window.HTMLMediaElement.prototype.play = function () { plays++; return Promise.resolve(); };
    t.after(() => { window.HTMLMediaElement.prototype.play = function () { this.__played = true; return Promise.resolve(); }; });
    view = mount(playerElement);
    watch.showPlayer('Show', '');
    await tick();
    const key = (target, k) => target.dispatchEvent(new window.KeyboardEvent('keydown', { key: k, bubbles: true }));
    key(panel(), ' ');
    assert.equal(plays, 1);
    key(buttons('Close'), ' ');
    assert.equal(plays, 1, 'Space on a button presses the button');
    key(view.root.querySelector('input[aria-label="Volume"]'), 'm');
    assert.equal(video().muted, false);
    key(panel(), 'M');
    assert.equal(video().muted, true);
});

test('the player shows status and errors', async () => {
    view = mount(playerElement);
    state.player.status = 'Starting a recording';
    state.player.error = 'Nope';
    await tick();
    assert.match(view.root.querySelector('[role=status]').textContent, /Starting a recording/);
    assert.match(view.root.querySelector('[role=alert]').textContent, /Nope/);
});

test('a playback error is reported, and a live stream is retried first', async (t) => {
    t.mock.timers.enable({ apis: ['setTimeout'] });
    view = mount(playerElement);
    state.player.src = 'stream?x=1';
    state.player.live = true;
    await tick();
    video().dispatchEvent(new window.Event('error'));
    assert.match(state.player.status, /Waiting for the recording to start \(1\)/);
    video().removeAttribute('src');
    t.mock.timers.tick(3000);
    assert.equal(video().getAttribute('src'), 'stream?x=1');
    for (let i = 0; i < 5; i++) video().dispatchEvent(new window.Event('error'));
    assert.match(state.player.error, /could not be played/);
    video().dispatchEvent(new window.Event('playing'));
    assert.equal(state.player.error, '');
    assert.equal(state.player.status, '');
});

test('a recording that fails to play is not retried', async () => {
    view = mount(playerElement);
    state.player.src = 'stream?x=1';
    state.player.live = false;
    await tick();
    video().dispatchEvent(new window.Event('error'));
    assert.match(state.player.error, /could not be played/);
    state.player.src = '';
    await tick();
    state.player.error = '';
    video().dispatchEvent(new window.Event('error'));  // the video was cleared: not an error
    assert.equal(state.player.error, '');
});

// a recording with a seek bar, played 40 s from 600 s in, whose video then fails with the MediaError code given
async function failing(t, code) {
    t.mock.timers.enable({ apis: ['setTimeout'] });
    view = mount(playerElement);
    state.player.seek = { url: 'stream?s=1', duration: 3600, offset: 600 };
    state.player.src = 'stream?s=1&start=600';
    await tick();
    video().play = () => Promise.resolve();
    Object.defineProperty(video(), 'currentTime', { value: 40, configurable: true, writable: true });
    Object.defineProperty(video(), 'error', { value: { code, message: 'why' }, configurable: true });
    video().dispatchEvent(new window.Event('timeupdate'));
    video().dispatchEvent(new window.Event('error'));
}

const waited = async (t) => {
    t.mock.timers.tick(3000);
    for (let i = 0; i < 5; i++) await tick();
};

test('a dropped connection waits for the server and carries on from the same place', async (t) => {
    let up = false;
    stubFetch(() => (up ? { ok: true, json: {} } : { ok: false, status: 502, json: {} }));
    await failing(t, 2);
    video().dispatchEvent(new window.Event('error'));  // while a try is on its way
    assert.equal(state.player.src, 'stream?s=1&start=600', 'what is buffered plays on');
    await waited(t);
    assert.equal(state.player.src, 'stream?s=1&start=600', 'the server is still down');
    up = true;
    await waited(t);
    assert.equal(state.player.src, 'stream?s=1&start=640', 'nothing skipped');
    assert.equal(state.player.error, '');
});

test('a connection that stays down is given up on, without skipping', async (t) => {
    stubFetch(() => ({ ok: false, status: 502, json: {} }));
    await failing(t, 4);
    for (let i = 0; i < 20; i++) await waited(t);
    assert.match(state.player.error, /could not be played. It stopped at 10:40/);
    assert.equal(state.player.src, 'stream?s=1&start=600');
});

test('damaged video is skipped past', async (t) => {
    await failing(t, 3);
    assert.equal(state.player.src, 'stream?s=1&start=645');
});

test('a stream that ends well short of the recording is taken up again', async (t) => {
    stubFetch(() => ({ ok: true, json: {} }));
    t.mock.timers.enable({ apis: ['setTimeout'] });
    view = mount(playerElement);
    state.player.seek = { url: 'stream?s=1', duration: 3600, offset: 0 };
    state.player.src = 'stream?s=1';
    await tick();
    video().play = () => Promise.resolve();
    video().dispatchEvent(new window.Event('ended'));  // nothing played yet: asked for again, from the start
    video().removeAttribute('src');
    await waited(t);
    assert.equal(video().getAttribute('src'), 'stream?s=1');
    Object.defineProperty(video(), 'currentTime', { value: 3590, configurable: true });
    video().dispatchEvent(new window.Event('timeupdate'));
    video().removeAttribute('src');
    video().dispatchEvent(new window.Event('ended'));  // the real end
    await waited(t);
    assert.equal(video().getAttribute('src'), null);
});

test('there is no cast button when the browser cannot cast', async () => {
    view = mount(playerElement);
    await tick();
    assert.equal(view.vm.castSupported, false);
    assert.equal(buttons('Cast'), null);
});

const withRemotePlayback = (remote) => {
    Object.defineProperty(window.HTMLMediaElement.prototype, 'remote', { value: remote, configurable: true });
    return () => delete window.HTMLMediaElement.prototype.remote;
};

test('casting prompts for a device once one is available', async (t) => {
    let notify;
    const prompts = [];
    t.after(withRemotePlayback({
        watchAvailability: (callback) => { notify = callback; return Promise.resolve(1); },
        prompt: () => { prompts.push(1); return Promise.resolve(); },
    }));
    view = mount(playerElement);
    await tick();
    const cast = () => buttons('Cast');
    assert.equal(cast().disabled, true, 'no device yet');
    notify(true);
    await tick();
    assert.equal(cast().disabled, false);
    assert.match(cast().title, /Chromecast or AirPlay/);
    cast().click();
    assert.equal(prompts.length, 1);
});

test('casting: closing the picker is fine, other failures are shown', async (t) => {
    const failures = [];
    t.after(withRemotePlayback({
        watchAvailability: () => Promise.resolve(1),
        prompt: () => Promise.reject(failures.shift()),
    }));
    view = mount(playerElement);
    view.vm.castAvailable = true;
    await tick();
    for (const name of ['NotAllowedError', 'AbortError']) {
        failures.push(Object.assign(new Error('x'), { name }));
        view.vm.cast();
        await new Promise((resolve) => setTimeout(resolve, 5));
        assert.equal(state.player.error, '');
    }
    failures.push(Object.assign(new Error('no route'), { name: 'NotSupportedError' }));
    view.vm.cast();
    await new Promise((resolve) => setTimeout(resolve, 5));
    assert.equal(state.player.error, 'Casting failed: no route');
});

test('casting: browsers that cannot report availability still get a button', async (t) => {
    t.after(withRemotePlayback({ watchAvailability: () => Promise.reject(new Error('unsupported')), prompt: () => Promise.resolve() }));
    view = mount(playerElement);
    await new Promise((resolve) => setTimeout(resolve, 5));
    assert.equal(view.vm.castAvailable, true);
    view.unmount();
    const restore = withRemotePlayback({ watchAvailability: () => { throw new Error('unsupported'); }, prompt: () => Promise.resolve() });
    view = mount(playerElement);
    assert.equal(view.vm.castAvailable, true);
    restore();
});

test('casting from localhost explains why it will not work', async (t) => {
    t.after(withRemotePlayback({ watchAvailability: () => Promise.resolve(1), prompt: () => Promise.resolve() }));
    view = mount(playerElement);
    assert.match(view.vm.castHint, /Chromecast or AirPlay/, 'this page is opened with a network address');
    view.vm.hostname = 'localhost';
    assert.match(view.vm.castHint, /network address, not localhost/);
});

// ---- recording from the guide ----

const guideProgram = () => ({ program_id: 7001, epg_program_id: 'E1', epg_channel_id: '42', title: 'News',
    start: Date.now() + HOUR_MSEC, end: Date.now() + HOUR_MSEC + 600000 });
const press = (label) => view.root.querySelector(`button[aria-label="${label}"]`).click();

test('recording a program from the guide grid sends its channel', async () => {
    const calls = stubFetch(() => ({ result: 'program recording' }));
    view = mount(programRecordElement);
    // what the grid passes when a program is clicked
    state.selectedProgram = { program: guideProgram(), program_ids: [7001], epg_channels: ['42'] };
    await tick();
    assert.equal(view.root.querySelector('.modal-title').textContent, 'News');
    press('record');
    await tick();
    press('record');
    await tick();
    assert.equal(calls.length, 1, 'one request, however often it is pressed');
    assert.equal(calls[0].path, 'record_program');
    assert.equal(calls[0].params.epg_channel_id, '42');
    assert.equal(calls[0].params.program_id, '7001');
});

test('a program given no channel list still records on its own channel', async () => {
    // the grid used to pass an empty list, which sent "undefined" and nothing was recorded
    const calls = stubFetch(() => ({ result: 'program recording' }));
    view = mount(programRecordElement);
    state.selectedProgram = { program: guideProgram(), program_ids: [], epg_channels: [] };
    await tick();
    press('record');
    await tick();
    assert.equal(calls[0].params.epg_channel_id, '42');
    assert.equal(calls[0].params.program_id, '7001');
});

test('a programme on now can be watched live: it is booked and its recording played', async () => {
    const now = Date.now();
    addBox({ channels: { 4201: { id: 4201, epg_id: 42, name: 'ABC' } } });
    let booked = false;
    const calls = stubFetch((path) => {
        if (path === 'record_program') { booked = true; return { result: 'program recording' }; }
        if (path === 'active_recordings') {
            return booked ? [{ id: 9, program_id: 7001, terminal_id: TID, channel_id: '4201', record_start: now - 1000, record_end: now + HOUR_MSEC }] : [];
        }
        if (path === 'messages') return [];
        return {};
    });
    view = mount(programRecordElement);
    state.selectedProgram = { program: { ...guideProgram(), start: now - 60000, end: now + HOUR_MSEC }, program_ids: [7001], epg_channels: ['42'] };
    await tick();
    const button = [...view.root.querySelectorAll('button')].find((b) => b.textContent.trim() === 'Watch live');
    assert.ok(button, 'offered while it is on');
    button.click();
    for (let i = 0; i < 100 && !state.player.src; i++) {
        await wait(20);
    }
    const record = calls.find((c) => c.path === 'record_program');
    assert.deepEqual(record.params, { epg_program_id: 'E1', program_id: '7001', epg_channel_id: '42' });
    assert.equal(state.player.src, `stream?terminal_id=${encodeURIComponent(TID)}&recording_id=9`);
    assert.deepEqual(state.player.cleanup, { terminal_id: TID, program_id: 7001, recording_id: 9 });
    assert.equal(calls.some((c) => c.path === 'change_channel' || c.path === 'send_remote_key'), false, 'the TV is left alone');
    state.player.cleanup = null;
});

test('a programme that is not on now has no Watch live', async () => {
    view = mount(programRecordElement);
    state.selectedProgram = { program: { ...guideProgram(), start: Date.now() + HOUR_MSEC, end: Date.now() + 2 * HOUR_MSEC },
        program_ids: [7001], epg_channels: ['42'] };
    await tick();
    assert.equal([...view.root.querySelectorAll('button')].some((b) => b.textContent.trim() === 'Watch live'), false);
});

test('searching gives the channel each match is on', async () => {
    const calls = stubFetch(() => ({ result: 'program recording' }));
    view = mount(programRecordElement);
    state.selectedProgram = { program: guideProgram(), program_ids: [7001, 7002], epg_channels: ['42', '43'] };
    await tick();
    view.root.querySelectorAll('[role=radiogroup] button')[1].click();
    await tick();
    press('record');
    await tick();
    assert.deepEqual([calls[0].params.epg_channel_id, calls[0].params.program_id], ['43', '7002']);
});

// ---- series and search ----

test('series are listed by name without reordering the data they came from', async () => {
    addBox({ channels: {} });
    const series = [
        { id: 'S2', name: 'Zebra', terminal_id: TID, channel_id: '10', latest_season: '1', latest_episode: '2' },
        { id: 'S1', name: 'Alpha', terminal_id: TID, channel_id: '10', latest_season: '1', latest_episode: '3' },
    ];
    view = mount(seriesRecordingsElement, { series });
    const names = [...view.root.querySelectorAll('.fw-semibold')].map((e) => e.textContent.trim());
    assert.deepEqual(names, ['Alpha', 'Zebra']);
    assert.match(view.root.textContent, /Last recorded S1 E3/);
    assert.deepEqual(series.map((s) => s.id), ['S2', 'S1'], 'the original order is untouched');
    view.unmount();
    view = mount(seriesRecordingsElement, { series: null });
    assert.match(view.root.textContent, /Loading/);
    view.unmount();
    view = mount(seriesRecordingsElement, { series: [] });
    assert.match(view.root.textContent, /No series are being recorded/);
});

test('searching the guide shows results, and a failed search stops the spinner', async () => {
    const program = { title: 'News', start: 1, end: 2, series_no: '', episode_no: '', episode_title: '', synopsis: 's', series_link: 'SL' };
    stubFetch(() => [{ match: 1, program, program_ids: [1], epg_channels: ['500'] }]);
    view = mount(searchGuideElement);
    view.vm.searchQuery = 'news';
    await view.vm.findPrograms();
    await new Promise((resolve) => setTimeout(resolve, 20));
    assert.equal(view.vm.foundPrograms.length, 1);
    assert.equal(view.vm.searching, false);

    const calls = stubFetch(() => ({ ok: false, status: 400, json: {} }));
    const log = console.log;
    console.log = () => {};
    try {
        view.vm.searchQuery = null;
        view.vm.findPrograms();
        assert.equal(calls.length, 0, 'nothing to search for');
        view.vm.searchQuery = 'weather';
        view.vm.findPrograms();
        await wait();
    } finally {
        console.log = log;
    }
    assert.deepEqual(calls[0].params, { name: 'weather' });
    assert.equal(view.vm.searching, false, 'the spinner is not left running');
    assert.equal(view.vm.failed, true);
    assert.match(view.root.textContent, /did not work/);
    assert.deepEqual(view.vm.foundPrograms, []);
});

test('each box shows which kind it is', () => {
    const fetchBox = mount(boxElement, { box: addBox() });
    assert.equal(fetchBox.root.querySelector('.box-icon').getAttribute('title'), 'Fetch box');
    assert.equal(fetchBox.root.querySelector('.box-link').getAttribute('href'), 'https://www.fetchtv.com.au/');
    fetchBox.unmount();
    const phoenixBox = mount(boxElement, { box: addBox({ hardware: { name: 'Phoenix', type: 'Tvheadend' },
        kind: 'phoenix', capabilities: PHOENIX_CAN, link: { url: 'http://192.0.2.10:80/', title: 'Phoenix' }, tuners: { total: 3, in_use: 1, busy: [{ channels: ['Example One'], use: 'Recording' }] }, web_url: 'http://192.0.2.10:9981/',
        phoenix_version: '2026.01.30 build 6',
        latest_release: { version: '2026.01.31 build 7', url: 'https://example.com/releases' } }) });
    assert.equal(phoenixBox.root.querySelector('.box-link').getAttribute('href'), 'http://192.0.2.10:80/');
    assert.match(text(phoenixBox.root), /2 of 3 free/);
    const slots = [...phoenixBox.root.querySelectorAll('.tuner')].map((slot) => slot.getAttribute('title'));
    assert.deepEqual(slots, ['Recording: Example One', 'Free', 'Free']);
    assert.equal(phoenixBox.root.querySelector('.box-icon').getAttribute('title'), 'Phoenix box');
    phoenixBox.unmount();
});

test('a little space in use on a big drive does not read as none', () => {
    for (const [free, expected] of [[999, '1 GB used (<1%)'], [1000, '0 B used (0%)'], [500, '500 GB used (50%)']]) {
        const view = mount(boxElement, { box: addBox({ storage: { recordings_space: 1000, free_space: free } }) });
        assert.ok(view.root.textContent.includes(expected), `${free} free: ${expected}`);
        view.unmount();
    }
});

test('the player shows that it is loading until the picture starts, and says when a channel does not', async () => {
    const view = mount(playerElement);
    const loading = () => view.root.querySelector('.player-loading')?.textContent.trim();
    const video = view.root.querySelector('video');
    const send = async (name) => { video.dispatchEvent(new window.Event(name)); await tick(); };
    Object.assign(state.player, { open: true, external: false, live: true, channel: true, error: '',
        status: 'Tuning to the channel...', src: '' });
    await tick();
    assert.equal(loading(), 'Tuning to the channel...');
    state.player.src = 'live?channel_id=1';
    await tick();
    assert.equal(loading(), 'Tuning to the channel...');
    await send('playing');
    assert.equal(loading(), undefined);
    await send('waiting');   // it stalled
    assert.equal(loading(), 'Starting the channel...');
    await send('error');
    assert.equal(loading(), undefined);
    assert.match(state.player.error, /channel did not start/);
    state.player.channelSource = 'IPTV';
    await send('error');
    assert.match(state.player.error, /IPTV stream/);
    state.player.channelSource = 'Aerial';
    await send('error');
    assert.match(state.player.error, /shared tuners/);
    state.player.channelSource = '';
    Object.assign(state.player, { open: false, src: '', channel: false, live: false, error: '' });
    await tick();
    view.unmount();
});

test('after a scan a channel it did not test says so, and one opened live has no bit rate to give', async () => {
    const { channelsElement } = (await import('../www/js/components/channels-card.js')).default();
    const stream = (source, channel) => channelsElement.methods.stream.call({ best: { source } }, channel);
    assert.equal(stream('scan', { status: 'listed' }), 'Not tested');
    assert.equal(stream('listing', { status: 'listed' }), '');
    assert.equal(stream('scan', { status: 'working', video: 'H.264', megabits: 0 }), '');
});

test('a Phoenix series marks only the channel it is recorded on', async () => {
    const booking = (await import('../www/js/booking.js')).default();
    addBox({ capabilities: PHOENIX_CAN });
    const [terminalId] = Object.keys(state.boxes);
    state.seriesRecordings = [{ id: 'T:Show', terminal_id: terminalId, channel_id: '7' }];
    const show = (channel) => booking.status({ series_link: 'T:Show', program_id: 1, epg_channel_id: channel }).kind;
    assert.deepEqual([show(7), show(8)], ['S', '']);
    assert.equal(booking.status({ series_link: 'T:Show', program_id: 1 }, [1], ['8', '7']).kind, 'S');
    delete state.boxes[terminalId].capabilities;
    assert.equal(show(8), 'S', 'a Fetch box goes by the series alone');
    state.seriesRecordings = null;
});

test('an internet channel not yet tested says IPTV, and one the box lists as HD says so', async () => {
    const booking = (await import('../www/js/booking.js')).default();
    addBox({ capabilities: PHOENIX_CAN });
    state.bestChannels = { sources: { 2: 'IPTV' } };
    const label = (id, hd) => booking.channelQuality({ id, name: 'One HD', high_definition: hd }).label;
    assert.deepEqual([label('1', false), label('2', false), label('3', true)], ['', 'IPTV', 'HD']);
    state.bestChannels = null;
});

test('a Phoenix box card shows what is on a chosen channel and watches it here, leaving the TV alone', async () => {
    const now = Date.now();
    const calls = stubFetch((path) => (path === 'on_now'
        ? { 1: { title: 'News', start: now - 1000, end: now + 60000 }, 2: { title: 'Match', start: now - 1000, end: now + 60000 } }
        : { url: 'live?channel_id=2' }));
    const channel = (id, name, number) => ({ id: String(id), epg_id: id, name, number, channel_type: 'Television', image_url: '' });
    // the reply is read over several turns, then Vue redraws
    const settled = async () => { await new Promise((done) => setTimeout(done, 0)); await tick(); };
    const view = mount(boxElement, { box: addBox({ capabilities: { remote: false, live: true },
        channels: { 1: channel(1, 'One', 2), 2: channel(2, 'Two', 5) } }) });
    await settled();
    const title = () => view.root.querySelector('.live-now .h5').textContent.trim();
    assert.equal(title(), 'News', 'the first channel by number');
    view.root.querySelector('.live-pick').click();
    assert.equal(view.root.querySelector('.modal-title').textContent, 'Choose a channel');
    [...view.root.querySelectorAll('.modal .list-group-item')][1].click();
    await settled();
    assert.equal(title(), 'Match');
    assert.equal(localStorage.getItem('fetchtvweb.live-channel'), '2');
    view.root.querySelector('.live-watch').click();
    await settled();
    assert.equal(state.player.src, 'live?channel_id=2');
    assert.equal(calls.some((c) => c.path === 'change_channel' || c.path === 'send_remote_key'), false);
    localStorage.removeItem('fetchtvweb.live-channel');
    Object.assign(state.player, { open: false, src: '', live: false, channel: false, status: '' });
    view.unmount();
});

test('the player records what is on the channel being watched, and can stop it again', async () => {
    const now = Date.now();
    const calls = stubFetch((path) => (path === 'on_now'
        ? { 7: { title: 'News', program_id: 70, epg_program_id: 70, start: now - 1000, end: now + 60000 } } : {}));
    const settled = async () => { await new Promise((done) => setTimeout(done, 0)); await tick(); };
    const view = mount(playerElement);
    const button = () => view.root.querySelector('.player-record');
    state.activeRecordings = [];
    Object.assign(state.player, { open: true, external: false, channel: true, channelId: '7', src: '', status: '', error: '' });
    await settled();
    assert.equal(button().textContent.trim(), 'Record');
    button().click();
    await settled();
    const booked = calls.find((c) => c.path === 'record_program');
    assert.deepEqual(booked.params, { epg_program_id: '70', program_id: '70', epg_channel_id: '7' });
    state.activeRecordings = [{ program_id: 70, terminal_id: 'phoenix' }];
    await settled();
    assert.equal(button().textContent.trim(), 'Stop recording');
    state.player.channelId = '8';   // nothing listed there
    await settled();
    assert.equal(button().disabled, true);
    Object.assign(state.player, { open: false, channel: false, channelId: '' });
    state.activeRecordings = null;
    await tick();
    assert.equal(button(), null);
    view.unmount();
});

test('a paused channel shows how far behind it is, and can skip back to live', async (t) => {
    t.mock.timers.enable({ apis: ['setInterval', 'Date'], now: 1000000 });
    const view = mount(playerElement);
    const video = view.root.querySelector('video');
    let current = 0;
    Object.defineProperty(video, 'currentTime', { get: () => current, set: (v) => { current = v; }, configurable: true });
    Object.assign(state.player, { open: true, external: false, live: true, channel: true, channelId: '', status: '',
        error: '', src: 'live?channel_id=1' });
    await tick();
    video.dispatchEvent(new window.Event('playing'));
    current = 10;
    t.mock.timers.tick(12000);
    await tick();
    assert.ok(view.root.querySelector('.player-live'), 'two seconds is live');
    t.mock.timers.tick(63000);   // paused: the picture does not move
    await tick();
    assert.equal(view.root.querySelector('.player-behind').textContent.trim(), '1:05 behind live');
    view.root.querySelector('.player-go-live').click();
    await tick();
    assert.equal(video.getAttribute('src'), 'live?channel_id=1');
    assert.equal(view.root.querySelector('.player-behind'), null);
    Object.assign(state.player, { open: false, src: '', channel: false, live: false });
    await tick();
    view.unmount();
});

test('a channel that is behind can be fast forwarded, back to normal speed once caught up', async (t) => {
    t.mock.timers.enable({ apis: ['setInterval', 'Date'], now: 1000000 });
    const view = mount(playerElement);
    const video = view.root.querySelector('video');
    const button = () => view.root.querySelector('.player-speed');
    const key = (name) => view.root.querySelector('.player-window')
        .dispatchEvent(new window.KeyboardEvent('keydown', { key: name, bubbles: true }));
    let current = 0;
    let played = 0;
    Object.defineProperty(video, 'currentTime', { get: () => current, configurable: true });
    video.play = () => { played++; };
    Object.assign(state.player, { open: true, external: false, live: true, channel: true, channelId: '', status: '',
        error: '', seek: null, src: 'live?channel_id=1' });
    await tick();
    video.dispatchEvent(new window.Event('playing'));
    await tick();
    assert.equal(button(), null, 'nothing to catch up with');
    key('ArrowRight');
    assert.equal(video.playbackRate, 1);
    t.mock.timers.tick(65000);
    await tick();
    played = 0;
    assert.match(button().previousElementSibling.getAttribute('aria-label'), /^(Play|Pause)$/, 'beside pause/play');
    button().click();
    await tick();
    assert.equal(video.playbackRate, 2);
    assert.equal(played, 1, 'it was paused');
    assert.match(button().textContent, /2×/);
    key('ArrowRight');
    assert.equal(video.playbackRate, 4);
    video.dispatchEvent(new window.Event('waiting'));
    assert.equal(video.playbackRate, 2, 'slower when the video cannot keep up');
    key('ArrowLeft');
    assert.equal(video.playbackRate, 1);
    for (const speed of [2, 4, 8, 1, 2]) {
        button().click();
        assert.equal(video.playbackRate, speed);
    }
    // Play during a fast forward goes on at normal speed, without pausing
    const play = button().previousElementSibling;
    let paused = false;
    let pauses = 0;
    Object.defineProperty(video, 'paused', { get: () => paused, configurable: true });
    video.pause = () => { pauses++; paused = true; video.dispatchEvent(new window.Event('pause')); };
    video.dispatchEvent(new window.Event('play'));
    await tick();
    assert.equal(play.getAttribute('aria-label'), 'Play');
    play.click();
    await tick();
    assert.deepEqual([video.playbackRate, pauses], [1, 0]);
    assert.equal(play.getAttribute('aria-label'), 'Pause');
    play.click();
    await tick();
    assert.equal(pauses, 1);
    assert.equal(play.getAttribute('aria-label'), 'Play');
    button().click();   // straight from a pause
    assert.equal(video.playbackRate, 2);
    paused = false;
    current = 60;
    t.mock.timers.tick(1000);
    await tick();
    assert.equal(video.playbackRate, 1, 'caught up');
    // a recording still being made has no seek bar: it can always be fast forwarded
    Object.assign(state.player, { channel: false, src: 'stream?recording_id=1' });
    await tick();
    button().click();
    assert.equal(video.playbackRate, 2);
    Object.assign(state.player, { open: false, src: '', live: false });
    await tick();
    assert.equal(video.playbackRate, 1);
    assert.equal(button(), null);
    view.unmount();
});

test('an advertisement break offers to skip to its end', async () => {
    const view = mount(playerElement);
    Object.assign(state.player, { open: true, external: false, title: 'Show', src: 'stream?recording_id=1',
        seek: { url: 'stream?recording_id=1', duration: 1000, offset: 0, breaks: [[100, 200]] } });
    await tick();
    const video = view.root.querySelector('video');
    let current = 50;
    Object.defineProperty(video, 'currentTime', { get: () => current, set: (v) => { current = v; }, configurable: true });
    const at = async (seconds) => {
        current = seconds;
        video.dispatchEvent(new window.Event('timeupdate'));
        await tick();
        return view.root.querySelector('.player-skip-ad');
    };
    assert.equal(await at(50), null);
    assert.equal(await at(199), null, 'nearly over');
    const button = await at(120);
    assert.match(button.textContent, /Skip ad/);
    button.click();
    await tick();
    assert.equal(state.player.seek.offset, 200);
    assert.equal(state.player.src, 'stream?recording_id=1&start=200');
    assert.equal(view.root.querySelector('.player-skip-ad'), null);
    Object.assign(state.player, { open: false, src: '', seek: null });
    await tick();
    view.unmount();
});

test('a recording that fails part way carries on a little further, a few times', async () => {
    const view = mount(playerElement);
    Object.assign(state.player, { open: true, external: false, live: false, channel: false, error: '', title: 'Show',
        src: 'stream?recording_id=2', seek: { url: 'stream?recording_id=2', duration: 1000, offset: 100 } });
    await tick();
    const video = view.root.querySelector('video');
    Object.defineProperty(video, 'error', { value: { code: 3, message: 'damaged' } });
    for (const offset of [105, 115, 130]) {
        video.dispatchEvent(new window.Event('error'));
        await tick();
        assert.equal(state.player.seek.offset, offset);
        assert.equal(state.player.error, '');
    }
    video.dispatchEvent(new window.Event('error'));
    await tick();
    assert.match(state.player.error, /could not be played\. It stopped at 2:10\./);
    Object.assign(state.player, { open: false, src: '', seek: null, error: '' });
    await tick();
    view.unmount();
});

test('a partly watched recording offers to resume, and the position is saved as it plays', async () => {
    const calls = stubFetch(() => ({ url: 'stream?recording_id=2', duration: 1000, seekable: true, resume: 300 }));
    const watch = (await import('../www/js/watch.js')).default();
    const view = mount(playerElement);
    const video = view.root.querySelector('video');
    let current = 0;
    Object.defineProperty(video, 'currentTime', { get: () => current, set: (v) => { current = v; }, configurable: true });
    const saved = () => calls.filter((c) => c.path === 'save_position').map((c) => c.params.position);
    for (const [button, src] of [['.player-resume-on', 'stream?recording_id=2&start=300'],
        ['.player-from-start', 'stream?recording_id=2']]) {
        await watch.watchRecording({ id: 2, terminal_id: 't1', name: 'Show' });
        await tick();
        assert.equal(state.player.src, '', 'nothing plays until it is chosen');
        assert.match(view.root.querySelector('.player-resume-on').textContent, /Resume from 5:00/);
        view.root.querySelector(button).click();
        await tick();
        assert.equal(state.player.src, src);
        assert.equal(view.root.querySelector('.player-resume'), null);
    }
    calls.length = 0;
    watch.closePlayer();
    assert.deepEqual(saved(), [], 'closed before anything played: what was saved is kept');

    await watch.watchRecording({ id: 2, terminal_id: 't1', name: 'Show' });
    view.root.querySelector('.player-resume-on') || await tick();
    watch.startAt(300);
    await tick();
    calls.length = 0;
    for (const at of [1, 2, 12]) {
        current = at;
        video.dispatchEvent(new window.Event('timeupdate'));
    }
    video.dispatchEvent(new window.Event('pause'));
    window.dispatchEvent(new window.Event('pagehide'));
    watch.closePlayer();
    assert.deepEqual(saved(), ['301', '312', '312', '312', '312']);
    view.unmount();
});

test('favourite channels are starred, and the guide and picker can show only those', async () => {
    const store = (await import('../www/js/store.js')).default();
    const { guideElement } = (await import('../www/js/components/tvguide-grid.js')).default();
    const { channelElement } = (await import('../www/js/components/modal-channels.js')).default();
    const calls = stubFetch((path, params) => path === 'set_favourite'
        ? { favourites: params.favourite === 'true' ? ['2'] : [] } : {});
    state.bestChannels = { channels: [], favourites: [] };
    state.epg = [1, 2].map((id) => ({ channel: { id, name: 'Channel ' + id }, programs: [], regionIds: [], regions: [] }));
    const channel = (id) => ({ id, epg_id: id, number: id, name: 'Channel ' + id, channel_type: 'Television' });
    const box = addBox();
    state.boxes[box.terminal_id].channels = { 1: channel(1), 2: channel(2) };
    const guide = mount(guideElement);
    const picker = mount(channelElement, { boxId: box.terminal_id, pick: true });
    await tick();
    const rows = () => [guide.root.querySelectorAll('.guide-row').length,
        picker.root.querySelectorAll('.list-group-item').length];
    assert.equal(guide.root.querySelector('.favourites-only'), null, 'nothing to filter by yet');
    guide.root.querySelectorAll('.favourite')[1].click();
    await new Promise((resolve) => setTimeout(resolve, 10));
    assert.deepEqual(calls.at(-1), { path: 'set_favourite', params: { epg_id: '2', favourite: 'true' } });
    assert.deepEqual(rows(), [2, 2]);
    guide.root.querySelector('.favourites-only').click();
    await tick();
    assert.deepEqual(rows(), [1, 1]);
    guide.root.querySelector('.favourite').click();
    await new Promise((resolve) => setTimeout(resolve, 10));
    assert.deepEqual(rows(), [2, 2], 'with no favourites left everything is shown');
    store.setFavouritesOnly(false);
    state.bestChannels = null;
    state.epg = null;
    guide.unmount();
    picker.unmount();
});

test('the Channels page says where a channel comes from, not what the box calls HD', async () => {
    const { channelsElement } = (await import('../www/js/components/channels-card.js')).default();
    const channel = (id, hd) => ({ channel_id: String(id), epg_id: id, number: String(id), name: 'Channel ' + id,
        status: 'listed', hd, alternatives: [] });
    const best = { source: 'listing', ids: 3, regions: [], not_working: [],
        channels: [channel(1, false), channel(2, false), channel(3, true)],
        sources: { 1: 'Aerial', 2: 'IPTV', 3: 'IPTV' } };
    stubFetch((path) => path === 'channels' ? best : {});
    const view = mount(channelsElement);
    await new Promise((resolve) => setTimeout(resolve, 10));
    const rows = [...view.root.querySelectorAll('.item-row')].map((row) =>
        [...row.querySelectorAll('.channel-picture, .channel-source')].map((badge) => badge.textContent.trim()));
    assert.deepEqual(rows, [['Aerial'], ['IPTV'], ['IPTV']]);
    state.bestChannels = null;
    view.unmount();
});

test('a Phoenix box’s channels are scanned like a Fetch box’s, by opening them', async () => {
    const { channelsElement } = (await import('../www/js/components/channels-card.js')).default();
    const box = addBox();
    state.boxes[box.terminal_id].capabilities = PHOENIX_CAN;
    const one = { channel_id: '1', epg_id: 1, number: '1', name: 'One', status: 'working', video: 'H.264', megabits: 0,
        width: 1920, height: 1080, interlaced: true, detail: '', alternatives: [] };
    const radio = { ...one, channel_id: '2', epg_id: 2, number: '2', name: 'Two', video: null, width: 0, height: 0,
        interlaced: null, detail: 'audio only' };
    const best = { source: 'scan', ids: 3, regions: [], untested: ['4'], channels: [one, radio],
        scan: { counts: { working: 2, 'no answer': 1 }, complete: true },
        not_working: [{ channel_id: '3', number: '3', name: 'Three', status: 'no answer', reason: 'it did not answer' }] };
    const calls = stubFetch((path) => (path === 'channels' ? best : { running: false, log: [] }));
    const settle = () => new Promise((resolve) => setTimeout(resolve, 10));
    const view = mount(channelsElement);
    await settle();
    const card = view.root.querySelector('.channel-scan').textContent;
    assert.match(card, /Opens each channel for a few seconds/);
    assert.match(view.root.textContent, /2 channels answered, 1 did not, 1 not tested/);
    assert.match(view.root.textContent, /Channels that did not answer/);
    assert.equal(view.root.querySelector('#channelRegion'), null);
    assert.deepEqual([...view.root.querySelectorAll('.channel-picture')].map((b) => b.textContent.trim()),
        ['1080i', 'Audio only']);
    assert.equal(view.root.querySelector('img.channel-logo').title, 'One');
    view.root.querySelector('.test-rest').click();
    await settle();
    const asked = calls.find((c) => c.path === 'start_channel_scan');
    assert.equal(asked.params.untested, 'true');
    assert.match(view.root.querySelector('.test-rest').textContent, /Test 2 not tested or not answering/);
    const words = async (untested, silent) => {
        state.bestChannels = {...best, untested, not_working: silent};
        await tick();
        return view.root.querySelector('.test-rest').textContent.trim();
    };
    assert.equal(await words([], best.not_working), 'Retry the 1 that did not answer');
    assert.equal(await words(['4'], []), 'Test the 1 not yet tested');
    state.bestChannels = null;
    state.boxes[box.terminal_id].capabilities = undefined;
    view.unmount();
});

test('the Channels page lists every channel when asked to', async () => {
    const store = (await import('../www/js/store.js')).default();
    const { channelsElement } = (await import('../www/js/components/channels-card.js')).default();
    const box = addBox();
    const channel = (id) => ({ id, epg_id: id, number: id, name: 'Channel ' + id, high_definition: false });
    state.boxes[box.terminal_id].channels = { 1: channel(1), 2: channel(2), 3: channel(3) };
    const entry = (id) => ({ channel_id: String(id), epg_id: id, number: String(id), name: 'Channel ' + id,
        status: 'listed', hd: false });
    stubFetch((path) => path === 'channels' ? { source: 'listing', ids: 3, regions: [], not_working: [],
        channels: [{ ...entry(1), alternatives: [entry(2)] }] } : {});
    const view = mount(channelsElement);
    await new Promise((resolve) => setTimeout(resolve, 10));
    const names = () => [...view.root.querySelectorAll('.col-lg-7 .fw-semibold')].map((e) => e.textContent.trim());
    assert.deepEqual(names(), ['Channel 1']);
    store.setShowAllChannels(true);
    await tick();
    assert.deepEqual(names(), ['Channel 1', 'Channel 2', 'Channel 3']);
    store.setShowAllChannels(false);
    state.bestChannels = null;
    view.unmount();
});

test('a Fetch box keeps its remote and now-playing panel, and gains nothing meant for Phoenix', async () => {
    const booking = (await import('../www/js/booking.js')).default();
    const card = mount(boxElement, { box: addBox() });
    assert.ok(card.root.querySelector('.now-playing') && card.root.querySelector('.remote'));
    for (const only of ['.live-now', '.box-tuners', '.box-versions']) {
        assert.equal(card.root.querySelector(only), null, only);
    }
    assert.equal(booking.channelQuality({ id: '1', name: 'One' }).label, '', 'no SD or IPTV label');
    card.unmount();
    // live TV on a Fetch box plays a recording: it has its own seek bar, not the channel's controls
    const player = mount(playerElement);
    Object.assign(state.player, { open: true, external: false, live: true, channel: false, channelId: '', status: '',
        error: '', src: 'stream?recording_id=1', seek: { duration: 60, offset: 0 } });
    await tick();
    for (const only of ['.player-record', '.player-go-live', '.player-live', '.player-behind']) {
        assert.equal(player.root.querySelector(only), null, only);
    }
    assert.ok(player.root.querySelector('input[type="range"]'), 'can still be rewound');
    Object.assign(state.player, { open: false, src: '', live: false, seek: null });
    await tick();
    player.unmount();
});

test('a paired Phoenix box has the remote and what the TV shows, in place of a channel to watch here', async () => {
    const calls = stubFetch(() => ({}));
    const channels = { 10: { id: 10, epg_id: 10, name: 'Example One', number: 2, channel_type: 'Television' } };
    const paired = (state) => addBox({ capabilities: { ...PHOENIX_CAN, remote: true }, channels, state });
    view = mount(boxElement, { box: paired({ play_state: 'IDLE', channel_id: '' }) });
    await wait();
    assert.equal(view.root.querySelector('.live-now'), null);
    assert.ok(view.root.querySelector('.now-playing'));
    assert.equal(buttons('channel').disabled, false, 'its menu is showing');
    assert.equal(buttons('pause').disabled, true);
    view.unmount();

    view = mount(boxElement, { box: paired({ play_state: 'PLAYING', channel_id: '', media_title: 'A Film', pausable: false }) });
    await wait();
    assert.match(text(view.root.querySelector('.now-playing')), /A Film/);
    assert.deepEqual(['play', 'pause', 'stop'].map((name) => buttons(name).disabled), [true, true, false]);
    view.unmount();

    view = mount(boxElement, { box: paired({ play_state: 'PLAYING', channel_id: '10', pausable: true }) });
    await wait();
    assert.deepEqual(['play', 'pause'].map((name) => buttons(name).disabled), [false, false]);
    calls.length = 0;
    buttons('watch live').click();
    await wait();
    assert.equal(calls.some((c) => c.path === 'send_remote_key'), false, 'nothing is recorded to watch it');
    watch.closePlayer();
});

test('each tuner of a paired Phoenix box is shown, and which is for the TV only', () => {
    const slots = [{ name: 'Tuner 1', tv: false, free: true },
        { name: 'Tuner 2', tv: false, free: false, use: 'Recording', channels: ['Example Two'] },
        { name: 'Tuner 4', tv: true, free: false, use: 'Live TV', channels: ['Example One'] }];
    view = mount(boxElement, { box: addBox({ capabilities: PHOENIX_CAN, tuners: { total: 2, in_use: 1, busy: [], slots } }) });
    assert.match(text(view.root), /1 of 2 free to record or stream/);
    const tiles = [...view.root.querySelectorAll('.tuner')].map((tile) => text(tile));
    assert.match(tiles[0], /Tuner 1.*Free.*Ready/s);
    assert.match(tiles[1], /Tuner 2.*Recording.*Example Two/s);
    assert.match(tiles[2], /Tuner 4 · TV only.*Live TV.*Example One$/s);
});

test('the tuners of a Fetch box are worked out from what it records and shows', async () => {
    const channels = { 10: { id: 10, name: 'Example One', multiplex: '1:1' }, 11: { id: 11, name: 'Example Two', multiplex: '1:1' },
        12: { id: 12, name: 'Example Three', multiplex: '1:2' } };
    const recording = (id, channel_id, start = -1000) => recordingData({ id, channel_id,
        record_start: Date.now() + start, record_end: Date.now() + 600_000 });
    state.activeRecordings = [recording(1, '10'), recording(2, '11'), recording(3, '12', 300_000), recording(4, '99')];
    view = mount(boxElement, { box: addBox({ hardware: { name: 'Gen4', type: 'PVR', tuners_available: 3 }, channels }) });
    const tiles = () => [...view.root.querySelectorAll('.tuner')].map((tile) => [...tile.children].map((line) => text(line).trim()).join(' '));
    assert.match(text(view.root), /1 of 3 free to record/);
    assert.deepEqual(tiles(), ['Tuner 1 Recording Example One, Example Two', 'Tuner 2 Recording Show', 'Tuner 3 Free Ready',
        'TV only Live TV Example One'], 'one multiplex, one tuner; not yet started, none');
    state.boxes[TID].is_in_standby = true;
    state.activeRecordings = [];
    await tick();
    assert.match(text(view.root), /3 of 3 free to record/);
    assert.equal(tiles()[3], 'TV only Free Ready');
});

test('the versions of a Phoenix box are under its name', () => {
    view = mount(boxElement, { box: addBox({ capabilities: PHOENIX_CAN, server_version: '4.3-1~x', tuners: { total: 1, in_use: 0, busy: [] } }) });
    const versions = view.root.querySelector('.box-versions');
    assert.equal(text(versions).trim(), 'Tvheadend 4.3-1');
    assert.ok(versions.compareDocumentPosition(view.root.querySelector('.box-tuners')) & 4, 'before the tuners');
});

test('a box card links to the pages the box has, and has no row for them when there are none', () => {
    view = mount(boxElement, { box: addBox({ capabilities: PHOENIX_CAN, links: [
        { url: 'http://192.0.2.10:80/', label: 'Phoenix UI', icon: 'bi-fire', title: 'Open Phoenix' },
        { url: 'http://192.0.2.10:9981/', label: 'Tvheadend UI', icon: 'bi-broadcast', title: 'Open Tvheadend' }] }) });
    const links = [...view.root.querySelectorAll('.box-links a')];
    assert.deepEqual(links.map((link) => [text(link).trim(), link.getAttribute('href'), link.target]), [
        ['Phoenix UI', 'http://192.0.2.10:80/', '_blank'],
        ['Tvheadend UI', 'http://192.0.2.10:9981/', '_blank']]);
    view.unmount();
    view = mount(boxElement, { box: addBox() });
    assert.equal(view.root.querySelector('.box-links'), null);
});

test('a Phoenix box says whether a newer version is out', () => {
    const url = 'https://example.com/releases';
    const show = (phoenix_version, version) => {
        view?.unmount();
        view = mount(boxElement, { box: addBox({ capabilities: PHOENIX_CAN, phoenix_version, latest_release: version && { version, url } }) });
        return text(view.root.querySelector('.box-versions')).replace(/\s+/g, ' ').trim();
    };
    assert.equal(show('2026.01.30 build 9', '2026.01.31 build 10'), 'Phoenix 2026.01.30 build 9 Update available');
    assert.equal(view.root.querySelector('.box-update').title, 'Phoenix 2026.01.31 build 10');
    assert.equal(view.root.querySelector('.box-update').getAttribute('href'), url);
    assert.equal(show('2026.01.31 build 10', '2026.01.31 build 10'), 'Phoenix 2026.01.31 build 10 Up to date');
    assert.equal(show('2026.02.01 build 11', '2026.01.31 build 10'), 'Phoenix 2026.02.01 build 11 Up to date');
    assert.equal(show('2026.01.31 build 10', null), 'Phoenix 2026.01.31 build 10', 'GitHub did not say');
    assert.equal(show('', '2026.01.31 build 10'), 'Latest Phoenix release: 2026.01.31 build 10', 'not paired');
    assert.equal(view.root.querySelector('.box-release a').getAttribute('href'), url);
});

test('the Channels page shows what is on each channel now', async () => {
    const { channelsElement } = (await import('../www/js/components/channels-card.js')).default();
    const channel = (id) => ({ channel_id: String(id), epg_id: id, number: String(id), name: 'Channel ' + id,
        status: 'listed', hd: false, alternatives: [] });
    const now = Date.now();
    stubFetch((path) => {
        if (path === 'on_now') {
            return { 1: { title: 'The News', start: now - 60000, end: now + 60000 },
                2: { title: 'Over', start: now - 120000, end: now - 60000 } };
        }
        return path === 'channels' ? { source: 'listing', ids: 2, regions: [], not_working: [],
            channels: [channel(1), channel(2)] } : {};
    });
    const view = mount(channelsElement);
    await new Promise((resolve) => setTimeout(resolve, 10));
    const on = [...view.root.querySelectorAll('.item-row .programme-title')];
    assert.equal(on.length, 1, 'only what has not ended');
    assert.match(on[0].textContent, /The News\s+· Until /);
    state.bestChannels = null;
    view.unmount();
});

test('the Channels page of a Fetch box plays a channel by recording what is on it', async () => {
    const { channelsElement } = (await import('../www/js/components/channels-card.js')).default();
    addBox();
    const channel = (id) => ({ channel_id: String(id), epg_id: id, number: String(id), name: 'Channel ' + id,
        status: 'listed', hd: false, alternatives: [] });
    const now = Date.now();
    const calls = stubFetch((path) => {
        if (path === 'on_now') {
            return { 1: { title: 'The News', program_id: 51, epg_program_id: 'E51', start: now - 60000, end: now + 60000 } };
        }
        if (path === 'record_program') {
            return { ok: false, status: 409, json: { error: 'No tuner is free' } };
        }
        return path === 'channels' ? { source: 'listing', ids: 2, regions: [], not_working: [],
            channels: [channel(1), channel(2)] } : [];
    });
    state.ownPlayer = false;
    const view = mount(channelsElement);
    await new Promise((resolve) => setTimeout(resolve, 10));
    const buttons = view.root.querySelectorAll('.watch-channel');
    assert.equal(buttons.length, 1, 'only where there is something to record');
    assert.match(buttons[0].getAttribute('title'), /^Record what is on/);
    buttons[0].click();
    await new Promise((resolve) => setTimeout(resolve, 10));
    assert.equal(state.player.title, 'The News');
    const booked = calls.find((c) => c.path === 'record_program').params;
    assert.deepEqual([booked.epg_program_id, String(booked.program_id), booked.epg_channel_id], ['E51', '51', '1']);
    watch.closePlayer();
    state.bestChannels = null;
    view.unmount();
});

test('a box in standby shows no programme, though it still reports the last one', async () => {
    const { boxElement } = (await import('../www/js/components/box-card.js')).default();
    const box = addBox();
    state.boxes[box.terminal_id].is_in_standby = true;
    state.boxes[box.terminal_id].current_program = { title: 'Example Quiz', synopsis: 'Words.', start: 0, end: 1 };
    stubFetch(() => ({}));
    const view = mount(boxElement, { box: state.boxes[box.terminal_id] });
    await tick();
    const card = view.root.querySelector('.now-playing');
    assert.match(card.textContent, /in standby, so nothing is showing/);
    assert.doesNotMatch(card.textContent, /Example Quiz|Words\./);
    assert.equal(card.querySelector('img, [aria-label="watch live"]'), null);
    view.unmount();
});

test('lists what is part way through, leaving out a show that has finished', async () => {
    const recordingsElement = (await import('../www/js/components/recordings-card.js')).default().recordingsElement;
    const stored = (id, name) => ({id, terminal_id: 't', name, size: 1, program_start: 0, record_start: 0, record_end: 1000000,  // ms
        season: '', episode: '', episode_title: '', description: ''});
    state.recordings = [stored(1, 'Alpha'), stored(2, 'Bravo'), {...stored(3, 'Charlie'), program_end: 600000}];
    state.recordingsLoaded = true;
    globalThis.localStorage?.clear();  // a filter left from another test would hide the list
    const calls = stubFetch((path) => (path === 'positions' ? {played: [{terminal_id: 't', recording_id: '2', position: 250, duration: 1000},
        {terminal_id: 't', recording_id: 'gone', position: 100, duration: 1000},
        {terminal_id: 't', recording_id: '1', position: 500},
        // its show ended at 600 s, though the recording runs on
        {terminal_id: 't', recording_id: '3', position: 550, duration: 1000}]} : {}));
    const page = mount(recordingsElement);
    await new Promise((resolve) => setTimeout(resolve, 20));
    const rows = [...page.root.querySelectorAll('#lastPlayed .last-card')];
    assert.deepEqual(rows.map((row) => row.querySelector('.last-play').textContent), ['Bravo', 'Alpha']);
    assert.deepEqual(rows.map((row) => row.querySelector('[role=progressbar]').getAttribute('aria-valuenow')), ['25', '50']);
    rows[0].querySelector('.last-remove').click();
    await new Promise((resolve) => setTimeout(resolve, 20));
    assert.deepEqual([...page.root.querySelectorAll('.last-play')].map((b) => b.textContent), ['Alpha']);
    assert.ok(calls.some((call) => call.path === 'unlist_played' && call.params.recording_id === '2'));
    page.unmount();
    state.played = [];
    state.recordings = [];
});

test('the guide says which number a channel is, as several share a name', async () => {
    const grid = (await import('../www/js/components/tvguide-grid.js')).default();
    const element = Object.values(grid)[0];
    const title = element.methods.channelTitle;
    assert.equal(title.call({boxNumbers: {5: 70}}, {id: 5, name: 'Seven'}), '70 · Seven');
    assert.equal(title.call({boxNumbers: {}}, {id: 5, name: 'Seven', description: 'Seven HD'}), 'Seven HD');
});
