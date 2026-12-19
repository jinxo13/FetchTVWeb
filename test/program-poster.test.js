import { test, beforeEach, afterEach } from 'node:test';
import assert from 'node:assert/strict';
import { setupBrowser, mount, tick } from './helpers.js';

setupBrowser();
const store = (await import('../www/js/store.js')).default();
const state = store.state;
const posterElement = (await import('../www/js/components/program-poster.js')).default().posterElement;
const programElement = (await import('../www/js/components/program-card.js')).default().programElement;
const recordingElement = (await import('../www/js/components/recording-card.js')).default().recordingElement;
const recordingsElement = (await import('../www/js/components/recordings-card.js')).default().recordingsElement;
const programRecordElement = (await import('../www/js/components/program-record-card.js')).default().programRecordElement;
const seriesElement = (await import('../www/js/components/series-recordings-card.js')).default().seriesElement;

const TID = '100|AA:BB';
const HOUR = 60 * 60 * 1000;
const recording = (over = {}) => ({
    id: 1, terminal_id: TID, name: 'Bluey', season: '2', episode: '3', episode_title: 'Pilot', channel_id: '10',
    program_start: 1_700_000_000_000, record_start: 1_700_000_000_000, record_end: 1_700_000_600_000,
    size: 2048, ...over,
});
const poster = (root) => root.querySelector('img.program-poster');
const titleOf = (img) => new URLSearchParams(img.getAttribute('src').split('?')[1]).get('title');
const posterTitle = (root) => titleOf(poster(root));

let view;
beforeEach(() => {
    state.artworkEnabled = true;
    state.boxes = {};
    state.recordings = [];
    state.recordingsLoaded = true;
    state.selectedProgram = null;
});
afterEach(() => { view?.unmount(); view = null; });

test('a poster is asked for by title, and loads only when it scrolls into view', () => {
    view = mount(posterElement, { title: ' Danger Man ' });
    const img = poster(view.root);
    assert.equal(img.getAttribute('src'), 'artwork?kind=poster&title=Danger+Man');
    assert.equal(img.getAttribute('loading'), 'lazy');
    assert.equal(img.getAttribute('alt'), '');
});

test('there are no posters while the server has no FETCHTV_PVR_URL', () => {
    state.artworkEnabled = false;
    view = mount(posterElement, { title: 'Bluey' });
    assert.equal(poster(view.root), null);
});

test('news, sport and untitled programmes get no poster', () => {
    for (const props of [{ title: 'ABC News', genre: 'News' }, { title: 'Footy', genre: 'Sport - Football' },
        { title: '  ' }, {}]) {
        view = mount(posterElement, props);
        assert.equal(poster(view.root), null, JSON.stringify(props));
        view.unmount();
    }
    view = mount(posterElement, { title: 'Bluey', genre: 'Children' });
    assert.ok(poster(view.root));
});

test('a title without a picture disappears, and is not asked for again', async () => {
    view = mount(posterElement, { title: 'Nothing Here' });
    poster(view.root).dispatchEvent(new window.Event('error'));
    await tick();
    assert.equal(poster(view.root), null);
    view.unmount();
    view = mount(posterElement, { title: 'Nothing Here' });
    assert.equal(poster(view.root), null, 'remembered while the page is open');
});

test('a guide search result shows its programme\'s poster at twice the list size', () => {
    const start = Date.now() + HOUR;
    view = mount(programElement, { match: { match: 1, program_ids: [7], epg_channels: ['42'],
        program: { program_id: 7, title: 'Casablanca', genre: 'Drama', start, end: start + 2 * HOUR } } });
    assert.equal(posterTitle(view.root), 'Casablanca');
    assert.ok(poster(view.root).classList.contains('program-poster-lg'));
});

