import { test, beforeEach, afterEach } from 'node:test';
import assert from 'node:assert/strict';
import { setupBrowser, stubFetch, mount, tick, tabs, modal } from './helpers.js';

setupBrowser();
document.body.insertAdjacentHTML('beforeend', '<div id="promptModal"></div><button id="scheduled-tab"></button>');
const store = (await import('../www/js/store.js')).default();
const state = store.state;
const prompt = (await import('../www/js/components/modal-prompt.js')).default();
const actions = (await import('../www/js/actions.js')).default();
const booking = (await import('../www/js/booking.js')).default();
const utils = (await import('../www/js/utils.js')).default();
const recordingsModule = (await import('../www/js/components/recordings-card.js')).default();
const recordingsElement = recordingsModule.recordingsElement;
const searchModule = (await import('../www/js/components/search-guide-card.js')).default();
const programElement = (await import('../www/js/components/program-card.js')).default().programElement;
const activeElement = (await import('../www/js/components/active-recordings-card.js')).default().recordingsElement;
const guideModule = (await import('../www/js/components/tvguide-grid.js')).default();
const toastElement = (await import('../www/js/components/toast-host.js')).default().toastElement;
const channelsModule = (await import('../www/js/components/channels-card.js')).default();

const TID = '100|AA:BB';
const HOUR = 60 * 60 * 1000;
const toasts = () => actions.ui.toasts.map((t) => t.kind + ': ' + t.message);
const wait = (msec = 20) => new Promise((resolve) => setTimeout(resolve, msec));
const text = (root) => root.textContent.replace(/\s+/g, ' ');

let view;
beforeEach(() => {
    actions.reset();
    state.boxes = {};
    state.epg = null;
    state.recordings = [];
    state.recordingsLoaded = true;
    state.activeRecordings = [];
    state.seriesRecordings = [];
    state.bestChannels = null;
    state.showAllChannels = false;
    localStorage.clear();
});
afterEach(() => { view?.unmount(); view = null; });

// ---- actions ----

test('an action is busy while it runs, ignores a second press and says how it went', async () => {
    let reply;
    const calls = stubFetch(() => new Promise((resolve) => { reply = resolve; }));
    const first = actions.act('k', 'do_it', { a: 1 }, { success: 'Done', failure: 'Failed' });
    assert.equal(actions.isBusy('k'), true);
    assert.equal(await actions.act('k', 'do_it', { a: 1 }), false, 'a second press while busy does nothing');
    await tick();
    assert.equal(calls.length, 1);
    reply({ result: 'ok' });
    assert.equal(await first, true);
    assert.equal(actions.isBusy('k'), false);
    assert.deepEqual(toasts(), ['success: Done']);
});

test('a failed action gives the server\'s reason, or says the server could not be reached', async () => {
    stubFetch(() => ({ ok: false, status: 422, json: { error: 'No Box is available' } }));
    assert.equal(await actions.act('k', 'x', {}, { failure: 'Could not book News' }), false);
    stubFetch(() => ({ ok: false, status: 500, json: undefined }));
    await actions.act('k', 'x', {}, { failure: 'Nope' });
    const log = console.log;
    console.log = () => {};
    try {
        stubFetch(() => { throw new TypeError('Failed to fetch'); });
        await actions.act('k', 'x', {}, { failure: 'Offline' });
    } finally {
        console.log = log;
    }
    assert.deepEqual(toasts(), ['danger: Could not book News: No Box is available', 'danger: Nope',
        'danger: Offline: the server could not be reached']);
});

test('waiting for the box ends when the change arrives, or says it has not come', async () => {
    const data = Vue.reactive({ done: false });
    const confirmed = actions.waitFor('w', 'Waiting…', () => data.done);
    assert.equal(actions.isPending('w'), 'Waiting…');
    data.done = true;
    assert.equal(await confirmed, true);
    assert.equal(actions.isPending('w'), '');

    assert.equal(await actions.waitFor('x', 'Already', () => true), true, 'already done');
    assert.equal(await actions.waitFor('y', 'Never', () => false, { msec: 5, late: 'Not yet' }), false);
    assert.deepEqual(toasts(), ['warning: Not yet']);
});

test('toasts go away by themselves, or when dismissed', async () => {
    view = mount(toastElement);
    actions.toast('Gone soon', 'success', 5);
    actions.toast('Stays', 'danger', 0);
    await tick();
    assert.equal(view.root.querySelectorAll('.toast').length, 2);
    assert.equal(view.root.querySelector('.text-bg-danger').getAttribute('role'), 'alert');
    await wait();
    assert.equal(view.root.querySelectorAll('.toast').length, 1);
    view.root.querySelector('button[aria-label="Dismiss"]').click();
    await tick();
    assert.equal(view.root.querySelectorAll('.toast').length, 0);
});

test('a confirmation names its choices, and closing it is a no', async () => {
    const element = document.getElementById('promptModal');
    let answer = prompt.confirmAction({ title: 'Delete?', text: 't', confirm: 'Delete recording' });
    assert.deepEqual(state.prompt.buttons.map((b) => [b.label, !!b.danger]), [['Delete recording', true], ['Keep it', false]]);
    state.prompt.action('Delete recording');
    assert.equal(await answer, true);
    answer = prompt.confirmAction({ title: 'Delete?', text: 't', confirm: 'Delete recording' });
    element.dispatchEvent(new window.Event('hidden.bs.modal'));
    assert.equal(await answer, false);
});

// ---- booking ----

const addBox = (channels = { 1: { id: 1, epg_id: 42, name: 'ABC', image_url: 'abc.png' } }) => {
    store.setBox(TID, { terminal_id: TID });
    state.boxes[TID].channels = channels;
};

test('a programme is booked by its series, or by any of its showings', () => {
    state.seriesRecordings = [{ id: 'SL1', terminal_id: TID }];
    state.activeRecordings = [{ program_id: 7002, terminal_id: TID }];
    assert.deepEqual(booking.status({ series_link: 'SL1', program_id: 1 }), { kind: 'S', terminalId: TID });
    assert.deepEqual(booking.status({ series_link: 'X', program_id: 7001 }, [7001, 7002]),
        { kind: 'P', terminalId: TID, programId: 7002 });
    assert.equal(booking.status({ series_link: '', program_id: 1 }).kind, '');
});

test('only the channels the box has are offered, once it is known which those are', () => {
    assert.deepEqual(booking.channelsOnBox([1, 2], ['42', '43']).map((c) => c.epgChannelId), ['42', '43'],
        'the box\'s channels are not known yet: all are offered');
    addBox();
    const options = booking.channelsOnBox([1, 2], ['42', '43']);
    assert.deepEqual(options.map((c) => [c.epgChannelId, c.programId, c.channel.name]), [['42', 1, 'ABC']]);
});

