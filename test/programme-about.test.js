import { test, beforeEach, afterEach } from 'node:test';
import assert from 'node:assert/strict';
import { setupBrowser, stubFetch, mount, tick } from './helpers.js';

setupBrowser();
const state = (await import('../www/js/store.js')).default().state;
const aboutElement = (await import('../www/js/components/programme-about.js')).default().aboutElement;
const programRecordElement = (await import('../www/js/components/program-record-card.js')).default().programRecordElement;
const recordingsElement = (await import('../www/js/components/recordings-card.js')).default().recordingsElement;

const wait = (msec = 20) => new Promise((resolve) => setTimeout(resolve, msec));
const text = (root) => root.textContent.replace(/\s+/g, ' ').trim();
const SHOW = {
    tmdb: 'tv/82728', link: 'https://www.themoviedb.org/tv/82728', media: 'tv', name: 'Bluey', year: '2018',
    overview: 'A blue heeler puppy.', genres: ['Animation', 'Kids'], rating: 8.64, votes: 900, runtime: 7,
    seasons: 3, episodes: 154, networks: ['ABC Kids'], status: 'Returning Series', first_aired: '2018-10-01',
    last_aired: '2024-04-14',
};

let view;
beforeEach(() => { state.artworkEnabled = true; state.selectedProgram = null; });
afterEach(() => { view?.unmount(); view = null; state.artworkEnabled = false; });

test('a show\'s score, genres, years, seasons, network and overview are shown, with a link to TMDB', async () => {
    const calls = stubFetch(() => SHOW);
    view = mount(aboutElement, { title: ' Bluey ', genre: 'Children' });
    await wait();
    assert.deepEqual(calls, [{ path: 'artwork_details', params: { title: 'Bluey' } }]);
    const score = view.root.querySelector('a.badge');
    assert.equal(score.textContent.trim(), '8.6');
    assert.equal(score.getAttribute('href'), SHOW.link);
    assert.equal(score.getAttribute('title'), 'TMDB user score, from 900 votes');
    assert.deepEqual([...view.root.querySelectorAll('.badge.rounded-pill')].map((b) => b.textContent), ['Animation', 'Kids']);
    assert.match(text(view.root), /2018– · 3 seasons · 154 episodes · ABC Kids/);
    const more = view.root.querySelector('a[aria-label="More on TMDB"]');
    assert.equal(more.getAttribute('href'), SHOW.link);
    assert.ok(more.closest('.d-flex'), 'on the badge row, not a line of its own');
    assert.match(text(view.root), /A blue heeler puppy\.\s*More from TMDB$/);
});

test('an ended show gives its years, and a movie its year and length', async () => {
    stubFetch(() => ({ ...SHOW, status: 'Ended', seasons: 1, episodes: 1 }));
    view = mount(aboutElement, { title: 'Bluey' });
    await wait();
    assert.match(text(view.root), /2018–2024 · 1 season · 1 episode/);
    view.unmount();
    stubFetch(() => ({ tmdb: 'movie/1', link: 'l', media: 'movie', first_aired: '2008-10-10', runtime: 128,
        rating: null, genres: [], networks: [] }));
    view = mount(aboutElement, { title: 'Body of Lies' });
    await wait();
    assert.equal(view.root.querySelector('a.badge'), null, 'no score without votes');
    assert.match(text(view.root), /^TMDB\s*2008 · 2 h 8 min\s*More from TMDB$/);
});

test('the overview is left out when it is the guide\'s synopsis, and opens up when clicked', async () => {
    stubFetch(() => SHOW);
    view = mount(aboutElement, { title: 'Bluey', synopsis: 'A blue heeler puppy.' });
    await wait();
    assert.equal(view.root.querySelector('p'), null);
    view.unmount();
    view = mount(aboutElement, { title: 'Bluey', synopsis: 'Bingo gets lost.' });
    await wait();
    const overview = view.root.querySelector('p');
    assert.ok(overview.classList.contains('line-clamp-3'));
    overview.click();
    await tick();
    assert.ok(!overview.classList.contains('line-clamp-3'));
});

test('nothing is asked for news, sport, no title, or while pictures are off; nothing is shown without details', async () => {
    const calls = stubFetch(() => ({ ok: false, status: 404, json: null }));
    for (const props of [{ title: '10 News', genre: 'News' }, { title: 'Footy', genre: 'Sport' }, { title: ' ' }]) {
        view = mount(aboutElement, props);
        view.unmount();
    }
    state.artworkEnabled = false;
    view = mount(aboutElement, { title: 'Bluey' });
    view.unmount();
    assert.equal(calls.length, 0);
    state.artworkEnabled = true;
    view = mount(aboutElement, { title: 'Nothing Known' });
    await wait();
    assert.equal(calls.length, 1);
    assert.equal(text(view.root), '');
});

