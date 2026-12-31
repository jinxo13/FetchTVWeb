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

test('there are no posters while the server has no EPG_ART_ENHANCER_URL', () => {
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

test('a recording shows its poster, also under its show\'s heading in a grouped list', async () => {
    view = mount(recordingElement, { recording: recording(), type: 'stored' });
    assert.equal(posterTitle(view.root), 'Bluey');
    view.unmount();
    view = mount(recordingElement, { recording: recording(), type: 'stored', grouped: true });
    assert.equal(posterTitle(view.root), 'Bluey');
    assert.equal(view.root.querySelector('.programme-backdrop'), null, 'the show\'s group has the picture behind it');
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

test('a recording\'s channel logo is under its action buttons', () => {
    store.setBox(TID, { terminal_id: TID });
    state.boxes[TID].channels = { 10: { id: '10', image_url: 'abc.png', description: 'ABC' } };
    for (const grouped of [false, true]) {
        view = mount(recordingElement, { recording: recording(), type: 'stored', grouped });
        const art = view.root.querySelector('.recording-art');
        assert.equal(art.querySelector('img.channel-logo'), null);
        assert.ok(view.root.querySelector('.item-actions + img.channel-logo.channel-logo-md'));
        view.unmount();
    }
    view = null;
});

test('a recording shows the picture from its episode, or else the guide\'s', async () => {
    view = mount(recordingElement, { recording: recording({ name: 'Still Show', picture: 'guide_picture?id=3' }),
        type: 'stored' });
    const src = () => view.root.querySelector('img.program-poster').getAttribute('src');
    assert.match(src(), /^artwork\?kind=still&title=Still\+Show&season=2&episode=3&subtitle=Pilot$/);
    view.root.querySelector('img.program-poster').dispatchEvent(new window.Event('error'));
    await tick();
    assert.equal(src(), 'guide_picture?id=3');
});

test('the guide\'s own picture is shown first, whatever the genre and without EPG_ART_ENHANCER_URL', () => {
    state.artworkEnabled = false;
    view = mount(posterElement, { title: 'ABC News', genre: 'News', picture: 'guide_picture?id=7' });
    assert.equal(poster(view.root).getAttribute('src'), 'guide_picture?id=7');
});

test('a wide guide picture gets a wide frame, and a poster-shaped one does not', async () => {
    for (const [width, height, wide] of [[910, 512, true], [500, 750, false]]) {
        view = mount(posterElement, { title: 'Bluey', picture: 'guide_picture?id=7' });
        const img = poster(view.root);
        Object.defineProperties(img, { naturalWidth: { value: width }, naturalHeight: { value: height } });
        img.dispatchEvent(new window.Event('load'));
        await tick();
        assert.equal(img.classList.contains('program-poster-wide'), wide);
        view.unmount();
    }
});

test('a guide picture that does not load gives way to the poster by title', async () => {
    view = mount(posterElement, { title: 'Vera', picture: 'guide_picture?id=8' });
    poster(view.root).dispatchEvent(new window.Event('error'));
    await tick();
    assert.equal(poster(view.root).getAttribute('src'), 'artwork?kind=poster&title=Vera');
    poster(view.root).dispatchEvent(new window.Event('error'));
    await tick();
    assert.equal(poster(view.root), null);
});

test('a recording and a guide result pass on their picture', () => {
    view = mount(recordingElement, { recording: recording({ picture: 'guide_picture?id=9', season: '', episode: '', episode_title: '', description: '' }), type: 'stored' });
    assert.equal(poster(view.root).getAttribute('src'), 'guide_picture?id=9');
    view.unmount();
    const start = Date.now() + HOUR;
    view = mount(programElement, { match: { match: 1, program_ids: [7], epg_channels: ['42'],
        program: { program_id: 7, title: 'Casablanca', start, end: start + HOUR, picture: 'guide_picture?id=10' } } });
    assert.equal(poster(view.root).getAttribute('src'), 'guide_picture?id=10');
});

const backdrop = (root) => root.querySelector('.programme-backdrop img');
const asked = (img) => Object.fromEntries(new URLSearchParams(img.getAttribute('src').split('?')[1]));

test('the picture behind a recording is the show\'s, or none', async () => {
    view = mount(recordingElement, { recording: recording({ name: 'Backdrop Show' }), type: 'stored' });
    assert.deepEqual(asked(backdrop(view.root)), { kind: 'landscape', title: 'Backdrop Show' });
    backdrop(view.root).dispatchEvent(new window.Event('error'));
    await tick();
    assert.equal(backdrop(view.root), null);
});

test('there is no picture behind anything without EPG_ART_ENHANCER_URL', () => {
    state.artworkEnabled = false;
    view = mount(recordingElement, { recording: recording(), type: 'stored' });
    assert.equal(backdrop(view.root), null);
});

test('a programme\'s own view takes the hero layout once its picture has loaded', async () => {
    view = mount(programRecordElement);
    const start = Date.now() + HOUR;
    state.selectedProgram = { program: { program_id: 9, epg_channel_id: '42', title: 'Hero Film', start,
        end: start + HOUR }, program_ids: [9], epg_channels: ['42'] };
    await tick();
    assert.equal(view.root.querySelector('.program-hero-text'), null);
    assert.ok(view.root.querySelector('.program-art'));
    backdrop(view.root).dispatchEvent(new window.Event('load'));
    await tick();
    assert.equal(view.root.querySelector('.program-hero-text h2').textContent, 'Hero Film');
    assert.equal(view.root.querySelector('.program-art'), null, 'the picture across the top replaces the poster');
});

test('a search result shows its episode\'s picture, with the show\'s behind it', () => {
    const start = Date.now() + HOUR;
    view = mount(programElement, { match: { match: 1, program_ids: [7], epg_channels: ['42'], program: { program_id: 7,
        title: 'Result Show', series_no: 2, episode_no: 5, episode_title: 'Visit', start, end: start + HOUR } } });
    assert.equal(asked(view.root.querySelector('img.program-poster')).kind, 'still');
    assert.deepEqual(asked(backdrop(view.root)), { kind: 'landscape', title: 'Result Show' });
});