test('booking waits for the box and then says it is booked', async () => {
    const calls = stubFetch(() => ({ result: 'program recording' }));
    const done = booking.recordProgram({ title: 'News', epg_program_id: 'E1' }, { epgChannelId: '42', programId: 7001 });
    await wait();
    assert.deepEqual(calls[0], { path: 'record_program', params: { epg_program_id: 'E1', program_id: '7001', epg_channel_id: '42' } });
    assert.equal(actions.isPending(booking.programKey(7001)), 'Waiting for the box…');
    state.activeRecordings = [{ program_id: 7001, terminal_id: TID }];
    await done;
    assert.deepEqual(toasts(), ['success: Recording booked: News']);
});

test('cancelling a series sends its link and waits for it to go', async () => {
    state.seriesRecordings = [{ id: 'SL1', terminal_id: TID }];
    const calls = stubFetch(() => ({ result: 'series cancelled' }));
    const done = booking.cancelSeries('News', { terminalId: TID, seriesLink: 'SL1' });
    await wait();
    assert.deepEqual(calls[0].params, { terminal_id: TID, series_link: 'SL1', program_id: '' });
    state.seriesRecordings = [];
    await done;
    assert.deepEqual(toasts(), ['success: Series recording cancelled: News']);
});

// ---- browsing recordings ----

let nextId = 1;
const rec = (name, over = {}) => ({ id: nextId++, terminal_id: TID, name, season: '', episode: '', episode_title: '',
    program_start: 1_700_000_000_000, record_start: 1_700_000_000_000, record_end: 1_700_003_600_000, size: 1024,
    description: '', dlna_url: 'u', ...over });

const library = () => [
    rec('Bluey', { season: '1', episode: '1', episode_title: 'Magic', program_start: 3, size: 100 }),
    rec('Bluey', { season: '1', episode: '2', episode_title: 'Hospital', program_start: 5, size: 100 }),
    rec('Bluey', { season: '1', episode: '2', episode_title: 'Hospital', program_start: 6, size: 100 }),
    rec('Casablanca', { program_start: 1, size: 5000, description: 'Of all the gin joints' }),
    rec('Carols', { season: '2024', program_start: 4, size: 300 }),
    rec('Gone', { program_start: 9, pending_delete: true }),
];

test('recordings are sorted into series, movies, specials and duplicates', () => {
    const { classify, findDuplicates } = recordingsModule;
    const all = library();
    assert.deepEqual(all.map(classify), ['series', 'series', 'series', 'movies', 'specials', 'movies']);
    assert.deepEqual(findDuplicates(all).map((r) => r.episode_title), ['Hospital', 'Hospital']);
});

test('the recordings list counts each kind, and hides those being deleted', async () => {
    state.recordings = library();
    view = mount(recordingsElement);
    const pills = [...view.root.querySelectorAll('[role=group] button')].map((b) => text(b).trim());
    assert.deepEqual(pills, ['All 5', 'Series 3', 'Movies 1', 'Specials 1', 'Duplicates 2']);
    assert.match(text(view.root), /5 recordings · .* · 3 shows/);
});

test('the recordings list shows the space used and free on each box that says', () => {
    const box = (label, total, free) => ({ terminal_id: label, label, storage: { recordings_space: total, free_space: free } });
    const shown = () => [...view.root.querySelectorAll('.box-space')].map((e) => text(e).trim());
    state.boxes = { a: box('Lounge', 400, 100), b: box('Silent', 0, 0) };
    view = mount(recordingsElement);
    assert.deepEqual(shown(), ['300 GB used (75%)100 GB free of 400 GB']);
    assert.match(view.root.querySelector('.progress-bar').className, /bg-warning/);
    view.unmount();
    state.boxes = { a: box('Lounge', 400, 20), b: box('Bedroom', 400, 300) };
    view = mount(recordingsElement);
    assert.deepEqual(shown(), ['Lounge: 380 GB used (95%)20 GB free of 400 GB', 'Bedroom: 100 GB used (25%)300 GB free of 400 GB']);
    assert.match(view.root.querySelector('.progress-bar').className, /bg-danger/);
});

test('recordings are grouped by show, newest show first, and open when clicked', async () => {
    state.recordings = library();
    view = mount(recordingsElement);
    const shows = [...view.root.querySelectorAll('.show-header .fw-semibold')].map((e) => e.textContent);
    assert.deepEqual(shows, ['Bluey'], 'a one-off has nothing to open');
    const names = [...view.root.querySelectorAll('.list-group > * .fw-semibold.text-truncate')].map((e) => e.textContent);
    assert.deepEqual(names, ['Bluey', 'Carols', 'Casablanca']);
    assert.equal(view.root.querySelectorAll('.episodes .list-group-item').length, 0, 'shows start closed');
    view.root.querySelector('.show-header').click();
    await tick();
    assert.equal(view.root.querySelector('.show-header').getAttribute('aria-expanded'), 'true');
    assert.deepEqual([...view.root.querySelectorAll('.episodes .fw-semibold')].map((e) => e.textContent),
        ['S1 E2 · Hospital', 'S1 E2 · Hospital', 'S1 E1 · Magic']);
});

test('a whole show can be deleted: the episodes listed, after asking, and it waits for the box', async () => {
    state.recordings = library();
    const calls = stubFetch(() => ({ result: 'recordings deleted' }));
    view = mount(recordingsElement);
    await wait();
    calls.length = 0;  // the list asks what was last played as it opens
    await tick();
    const deleteAll = () => view.root.querySelector('.show-row .show-delete');
    assert.equal(deleteAll().title, 'Delete all 3 recordings');
    assert.equal(deleteAll().getAttribute('aria-label'), 'delete all 3 recordings of Bluey');
    assert.equal(view.root.querySelector('.show-header').getAttribute('aria-expanded'), 'false', 'without opening the show');
    deleteAll().click();
    await tick();
    assert.equal(state.prompt.title, 'Delete all 3 recordings?');
    assert.match(state.prompt.text, /<b>Bluey<\/b>/);
    assert.match(state.prompt.text, /S1 E2 · Hospital.*S1 E1 · Magic/);
    state.prompt.action('Keep it');
    await wait();
    assert.equal(calls.length, 0, 'keeping them sends nothing');

    deleteAll().click();
    await tick();
    state.prompt.action('Delete 3 recordings');
    await wait();
    const bluey = state.recordings.filter((r) => r.name === 'Bluey').map((r) => r.id).reverse().join(',');
    assert.deepEqual(calls, [{ path: 'delete_recordings', params: { terminal_id: TID, recording_ids: bluey } }]);
    assert.match(text(view.root), /Deleting 3 recordings…/);
    assert.equal(deleteAll().disabled, true);
    state.recordings.filter((r) => r.name === 'Bluey').forEach((r) => { r.pending_delete = true; });
    await wait();
    assert.ok(toasts().includes('success: Deleted 3 recordings of Bluey'));
});