test('a late answer for the previous title is dropped', async () => {
    let release;
    stubFetch((path, params) => params.title === 'Old' ? new Promise((resolve) => { release = () => resolve(SHOW); })
        : { ...SHOW, name: 'New', overview: 'The new one.' });
    view = mount(aboutElement, { title: 'Old' });
    await tick();
    view.vm.$.props.title = 'New';
    await wait();
    release();
    await wait();
    assert.match(text(view.root), /The new one\./);
});

test('a programme\'s own view shows the details of its show', async () => {
    stubFetch(() => SHOW);
    view = mount(programRecordElement);
    const start = Date.now() + 3600000;
    state.selectedProgram = { program: { program_id: 7, epg_channel_id: '42', title: 'Bluey', genre: 'Children',
        synopsis: 'Bingo gets lost.', start, end: start + 600000 }, program_ids: [7], epg_channels: ['42'] };
    await wait();
    view.root.querySelector('.about-more').click();
    await tick();
    assert.match(text(view.root), /8\.6.*Bingo gets lost\..*A blue heeler puppy\./);
});

test('a show in the recordings shows what TMDB says about it without being opened', async () => {
    const calls = stubFetch(() => SHOW);
    state.recordingsLoaded = true;
    state.recordings = [1, 2].map((id) => ({ id, terminal_id: '100|AA:BB', name: 'Bluey', season: '1', episode: String(id),
        record_start: 1_700_000_000_000 + id, record_end: 1_700_000_600_000 + id, size: 10 }));
    try {
        view = mount(recordingsElement);
        await wait();
        assert.equal(view.root.querySelector('.show-header').getAttribute('aria-expanded'), 'false');
        assert.ok(view.root.querySelector('.show-row .programme-about'), 'in the show\'s row');
        assert.deepEqual(calls.filter((c) => c.path === 'artwork_details').map((c) => c.params), [{ title: 'Bluey' }]);
        assert.match(text(view.root), /8\.6.*2018– · 3 seasons.*A blue heeler puppy\./);
    } finally {
        state.recordings = [];
    }
});

test('what the guide says already is not said again', async () => {
    const said = 'Ada leaves the city with a suitcase full of presents to join her long-lost family.';
    const more = 'Last year she met Dr. Example. Will he be there?';
    for (const [overview, synopsis, expected] of [
        ['Ada leaves the City with a suitcase full of presents to join her long- lost family. ' + more, said, more],
        [said, said + ' ', ''], [said, said + ' New.', ''], ['Short.', 'short', ''], [more, said, more], [more, '', more]]) {
        stubFetch(() => ({ ...SHOW, overview }));
        view = mount(aboutElement, { title: 'Example', synopsis });
        await wait();
        assert.equal(view.root.querySelector('p')?.textContent ?? '', expected);
        view.unmount();
    }
    view = null;
});

const example = (over) => {
    const start = Date.now() + 3600000;
    return { program: { program_id: 7, epg_channel_id: '42', title: 'Example', synopsis: 'From the guide.', start,
        end: start + 600000, ...over }, program_ids: [7], epg_channels: ['42'] };
};

test('a programme\'s own view has the score and TMDB link under the picture, and the rest under About', async () => {
    for (const media of ['movie', 'tv']) {
        view?.unmount();
        stubFetch(() => ({ ...SHOW, media }));
        view = mount(programRecordElement);
        state.selectedProgram = example({ title: 'Example ' + media });
        await wait();
        const score = view.root.querySelector('.program-art .program-score');
        assert.equal(score.querySelector('a.badge').textContent.trim(), '8.6');
        assert.equal(score.querySelector('a.tmdb-link').getAttribute('href'), SHOW.link);
        assert.doesNotMatch(text(view.root), /A blue heeler puppy/);
        const more = view.root.querySelector('.about-more');
        assert.equal(more.textContent.trim(), media === 'tv' ? 'About the show' : 'About the movie');
        more.click();
        await tick();
        assert.match(text(view.root), /From the guide\..*154 episodes.*A blue heeler puppy\./);
        assert.equal(more.getAttribute('aria-expanded'), 'true');
        more.click();
        await tick();
        assert.doesNotMatch(text(view.root), /A blue heeler puppy/);
    }
});