test('a recording shows its poster, except in a list grouped by show, where the show heading has it', async () => {
    view = mount(recordingElement, { recording: recording(), type: 'stored' });
    assert.equal(posterTitle(view.root), 'Bluey');
    view.unmount();
    view = mount(recordingElement, { recording: recording(), type: 'stored', grouped: true });
    assert.equal(poster(view.root), null);
    view.unmount();

    state.recordings = [recording(), recording({ id: 2, episode: '4' })];
    view = mount(recordingsElement);
    await tick();
    assert.deepEqual([...view.root.querySelectorAll('.show-row img.program-poster')].map(titleOf), ['Bluey']);
    assert.equal(view.root.querySelector('.show-row img.channel-logo'), null, 'each episode has its own channel');
});

test('a programme\'s own view shows its poster at twice the list size', async () => {
    view = mount(programRecordElement);
    const start = Date.now() + HOUR;
    state.selectedProgram = { program: { program_id: 7, epg_channel_id: '42', title: 'Casablanca', genre: 'Drama',
        start, end: start + 2 * HOUR }, program_ids: [7], epg_channels: ['42'] };
    await tick();
    assert.equal(posterTitle(view.root), 'Casablanca');
    assert.ok(poster(view.root).classList.contains('program-poster-lg'));
});

test('a programme\'s own view has no poster for the news', async () => {
    view = mount(programRecordElement);
    state.selectedProgram = { program: { program_id: 8, epg_channel_id: '42', title: 'ABC News', genre: 'News',
        start: Date.now(), end: Date.now() + HOUR }, program_ids: [8], epg_channels: ['42'] };
    await tick();
    assert.ok(view.root.querySelector('.modal-title'));
    assert.equal(poster(view.root), null);
});

test('each series recording shows its show\'s poster', () => {
    view = mount(seriesElement, { series: [{ id: 'SL1', name: 'Bluey', terminal_id: TID, channel_id: '10' },
        { id: 'SL2', name: 'Vera', terminal_id: TID, channel_id: '10' }] });
    const posters = [...view.root.querySelectorAll('img.program-poster')];
    assert.deepEqual(posters.map(titleOf), ['Bluey', 'Vera']);
    assert.ok(posters.every((img) => !img.classList.contains('program-poster-lg')), 'lists use the list size');
});

test('the channel logo sits right of the poster, below the title and details', () => {
    store.setBox(TID, { terminal_id: TID });
    state.boxes[TID].channels = { 10: { id: '10', image_url: 'abc.png', description: 'ABC' } };
    const check = (root, title) => {
        const column = poster(root).nextElementSibling;
        assert.equal(column.querySelector('img.channel-logo').getAttribute('src'), 'abc.png');
        const logo = column.querySelector('img.channel-logo');
        assert.ok(logo.compareDocumentPosition(column.querySelector(title)) & Node.DOCUMENT_POSITION_PRECEDING);
        assert.ok(logo.compareDocumentPosition(column.querySelector('.text-body-secondary')) & Node.DOCUMENT_POSITION_PRECEDING);
    };
    view = mount(seriesElement, { series: [{ id: 'SL1', name: 'Bluey', terminal_id: TID, channel_id: '10' }] });
    check(view.root, '.fw-semibold');
});

test('a recording\'s channel logo sits left of its text, after the poster when there is one', () => {
    store.setBox(TID, { terminal_id: TID });
    state.boxes[TID].channels = { 10: { id: '10', image_url: 'abc.png', description: 'ABC' } };
    view = mount(recordingElement, { recording: recording(), type: 'stored' });
    const logo = poster(view.root).nextElementSibling;
    assert.ok(logo.matches('img.channel-logo'));
    assert.ok(logo.nextElementSibling.querySelector('.fw-semibold'), 'the text follows it');
    view.unmount();
    view = mount(recordingElement, { recording: recording(), type: 'stored', grouped: true });
    assert.ok(view.root.querySelector('.item-row').firstElementChild.matches('img.channel-logo'), 'first in an episode under its show');
});