test('deleting a show while filtering deletes only the episodes shown, and a show of one recording has a Delete button', async () => {
    state.recordings = library();
    const calls = stubFetch(() => ({ result: 'recordings deleted' }));
    view = mount(recordingsElement);
    await wait();
    calls.length = 0;  // the list asks what was last played as it opens
    view.vm.filter = 'duplicates';
    await tick();
    view.root.querySelector('.show-row .show-delete').click();
    await tick();
    assert.equal(state.prompt.title, 'Delete all 2 recordings?');
    assert.match(state.prompt.text, /Only those your filter or search shows/);
    state.prompt.action('Delete 2 recordings');
    await wait();
    assert.deepEqual(calls.map((c) => c.params.recording_ids), [state.recordings[2].id + ',' + state.recordings[1].id]);

    view.vm.filter = 'movies';
    await tick();
    const one = view.root.querySelector('.show-stats [aria-label=delete]');
    assert.equal(one.title, 'Delete this recording');
    one.click();
    await tick();
    assert.equal(state.prompt.title, 'Delete this recording?');
});

test('a movie recorded once is a row of its own, ready to play; recorded twice, or an episode, it opens', async () => {
    state.boxes = { [TID]: { terminal_id: TID, channels: { 7: { name: 'Example Movies', image_url: 'x' } } } };
    state.recordings = [rec('Casablanca', { size: 5 * 1024, channel_id: '7', description: 'Of all the gin joints' })];
    view = mount(recordingsElement);
    const row = view.root.querySelector('.list-group-item');
    assert.equal(view.root.querySelector('.show-row'), null);
    assert.ok(row.querySelector('[aria-label=watch]'));
    assert.match(text(row), /Casablanca.* · 1 h · Example Movies.*Of all the gin joints.*1 recording\s*5 MB/);
    assert.equal(row.querySelector('.show-stats img.channel-logo').title, 'Example Movies', 'out of the way of the title');
    assert.equal(row.querySelectorAll('img.channel-logo').length, 1);
    state.recordings = [rec('Casablanca'), rec('Casablanca'), rec('Bluey', { season: '1', episode: '1' })];
    await tick();
    assert.equal(view.root.querySelectorAll('.show-row').length, 2);
    assert.equal(view.root.querySelector('[aria-label=watch]'), null);
});

test('sorting, filtering and grouping are remembered', async () => {
    state.recordings = library();
    view = mount(recordingsElement);
    view.vm.sort = 'size';
    view.vm.filter = 'movies';
    view.vm.groupByShow = false;
    await tick();
    assert.deepEqual(JSON.parse(localStorage.getItem('fetchtvweb.recordings')), { filter: 'movies', sort: 'size', groupByShow: false });
    view.unmount();
    view = mount(recordingsElement);
    assert.deepEqual([view.vm.filter, view.vm.sort, view.vm.groupByShow], ['movies', 'size', false]);
    assert.deepEqual(view.vm.filteredRecordings.map((r) => r.name), ['Casablanca']);
});

test('searching recordings looks in names, episode titles and descriptions, and opens the few shows left', async () => {
    state.recordings = library();
    view = mount(recordingsElement);
    view.vm.searchQuery = 'gin joints';
    await tick();
    assert.deepEqual(view.vm.filteredRecordings.map((r) => r.name), ['Casablanca']);
    view.vm.searchQuery = 'hospital';
    await tick();
    assert.equal(view.vm.filteredRecordings.length, 2);
    assert.equal(view.root.querySelectorAll('.episodes .list-group-item').length, 2, 'one show left: it is open');
    view.vm.searchQuery = 'nothing like it';
    await tick();
    assert.match(text(view.root), /No recordings match/);
});

test('sorting by name puts episodes in order', () => {
    state.recordings = library();
    view = mount(recordingsElement);
    view.vm.sort = 'name';
    view.vm.filter = 'series';
    assert.deepEqual(view.vm.filteredRecordings.map((r) => r.episode), ['1', '2', '2']);
    view.vm.sort = 'oldest';
    view.vm.filter = 'all';
    assert.deepEqual(view.vm.filteredRecordings.map((r) => r.name), ['Casablanca', 'Bluey', 'Carols', 'Bluey', 'Bluey']);
});

test('the recordings list says when it is loading or empty', async () => {
    state.recordingsLoaded = false;
    view = mount(recordingsElement);
    assert.match(text(view.root), /Loading recordings/);
    state.recordingsLoaded = true;
    await tick();
    assert.match(text(view.root), /There are no recordings on the box/);
});

// ---- searching the guide ----

const match = (id, start, over = {}) => ({ match: 1, program_ids: [id], epg_channels: ['42'],
    program: { program_id: id, epg_program_id: 'E' + id, title: 'News', start, end: start + HOUR, series_no: '',
        episode_no: '', episode_title: '', synopsis: '', series_link: 'SL', ...over } });

test('the guide is searched once typing stops, and only with enough letters', async (t) => {
    t.mock.timers.enable({ apis: ['setTimeout'] });
    const calls = stubFetch(() => []);
    view = mount(searchModule.searchGuideElement);
    view.vm.searchQuery = 'ne';
    await tick();
    t.mock.timers.tick(searchModule.SEARCH_DELAY_MSEC);
    assert.equal(calls.length, 0, 'too short');
    view.vm.searchQuery = 'new';
    await tick();
    view.vm.searchQuery = 'news';
    await tick();
    t.mock.timers.tick(searchModule.SEARCH_DELAY_MSEC - 1);
    assert.equal(calls.length, 0, 'still typing');
    t.mock.timers.tick(1);
    assert.deepEqual(calls.map((c) => c.params.name), ['news']);
});

test('search results are grouped by day, and an old answer does not replace a newer one', async () => {
    const soon = Date.now() + 60000;
    const replies = [];
    stubFetch((path, params) => new Promise((resolve) => replies.push({ params, resolve })));
    view = mount(searchModule.searchGuideElement);
    view.vm.searchQuery = 'old';
    view.vm.findPrograms();
    view.vm.searchQuery = 'news';
    view.vm.findPrograms();
    replies[1].resolve([match(2, soon + 24 * HOUR), match(1, soon)]);
    replies[0].resolve([match(9, soon)]);
    await wait();
    assert.deepEqual(view.vm.foundPrograms.map((m) => m.program.program_id), [2, 1]);
    assert.deepEqual([...view.root.querySelectorAll('h2')].map((h) => h.textContent),
        [utils.dayLabel(soon), utils.dayLabel(soon + 24 * HOUR)]);
    assert.match(text(view.root), /2 programmes match “news”/);
});