test('the TMDB link goes to the episode when the server knows its page', async () => {
    const page = SHOW.link + '/season/2/episode/5';
    const calls = stubFetch(() => ({ ...SHOW, episode_link: page }));
    view = mount(programRecordElement);
    state.selectedProgram = example({ series_no: 2, episode_no: 5, episode_title: 'The Visit' });
    await wait();
    assert.deepEqual(calls.filter((c) => c.path === 'artwork_details').map((c) => c.params),
        [{ title: 'Example', season: '2', episode: '5', subtitle: 'The Visit', description: 'From the guide.' }]);
    const link = view.root.querySelector('a.tmdb-link');
    assert.equal(link.getAttribute('href'), page);
    assert.equal(link.getAttribute('title'), 'This episode on TMDB');
    assert.equal(view.root.querySelector('.program-score a.badge').getAttribute('href'), SHOW.link, 'the show\'s score');
});

test('a movie\'s recording has the guide\'s description, with or without TMDB\'s', async () => {
    state.recordingsLoaded = true;
    state.recordings = [{ id: 1, terminal_id: '100|AA:BB', name: 'Example Film', description: 'From the guide.',
        record_start: 1_700_000_000_000, record_end: 1_700_000_600_000, size: 10 }];
    try {
        for (const [details, button] of [[{ ...SHOW, media: 'movie' }, true], [null, false]]) {
            stubFetch(() => details);
            view = mount(recordingsElement);
            await wait();
            assert.equal(text(view.root).split('From the guide.').length, 2, 'once');
            assert.equal(!!view.root.querySelector('.about-more'), button);
            assert.doesNotMatch(text(view.root), /A blue heeler puppy/);
            view.unmount();
        }
        view = null;
    } finally {
        state.recordings = [];
    }
});

test('a wrong match is put right from under About', async () => {
    const found = { tmdb: 'tv/9', name: 'Other Show', year: '2001', media: 'tv', overview: 'Another one.', thumbnail: null };
    let chosen = false;
    const calls = stubFetch((path) => {
        if (path === 'artwork_matches') return { results: [found] };
        if (path === 'set_artwork_match') { chosen = true; return { success: true }; }
        return chosen ? { ...SHOW, overview: 'The right one.' } : SHOW;
    });
    view = mount(aboutElement, { title: 'Fix Me', side: true });
    await wait();
    assert.equal(view.root.querySelector('.fix-match'), null, 'not until About is open');
    view.root.querySelector('.about-more').click();
    await tick();
    view.root.querySelector('.fix-match-toggle').click();
    await wait();
    assert.match(view.root.querySelector('.fix-match-results').textContent, /Other Show/);
    view.root.querySelector('.fix-match-use').click();
    await wait();
    assert.deepEqual(calls.find((c) => c.path === 'set_artwork_match').params,
        { title: 'Fix Me', action: 'set', reference: 'tv/9' });
    assert.ok(calls.filter((c) => c.path === 'artwork_details').at(-1).params.v, 'asked afresh');
    assert.match(view.root.textContent, /The right one\./, 'still open, with the new details');
    assert.equal(view.root.querySelector('.fix-match-panel'), null);
    delete state.artworkVersions['Fix Me'];
});

test('the cast is listed under About, with their photos', async () => {
    const photo = 'https://image.example/ada.jpg';
    stubFetch(() => ({ ...SHOW, cast: [{ id: 7, name: 'Ada Example', character: 'Captain', photo },
        { name: 'Bo Sample', character: '', photo: null }] }));
    view = mount(aboutElement, { title: 'Bluey', side: true });
    await wait();
    view.root.querySelector('.about-more').click();
    await tick();
    const people = [...view.root.querySelectorAll('.about-cast li')];
    assert.deepEqual(people.map((li) => li.textContent.replace(/\s+/g, ' ').trim()), ['Ada ExampleCaptain', 'Bo Sample']);
    assert.equal(people[0].querySelector('img').getAttribute('src'), photo);
    assert.ok(people[1].querySelector('.cast-no-photo'));
    assert.equal(people[0].querySelector('a.cast-link').getAttribute('href'), 'cast_link?id=7');
    assert.equal(people[1].querySelector('a'), null, 'nowhere to send without an id');
});

test('a show heading keeps the cast and Wrong match under More from TMDB', async () => {
    stubFetch(() => ({ ...SHOW, cast: [{ name: 'Ada Example', character: 'Captain', photo: null }] }));
    view = mount(aboutElement, { title: 'Bluey' });
    await wait();
    assert.ok(view.root.querySelector('p'), 'a series overview stays in view');
    assert.equal(view.root.querySelector('.about-cast, .fix-match'), null);
    view.root.querySelector('.about-more').click();
    await tick();
    assert.ok(view.root.querySelector('.about-cast li'));
    assert.ok(view.root.querySelector('.fix-match-toggle'));
    const opened = view.root.querySelector('.about-more + div');
    assert.ok(opened.firstElementChild.classList.contains('fix-match'), 'first, so it reads as about the show');
});