test('programmes that have finished are left out unless asked for', async () => {
    stubFetch(() => [match(1, Date.now() - 3 * HOUR), match(2, Date.now() + HOUR)]);
    view = mount(searchModule.searchGuideElement);
    view.vm.searchQuery = 'news';
    view.vm.findPrograms();
    await wait();
    assert.equal(view.root.querySelectorAll('.list-group-item').length, 1);
    assert.match(text(view.root), /1 programme match “news”/);
    const show = view.root.querySelector('#showFinished');
    assert.match(text(show.parentElement), /Show 1 already finished/);
    show.click();
    await tick();
    assert.equal(view.root.querySelectorAll('.list-group-item').length, 2);
});

test('nothing found is said plainly', async () => {
    stubFetch(() => []);
    view = mount(searchModule.searchGuideElement);
    assert.match(text(view.root), /Type at least 3 letters/);
    view.vm.searchQuery = 'zzz';
    view.vm.findPrograms();
    await wait();
    assert.match(text(view.root), /Nothing in the guide matches “zzz”/);
});

test('a search result can be booked with one press, and shows when it is booked', async () => {
    addBox();
    const calls = stubFetch(() => ({ result: 'program recording' }));
    view = mount(programElement, { match: match(7001, Date.now() + HOUR) });
    const record = () => view.root.querySelector('button[aria-label="record"]');
    record().click();
    await tick();
    assert.ok(record().querySelector('.spinner-border'));
    await wait();
    assert.deepEqual(calls[0].params, { epg_program_id: 'E7001', program_id: '7001', epg_channel_id: '42' });
    assert.match(text(view.root), /Waiting for the box/);
    state.activeRecordings = [{ program_id: 7001, terminal_id: TID }];
    await wait();
    assert.equal(record(), null);
    assert.match(text(view.root), /Booked/);
    assert.deepEqual(toasts(), ['success: Recording booked: News']);
});

test('a search result\'s series can be recorded with one press, and the button goes once it is', async () => {
    addBox();
    const calls = stubFetch(() => ({ result: 'series recording' }));
    view = mount(programElement, { match: match(7001, Date.now() + HOUR) });
    const series = () => view.root.querySelector('button[aria-label="record series"]');
    series().click();
    await tick();
    assert.ok(series().querySelector('.spinner-border'));
    assert.equal(view.root.querySelector('button[aria-label="record"]').disabled, true, 'one booking at a time');
    await wait();
    assert.equal(calls[0].path, 'record_series');
    assert.deepEqual(calls[0].params, { series_link: 'SL', program_id: '7001', epg_program_id: 'E7001', epg_channel_id: '42' });
    state.seriesRecordings = [{ id: 'SL', terminal_id: TID }];
    await wait();
    assert.equal(series(), null);
    assert.match(text(view.root), /Series/);
    assert.deepEqual(toasts(), ['success: Series recording set up: News']);
});

test('a search result has no series button without a series, or once it has finished', () => {
    addBox();
    view = mount(programElement, { match: match(7001, Date.now() + HOUR, { series_link: '' }) });
    assert.equal(view.root.querySelector('button[aria-label="record series"]'), null);
    assert.ok(view.root.querySelector('button[aria-label="record"]'));
    view.unmount();
    view = mount(programElement, { match: match(7002, Date.now() - 3 * HOUR) });
    assert.equal(view.root.querySelector('button[aria-label="record series"]'), null);
    assert.equal(view.root.querySelector('button[aria-label="details"]'), null, 'the row itself opens the details');
});

test('a search result offers the box\'s channels, best picture first, and the guide\'s logos when the box has none', async () => {
    addBox({ 1: { id: 1, epg_id: 42, name: 'ABC', image_url: 'box-abc.png' },
        2: { id: 2, epg_id: 43, name: 'ABC HD', image_url: 'box-abchd.png', high_definition: true } });
    state.epg = [{ channel: { id: 42, image_url: 'guide-abc.png', description: 'ABC', type: 'tv' }, regionIds: [], regions: [], programs: [] },
        { channel: { id: 44, image_url: 'guide-sbs.png', description: 'SBS', type: 'tv' }, regionIds: [], regions: [], programs: [] }];
    view = mount(programElement, { match: { ...match(7001, Date.now() + HOUR), program_ids: [7001, 7002, 7003], epg_channels: ['42', '43', '44'] } });
    await tick();
    const options = [...view.root.querySelectorAll('[role=radiogroup] button')];
    assert.deepEqual(options.map((b) => b.querySelector('img').getAttribute('src')), ['box-abchd.png', 'box-abc.png'],
        'the HD one first; SBS is not on the box');
    assert.deepEqual(options.map((b) => b.getAttribute('aria-checked')), ['true', 'false']);
    assert.deepEqual(options.map((b) => b.querySelector('.channel-quality')?.textContent ?? ''), ['HD', '']);
    view.unmount();
    view = mount(programElement, { match: { ...match(7004, Date.now() + HOUR), program_ids: [7004], epg_channels: ['44'] } });
    await tick();
    assert.equal(view.root.querySelector('[role=radiogroup]'), null);
    const logo = view.root.querySelector('img.channel-logo');
    assert.equal(logo.getAttribute('src'), 'guide-sbs.png');
    assert.ok(logo.classList.contains('channel-logo-plain'));
    assert.equal(view.root.querySelector('button[aria-label="record"]').disabled, true);
});

test('a search result records on the scan\'s best picture unless another channel is picked', async () => {
    addBox({ 1: { id: 1, epg_id: 42, name: 'Ten', image_url: 'ten.png' }, 2: { id: 2, epg_id: 43, name: 'Ten HD', image_url: 'tenhd.png' } });
    state.bestChannels = { channels: [
        { channel_id: '1', height: 576, interlaced: true, alternatives: [] },
        { channel_id: '2', height: 1080, width: 1920, interlaced: true, alternatives: [] }] };
    const calls = stubFetch(() => ({ result: 'program recording' }));
    view = mount(programElement, { match: { ...match(7001, Date.now() + HOUR), program_ids: [7001, 7002], epg_channels: ['42', '43'] } });
    await tick();
    const options = () => [...view.root.querySelectorAll('[role=radiogroup] button')];
    assert.deepEqual(options().map((b) => b.querySelector('.channel-quality').textContent), ['1080i', '576i']);
    assert.equal(options()[0].querySelector('.channel-quality').getAttribute('title'),
        'Picture measured in the channel scan: 1920 × 1080, interlaced');
    options()[1].click();
    await tick();
    assert.deepEqual(options().map((b) => b.getAttribute('aria-checked')), ['false', 'true']);
    view.root.querySelector('button[aria-label="record"]').click();
    await wait();
    assert.deepEqual(calls[0].params, { epg_program_id: 'E7001', program_id: '7001', epg_channel_id: '42' });
});

test('a booked search result shows its channel, and can be cancelled after asking', async () => {
    addBox({ 1: { id: 1, epg_id: 42, name: 'Ten', image_url: 'ten.png' }, 2: { id: 2, epg_id: 43, name: 'Ten HD', image_url: 'tenhd.png', high_definition: true } });
    state.activeRecordings = [{ program_id: 7001, terminal_id: TID }];
    const calls = stubFetch(() => ({ result: 'cancelled' }));
    view = mount(programElement, { match: { ...match(7001, Date.now() + HOUR), program_ids: [7001, 7002], epg_channels: ['42', '43'] } });
    await tick();
    const options = [...view.root.querySelectorAll('[role=radiogroup] button')];
    assert.deepEqual(options.map((b) => [b.querySelector('img').getAttribute('src'), b.getAttribute('aria-checked'), b.disabled]),
        [['tenhd.png', 'false', true], ['ten.png', 'true', false]], 'booked on the SD one, and it cannot change now');
    assert.equal(view.root.querySelector('button[aria-label="record"]'), null);
    view.root.querySelector('button[aria-label="cancel recording"]').click();
    await tick();
    assert.equal(state.prompt.title, 'Cancel this recording?');
    state.prompt.action('Cancel recording');
    await wait();
    assert.equal(calls[0].path, 'cancel_recording');
    assert.deepEqual(calls[0].params, { terminal_id: TID, program_id: '7001' });
});

test('a search result whose series is booked can stop it after asking', async () => {
    addBox();
    state.seriesRecordings = [{ id: 'SL', terminal_id: TID }];
    const calls = stubFetch(() => ({ result: 'cancelled' }));
    view = mount(programElement, { match: match(7001, Date.now() + HOUR) });
    assert.equal(view.root.querySelector('button[aria-label="record series"]'), null);
    view.root.querySelector('button[aria-label="cancel series"]').click();
    await tick();
    assert.equal(state.prompt.title, 'Stop recording this series?');
    state.prompt.action('Cancel series');
    await wait();
    assert.equal(calls[0].path, 'cancel_series');
});

test('a search result on now can be watched live; one that has finished has no buttons', async () => {
    addBox();
    view = mount(programElement, { match: match(7001, Date.now() - HOUR / 2) });
    assert.ok(view.root.querySelector('button[aria-label="watch live"]'));
    view.unmount();
    view = mount(programElement, { match: match(7002, Date.now() + HOUR) });
    assert.equal(view.root.querySelector('button[aria-label="watch live"]'), null, 'not on yet');
    view.unmount();
    view = mount(programElement, { match: match(7003, Date.now() - 3 * HOUR) });
    assert.equal(view.root.querySelector('.program-actions'), null);
});

test('a search result shows what TMDB says about it, with its buttons below, and opens no dialog', async () => {
    addBox();
    state.artworkEnabled = true;
    try {
        const calls = stubFetch(() => ({ tmdb: 'tv/1', link: 'l', media: 'tv', overview: 'About the show.', genres: ['Drama'] }));
        view = mount(programElement, { match: match(7001, Date.now() + HOUR, { title: 'Vera', genre: 'Drama' }) });
        const shown = modal.shown;
        view.root.querySelector('.list-group-item').click();
        await wait();
        assert.equal(modal.shown, shown, 'clicking the row opens no dialog');
        assert.deepEqual(calls.filter((c) => c.path === 'artwork_details').map((c) => c.params), [{ title: 'Vera' }]);
        const score = view.root.querySelector('.program-art .program-score');
        assert.match(text(score), /Drama.*TMDB/, 'under the picture, without opening anything');
        assert.doesNotMatch(text(view.root), /About the show\./);
        view.root.querySelector('.about-more').click();
        await wait();
        assert.match(text(view.root), /About the show\./);
        assert.equal(modal.shown, shown);
        const actions = view.root.querySelector('.program-actions');
        assert.ok(actions.compareDocumentPosition(view.root.querySelector('.programme-about')) & 4, 'details after the buttons');
        assert.equal(actions.parentElement, view.root.querySelector('.programme-about').parentElement, 'in the same column');
        view.unmount();
        calls.length = 0;
        view = mount(programElement, { match: match(7002, Date.now() + HOUR, { genre: 'News' }) });
        await wait();
        assert.equal(calls.filter((c) => c.path === 'artwork_details').length, 0, 'news has no details');
    } finally {
        state.artworkEnabled = false;
    }
});

test('a result on no channel the box has, or already over, cannot be booked', async () => {
    addBox({ 1: { id: 1, epg_id: 99, name: 'Other' } });
    view = mount(programElement, { match: match(7001, Date.now() + HOUR) });
    assert.equal(view.root.querySelector('button[aria-label="record"]').disabled, true);
    view.unmount();
    view = mount(programElement, { match: match(7002, Date.now() - 3 * HOUR) });
    assert.equal(view.root.querySelector('button[aria-label="record"]'), null);
});

// ---- scheduled ----

test('scheduled recordings are listed by day, and the home page shows the next few', async () => {
    const now = Date.now();
    const booked = (id, start) => ({ id, program_id: id, terminal_id: TID, name: 'Show ' + id, record_start: start,
        record_end: start + HOUR, program_start: start, program_end: start + HOUR });
    const recordings = [booked(3, now + 30 * HOUR), booked(1, now + HOUR), booked(2, now + 2 * HOUR)];
    view = mount(activeElement, { recordings, title: 'Coming up', limit: 2, linkToScheduled: true });
    assert.deepEqual([...view.root.querySelectorAll('.fw-semibold')].map((e) => e.textContent), ['Show 1', 'Show 2']);
    assert.match(text(view.root), /1 more scheduled/);
    view.root.querySelector('.card-footer button').click();
    assert.deepEqual(tabs.shown, ['scheduled-tab']);
    view.unmount();
    view = mount(activeElement, { recordings: [] });
    assert.match(text(view.root), /Nothing is booked to record/);
});

// ---- the guide ----

test('the guide starts an hour before now today, and at midnight on other days', () => {
    const now = new Date(2026, 11, 18, 21, 40).getTime();
    assert.equal(guideModule.windowStart(0, now), new Date(2026, 11, 18, 20, 30).getTime());
    assert.equal(guideModule.windowStart(2, now), new Date(2026, 11, 20).getTime());
});

test('the guide places programmes by time, marks what is booked and opens a programme', async () => {
    const now = Date.now();
    const start = guideModule.windowStart(0, now);
    state.epg = [{ channel: { id: 42, image_url: 'abc.png', description: 'ABC', type: 'tv' }, regionIds: [1], regions: [],
        programs: [
            { program_id: 1, title: 'Early', start: start - 10 * HOUR, end: start - 9 * HOUR, epg_channel_id: '42' },
            { program_id: 2, title: 'Later', start: start + 2 * HOUR, end: start + 3 * HOUR, epg_channel_id: '42' },
            { program_id: 3, title: 'Now', start: start, end: start + 2 * HOUR, epg_channel_id: '42' },
        ] }];
    state.activeRecordings = [{ program_id: 2, terminal_id: TID }];
    view = mount(guideModule.guideElement, { channels: {} });
    await tick();
    const programs = [...view.root.querySelectorAll('.guide-program')];
    assert.deepEqual(programs.map((p) => p.querySelector('.title').textContent), ['Now', 'Later'], 'in time order, in the window');
    assert.match(programs[0].getAttribute('style'), /left: calc\(var\(--slot\) \* 0\.0000\)/);
    assert.match(programs[1].getAttribute('style'), /left: calc\(var\(--slot\) \* 4\.0000\)/);
    assert.ok(programs[0].classList.contains('on-now'));
    assert.ok(programs[1].classList.contains('recording'));
    assert.ok(view.root.querySelector('.guide-now'), 'a line marks now');
    assert.equal(view.root.querySelectorAll('.guide-times .slot').length, 48);
    programs[1].click();
    assert.deepEqual(state.selectedProgram, { program: state.epg[0].programs.find((p) => p.program_id === 2),
        program_ids: [2], epg_channels: ['42'] });
});

test('the guide shows the box\'s logo on a dark tile, as the Channels page does, and the guide\'s own for the rest', async () => {
    addBox({ 1: { id: 1, epg_id: 42, name: 'ABC', image_url: 'box-abc.png' } });
    state.epg = [{ channel: { id: 42, image_url: 'guide-abc.png', description: 'ABC', type: 'tv' }, regionIds: [1], regions: [], programs: [] },
        { channel: { id: 43, image_url: 'guide-sbs.png', description: 'SBS', type: 'tv' }, regionIds: [1], regions: [], programs: [] }];
    view = mount(guideModule.guideElement, { channels: {} });
    await tick();
    const logos = [...view.root.querySelectorAll('img.channel-logo')];
    assert.deepEqual(logos.map((i) => i.getAttribute('src')), ['box-abc.png', 'guide-sbs.png']);
    assert.equal(logos[0].classList.contains('channel-logo-plain'), false, 'a dark tile');
    assert.equal(logos[1].classList.contains('channel-logo-plain'), true, 'the guide logo keeps its own background');
});

test('finding a programme in the guide highlights it, hides channels without it, and steps through matches', async (t) => {
    t.mock.timers.enable({ apis: ['setTimeout'] });
    const start = guideModule.windowStart(0, Date.now());
    const channel = (id, programs) => ({ channel: { id, image_url: id + '.png', description: 'C' + id, type: 'tv' },
        regionIds: [1], regions: [], programs: programs.map(([pid, title, at]) => ({ program_id: pid, title,
            start: start + at * HOUR, end: start + (at + 1) * HOUR, epg_channel_id: String(id) })) });
    state.epg = [channel(1, [[1, 'News', 3], [2, 'Quiz', 4]]), channel(2, [[3, 'Film', 3]]), channel(3, [[4, 'Late News', 1]])];
    view = mount(guideModule.guideElement, { channels: {} });
    assert.equal(view.root.querySelector('img.channel-logo').classList.contains('channel-logo-plain'), true, 'no dark tile');
    view.vm.programQuery = 'news';
    await tick();
    assert.equal(view.root.querySelectorAll('.guide-row').length, 2, 'the channel without a match is hidden');
    assert.deepEqual([...view.root.querySelectorAll('.guide-program.match .title')].map((e) => e.textContent), ['News', 'Late News']);
    assert.equal(view.root.querySelectorAll('.guide-program.dimmed').length, 1);
    t.mock.timers.tick(400);
    await tick();
    assert.equal(view.root.querySelector('.guide-program.current .title').textContent, 'Late News', 'the first match not yet over');
    assert.match(text(view.root), /1 of 2/);
    view.root.querySelector('button[aria-label="Next match"]').click();
    await tick();
    assert.equal(view.root.querySelector('.guide-program.current .title').textContent, 'News');
    view.root.querySelector('button[aria-label="Next match"]').click();
    await tick();
    assert.equal(view.root.querySelector('.guide-program.current .title').textContent, 'Late News', 'round again');
    view.vm.programQuery = 'cricket';
    await tick();
    assert.match(text(view.root), /Nothing in this day's guide matches “cricket”/);
});

test('another day of the guide is asked for from its start here, with the time zone', async () => {
    const calls = stubFetch(() => []);
    state.epg = [];
    view = mount(guideModule.guideElement, { channels: {} });
    view.vm.setEpgDay(2);
    await wait();
    const expected = new Date(guideModule.windowStart(2, Date.now())).toISOString();
    assert.deepEqual(calls.map((c) => c.params.for_date), [expected]);
    assert.match(expected, /Z$/, 'an exact moment, so a server in another time zone gives the right day');
    assert.equal(state.epgForDate, expected, 'kept, so refreshes reload this day');
    view.vm.setEpgDay(0);
    await wait();
    assert.equal(state.epgForDate, '');
});

// ---- labels ----

test('labels for episodes, durations and days', () => {
    assert.equal(utils.episodeLabel('2', '3', 'Pilot'), 'S2 E3 · Pilot');
    assert.equal(utils.episodeLabel('2024', '', ''), 'S2024');
    assert.equal(utils.episodeLabel('', '', 'Pilot'), 'Pilot');
    assert.equal(utils.episodeLabel('', '5', ''), 'S? E5');
    assert.equal(utils.durationLabel(90 * 60000), '1 h 30 min');
    assert.equal(utils.durationLabel(2 * HOUR), '2 h');
    assert.equal(utils.durationLabel(30 * 60000), '30 min');
    assert.equal(utils.durationLabel(0), '< 1 min');
    const now = new Date(2026, 11, 18, 21).getTime();
    assert.equal(utils.dayLabel(new Date(2026, 11, 18, 6).getTime(), now), 'Today');
    assert.equal(utils.dayLabel(new Date(2026, 11, 19, 23).getTime(), now), 'Tomorrow');
    assert.equal(utils.dayLabel(new Date(2026, 11, 17, 1).getTime(), now), 'Yesterday');
    assert.match(utils.dayLabel(new Date(2026, 11, 23).getTime(), now), /23/);
    assert.match(utils.dayLabel(new Date(2025, 0, 2).getTime(), now), /2025/);
});

test('the type of a programme is worked out from its genre and details', () => {
    const at = (minutes, over = {}) => ({ start: 0, end: minutes * 60000, genre: 'Drama', ...over });
    assert.equal(utils.programKind(at(30, { genre: 'News' })), 'news');
    assert.equal(utils.programKind(at(120, { genre: 'Sports' })), 'sport');
    assert.equal(utils.programKind(at(60, { series_no: '2', episode_no: '3' })), 'series');
    assert.equal(utils.programKind(at(120, { episode_title: 'Pilot' })), 'series', 'a long episode is not a movie');
    assert.equal(utils.programKind(at(110, { genre: 'Action & Adventure' })), 'movie');
    assert.equal(utils.programKind(at(90, { genre: 'Special Interest' })), 'other', 'a long documentary is not a movie');
    assert.equal(utils.programKind(at(30)), 'other');
});

test('the guide can show only one type or genre of programme', async (t) => {
    t.mock.timers.enable({ apis: ['setTimeout'] });
    const start = guideModule.windowStart(0, Date.now());
    const program = (pid, title, at, hours, over) => ({ program_id: pid, title, start: start + at * HOUR,
        end: start + (at + hours) * HOUR, ...over });
    state.epg = [
        { channel: { id: 1, image_url: '', description: 'C1', type: 'tv' }, regionIds: [1], regions: [], programs: [
            program(1, 'The News', 2, 1, { genre: 'News' }), program(2, 'Big Film', 3, 2, { genre: 'Action & Adventure' })] },
        { channel: { id: 2, image_url: '', description: 'C2', type: 'tv' }, regionIds: [1], regions: [], programs: [
            program(3, 'Sitcom', 2, 0.5, { genre: 'Comedy', series_no: '1', episode_no: '2' })] }];
    view = mount(guideModule.guideElement, { channels: {} });
    await tick();
    const genres = [...view.root.querySelectorAll('select[aria-label="Genre"] option')].map((o) => o.textContent);
    assert.deepEqual(genres, ['Any genre', 'Action & Adventure', 'Comedy', 'News']);
    const matches = () => [...view.root.querySelectorAll('.guide-program.match .title')].map((e) => e.textContent);
    view.vm.kindFilter = 'movie';
    await tick();
    assert.deepEqual(matches(), ['Big Film']);
    assert.equal(view.root.querySelectorAll('.guide-row').length, 1, 'channels with none are hidden');
    t.mock.timers.tick(0);
    await tick();
    assert.match(text(view.root), /1 of 1/);
    view.vm.kindFilter = '';
    view.vm.genreFilter = 'Comedy';
    await tick();
    assert.deepEqual(matches(), ['Sitcom']);
    view.vm.programQuery = 'news';
    await tick();
    assert.match(text(view.root), /Nothing in this day's guide matches “news” with these filters/);
    view.vm.clearFilters();
    await tick();
    assert.equal(view.root.querySelectorAll('.guide-program.dimmed').length, 0);
    assert.equal(view.root.querySelectorAll('.guide-row').length, 2);
});

// ---- best channels ----

// Two ids of channel 7 (guide ids 70 and 71) and one of ABC (20); radio (99) was not considered
const BEST = {
    source: 'listing', region: 'Sunny Coast', region_set: false, regions: ['Sunny Coast', 'Big City'], scan: null,
    ids: 3, untested: [], not_working: [], scanning: false,
    considered: { channel_ids: ['6', '60', '2'], epg_ids: [20, 70, 71] },
    channels: [
        { channel_id: '2', number: '2', name: 'ABC', epg_id: 20, hd: false, status: 'listed', errors: 0, alternatives: [] },
        { channel_id: '6', number: '6', name: '7', epg_id: 70, hd: false, status: 'listed', errors: 0,
            alternatives: [{ channel_id: '60', number: '60', hd: true }] },
    ],
};
const guideRow = (id, name, programs = []) => ({ channel: { id, name, image_url: '', description: name, type: 'tv' },
    regionIds: [1], regions: [], programs });

test('only the best id of each channel is shown, unless every id is asked for (and remembered)', () => {
    assert.equal(store.channelChoice(), null, 'not known yet: everything is shown');
    state.bestChannels = BEST;
    const choice = store.channelChoice();
    assert.deepEqual(['6', '60', '2', '99'].map(choice.hidesChannel), [false, true, false, false]);
    assert.deepEqual([70, 71, 20, 99].map(choice.hidesGuide), [false, true, false, false]);
    assert.equal(choice.number(70), 6);
    store.setShowAllChannels(true);
    assert.equal(store.channelChoice(), null);
    assert.equal(localStorage.getItem('fetchtvweb.allChannels'), 'true');
});

test('the guide shows one row per channel in number order, and every id when switched on', async () => {
    state.bestChannels = BEST;
    state.epg = [guideRow(99, 'Radio'), guideRow(71, '7 HD'), guideRow(70, '7'), guideRow(20, 'ABC')];
    view = mount(guideModule.guideElement, { channels: {} });
    await tick();
    const rows = () => [...view.root.querySelectorAll('img.channel-logo')].map((i) => i.getAttribute('alt'));
    assert.deepEqual(rows(), ['ABC', '7', 'Radio']);
    assert.equal(view.root.querySelector('select[aria-label="Region"]'), null, 'no region to pick: the best are shown');
    const all = view.root.querySelector('#guideAllIds');
    assert.equal(all.checked, true, 'duplicates are hidden unless switched off');
    all.checked = false;
    all.dispatchEvent(new window.Event('change'));
    await tick();
    assert.deepEqual(rows(), ['Radio', '7 HD', '7', 'ABC']);
    assert.ok(view.root.querySelector('select[aria-label="Region"]'));
});

test('booking and search results use the best id of a channel', () => {
    addBox({ 60: { id: 60, epg_id: 70, name: '7 HD' }, 6: { id: 6, epg_id: 70, name: '7' }, 2: { id: 2, epg_id: 20, name: 'ABC' },
        61: { id: 61, epg_id: 71, name: '7 again' } });
    state.bestChannels = BEST;
    assert.deepEqual(booking.channelsOnBox([1, 2, 3], ['71', '70', '20']).map((c) => c.channel.name), ['7', 'ABC']);
    assert.deepEqual(booking.channelsOnBox([1], ['71']).map((c) => c.channel.name), ['7 again'],
        'shown only on an id not chosen: that one is offered');
});

test('the channels page shows the choice, sets the region and runs a scan to the end', async () => {
    let scan = { running: false, log: [] };
    let best = BEST;
    const calls = stubFetch((path) => {
        switch (path) {
            case 'channels': return best;
            case 'channel_scan': return scan;
            default: return { result: 'ok' };
        }
    });
    addBox({ 2: { id: 2, epg_id: 20, name: 'ABC', image_url: 'abc.png' } });
    view = mount(channelsModule.channelsElement);
    await wait();
    assert.match(text(view.root), /2 channels, the best id of each, from the 3 ids/);
    assert.match(text(view.root), /Automatic \(Sunny Coast\)/);
    assert.doesNotMatch(text(view.root), /other id/);
    const rows = () => view.root.querySelectorAll('.col-lg-7 .list-group-item .channel-logo').length;
    const before = rows();
    view.root.querySelector('#channelsAllIds').click();
    await wait();
    assert.match(text(view.root), /All channels/);
    assert.equal(before, 2);
    assert.equal(rows(), 1, 'the channels of this test\'s box');
    view.root.querySelector('#channelsAllIds').click();
    await wait();
    assert.equal(view.root.querySelector('img.channel-logo').getAttribute('src'), 'abc.png');

    const region = view.root.querySelector('#channelRegion');
    region.value = 'Big City';
    region.dispatchEvent(new window.Event('change'));
    await wait();
    assert.ok(calls.some((c) => c.path === 'set_channel_region' && c.params.region === 'Big City'));

    const scanButton = [...view.root.querySelectorAll('button')].find((b) => b.textContent.includes('Scan channels'));
    scanButton.click();
    await tick();
    assert.match(state.prompt.text, /test recording of each of the <b>3<\/b> channel ids/);
    assert.match(state.prompt.text, /about <b>2 minutes<\/b>/);
    scan = { running: true, index: 2, total: 3, current: { number: '6', name: '7' }, waiting: '1 recording(s) in progress',
        log: [{ text: 'Testing 7' }] };
    state.prompt.action('Start the scan');
    await wait();
    assert.ok(calls.some((c) => c.path === 'start_channel_scan' && c.params.seconds === '20'));
    assert.match(text(view.root), /Testing 2 of 3/);
    assert.match(text(view.root), /Waiting: 1 recording\(s\) in progress/);
    assert.match(text(view.root), /no\. 6 7/);

    scan = { running: false, log: [{ text: 'Finished.' }] };
    best = { ...BEST, source: 'scan', scan: { time: new Date().toISOString(), complete: true, counts: { working: 2, refused: 1 } },
        not_working: [{ channel_id: '60', number: '60', name: '7 HD', reason: 'The box refused to record it' }] };
    await wait(channelsModule.POLL_MSEC + 100);
    await wait();
    assert.ok(toasts().includes('success: Channel scan finished'));
    assert.match(text(view.root), /ids work here, 1 do not/);
    assert.match(text(view.root), /The box refused to record it/);
});

test('the channels page badges the picture a scan measured, not the box\'s HD flag', async () => {
    const measured = { ...BEST.channels[1], status: 'working', video: 'H.264', megabits: 9.1, hd: false, width: 1920, height: 1080,
        interlaced: true, alternatives: [{ channel_id: '60', number: '60', hd: true, width: 720, height: 576, interlaced: true }] };
    const listedHd = { ...BEST.channels[0], hd: true };
    stubFetch((path) => (path === 'channels' ? { ...BEST, channels: [listedHd, measured] } : { running: false, log: [] }));
    view = mount(channelsModule.channelsElement);
    await wait();
    const badges = [...view.root.querySelectorAll('.list-group-item .badge')];
    assert.deepEqual(badges.map((b) => b.textContent.trim()), ['1080i'], 'no HD badge from the box\'s list');
    assert.equal(badges[0].getAttribute('title'), '1920 × 1080, interlaced (measured in the scan)');
});

test('a scan can be stopped, and its results forgotten', async () => {
    let scan = { running: true, index: 1, total: 3, log: [] };
    const calls = stubFetch((path) => path === 'channels' ? { ...BEST, scan: { time: '', counts: {} } }
        : path === 'channel_scan' ? scan : { result: 'ok' });
    view = mount(channelsModule.channelsElement);
    await wait();
    [...view.root.querySelectorAll('button')].find((b) => b.textContent.includes('Stop the scan')).click();
    await wait();
    assert.ok(calls.some((c) => c.path === 'stop_channel_scan'));
    assert.ok(toasts().some((t) => t.startsWith('info: Stopping')));
    scan = { running: false, stopped: true, log: [] };
    view.vm.setScan(scan);
    await wait();
    assert.ok(toasts().some((t) => t.startsWith('warning: Channel scan stopped')));
    [...view.root.querySelectorAll('button')].find((b) => b.textContent.includes('Forget the scan')).click();
    await tick();
    state.prompt.action('Forget the scan');
    await wait();
    assert.ok(calls.some((c) => c.path === 'forget_channel_scan'));
});

test('a channel\'s picture is labelled by how it was scanned', () => {
    const before = state.bestChannels;
    const quality = (interlaced) => {
        state.bestChannels = { channels: [{ channel_id: '1', height: 1080, interlaced }] };
        return booking.channelQuality({ id: '1' });
    };
    const title = 'Picture measured in the channel scan: 1080';
    try {
        assert.deepEqual(quality(false), { label: '1080p', title: title + ', progressive', rank: 2161 });
        assert.deepEqual(quality(true), { label: '1080i', title: title + ', interlaced', rank: 2160 });
        assert.deepEqual(quality(null), { label: '1080 lines', title, rank: 2160 });
        assert.deepEqual(quality(undefined), { label: '1080 lines', title, rank: 2160 });
    } finally {
        state.bestChannels = before;
    }
});

test('the channels page shows how an aerial channel is received', async () => {
    const reception = { 2: { frequency: 578.5, strength: 78, quality: 100, time: 1_700_000_000 } };
    stubFetch((path) => (path === 'channels' ? { ...BEST, reception } : { running: false, log: [] }));
    view = mount(channelsModule.channelsElement);
    await wait();
    const lines = [...view.root.querySelectorAll('.channel-reception')];
    assert.deepEqual(lines.map((line) => text(line).trim()), ['578.5 MHz · Signal 78% · Quality 100%']);
    assert.match(lines[0].getAttribute('title'), /every channel on this frequency/);
});
