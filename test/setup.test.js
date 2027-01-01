import { test } from 'node:test';
import assert from 'node:assert/strict';
import { setupBrowser, stubFetch, mount, tick } from './helpers.js';

setupBrowser();
const { default: setup } = await import('../www/js/setup.js');

const check = (state, message, more = {}) => ({state, message, fix: null, detail: '', progress: null, ...more});
const step = (id, state, checks = [check(state, id + ' says ' + state)]) =>
    ({id, title: 'Title of ' + id, optional: id !== 'box', state, checks});
const HAVE = {box: 'phoenix', epg: 'setup', pictures: 'enhanced', iptv: 'build'};
const STATUS = {path: 'phoenix', have: HAVE, skipped: [], dispatcharr_url: 'http://192.0.2.10:9191', relay_url: '',
    report: 'FetchTVWeb test\nbox: ok',
    steps: [step('box', 'ok'), step('pictures', 'todo', [check('todo', 'Add a key', {fix: './setup.sh'})]),
        step('guide', 'todo'), step('iptv', 'todo')]};
const settle = async () => {
    for (let i = 0; i < 3; i++) {
        await new Promise((resolve) => setImmediate(resolve));
        await tick();
    }
};

const go = async (page, area) => {
    page.root.querySelector('#menu-' + area).click();
    await settle();
};

async function open(status = STATUS, replies = {}) {
    globalThis.location.hash = '';  // each starts at the summary
    const calls = stubFetch((path, params, options) => {
        const key = (options.method || 'GET') + ' ' + path;
        return replies[key] ?? (key === 'GET setup/status' ? status : key === 'GET settings' ? {type: 'phoenix',
            address: '192.0.2.20', port: 9981, username: 'admin', has_password: true} :
            key === 'GET setup/dispatcharr' ? {connected: false, sources: [], job: {running: false}} : {available: false});
    });
    const page = mount(setup().setupElement);
    await settle();
    return {calls, ...page};
}

test('starts with a summary of every area, and opens one from the menu', async () => {
    const page = await open();
    const menu = [...page.root.querySelectorAll('#menu a')].map((a) => a.id.slice(5));
    assert.deepEqual(menu, ['summary', 'box', 'pictures', 'guide', 'iptv']);
    assert.match(page.root.querySelector('#summary-box').textContent, /Your box.*Phoenix.*box says ok/s);
    assert.match(page.root.querySelector('#summary-pictures').textContent, /Artwork.*Enhanced.*To do.*Add a key/s);
    assert.equal(page.root.querySelector('#address'), null);  // the forms are on their own pages
    assert.equal(page.root.querySelector('#box-phoenix'), null);  // and so are the choices
    await go(page, 'box');
    assert.equal(page.root.querySelector('#summary'), null);
    assert.equal(page.root.querySelector('#menu-box').getAttribute('aria-current'), 'page');
    assert.equal(globalThis.location.hash, '#box');  // reloading stays here
    assert.match(page.root.querySelector('#step-box').textContent, /Title of box.*Done/s);
    assert.equal(page.root.querySelector('#address').value, '192.0.2.20');
    await go(page, 'pictures');
    assert.match(page.root.querySelector('#step-pictures').textContent, /To do · optional.*\.\/setup\.sh/s);
    await go(page, 'summary');
    assert.ok(page.root.querySelector('#summary'));
    assert.equal(globalThis.location.hash, '');
    page.unmount();
});

test('opens the area named in the address, and from a button on the summary', async () => {
    const page = await open();
    page.root.querySelector('#summary-pictures .open').click();
    await settle();
    assert.ok(page.root.querySelector('#step-pictures'));
    globalThis.location.hash = '#guide';
    globalThis.dispatchEvent(new globalThis.window.Event('hashchange'));
    await settle();
    assert.ok(page.root.querySelector('#step-guide'));
    page.unmount();
});

test('locks the guide and IPTV for a Fetch box, and says why', async () => {
    const page = await open({...STATUS, path: 'fetch', have: {...HAVE, box: 'fetch'}, steps: [step('box', 'ok')]});
    assert.match(page.root.querySelector('#summary-iptv').textContent, /Needs a Phoenix box/);
    await go(page, 'guide');
    for (const id of ['#epg-standard', '#epg-setup', '#epg-own']) {
        assert.ok(page.root.querySelector(id).disabled, id);
    }
    await go(page, 'iptv');
    for (const id of ['#iptv-none', '#iptv-build', '#iptv-existing']) {
        assert.ok(page.root.querySelector(id).disabled, id);
    }
    const group = page.root.querySelector('#iptv-build').parentElement;
    const why = page.root.querySelector('#' + group.getAttribute('aria-describedby'));
    assert.match(why.textContent, /Needs a Phoenix box/);
    assert.ok(why.classList.contains('visually-hidden'));  // heard, not seen: it is also said below
    await go(page, 'pictures');
    assert.ok(!page.root.querySelector('#pictures-enhanced').disabled);  // those work in the app
    page.unmount();
});

test('skips an optional step, and takes it back', async () => {
    const skipped = {...STATUS, skipped: ['pictures'], steps: [step('box', 'ok'), step('pictures', 'skipped')]};
    const page = await open(STATUS, {'POST setup/choices': skipped});
    await go(page, 'pictures');
    page.root.querySelector('#step-pictures .skip').click();
    await settle();
    assert.deepEqual(page.calls.at(-1).body, {skipped: ['pictures']});
    assert.match(page.root.querySelector('#step-pictures').textContent, /Skipped/);
    page.root.querySelector('#step-pictures .skip').click();
    await settle();
    assert.deepEqual(page.calls.at(-1).body, {skipped: []});
    page.unmount();
});

test('saves the IPTV addresses, and says why not', async () => {
    const page = await open(STATUS, {'GET setup/iptv': {ok: false, status: 409, json: {error: 'Not yet'}},
        'POST setup/iptv/settings': {ok: false, status: 400, json: {error: 'Not an address'}}});
    page.root.querySelector('#menu-iptv').click();
    await settle();
    const field = page.root.querySelector('#relayUrl');
    field.value = 'nonsense';
    field.dispatchEvent(new Event('input'));
    page.root.querySelector('#relayForm').dispatchEvent(new Event('submit'));
    await settle();
    assert.deepEqual(page.calls.filter((call) => call.body).at(-1).body,
        {dispatcharr_url: 'http://192.0.2.10:9191', relay_url: 'nonsense'});
    assert.match(page.root.querySelector('.alert-danger').textContent, /Not an address/);
    page.unmount();
});

test('shows progress, and looks again until it is done', async (t) => {
    const scanning = {...STATUS, steps: [step('box', 'ok'), step('channels', 'todo',
        [check('todo', 'Testing channel 3 of 8', {progress: {done: 2, total: 8}})]),
        step('guide', 'todo', [check('todo', 'Building', {progress: {done: 0, total: 0}})])]};
    const replies = {};
    t.mock.timers.enable({apis: ['setTimeout']});
    const page = await open(scanning, replies);
    assert.equal(page.root.querySelector('#summary-channels .progress-bar').style.width, '25%');
    assert.ok(page.root.querySelector('#summary-guide .progress-bar-animated'));
    page.root.querySelector('#menu-channels').click();
    await tick();
    const bar = page.root.querySelector('#step-channels .progress-bar');
    assert.equal(bar.style.width, '25%');
    assert.equal(bar.textContent, '25%');
    assert.equal(page.root.querySelector('#step-channels a').getAttribute('href'), 'index.html#channels');
    replies['GET setup/status'] = STATUS;
    t.mock.timers.tick(3000);
    await settle();
    assert.equal(page.root.querySelector('.progress'), null);
    const asked = page.calls.filter((call) => call.path === 'setup/status').length;
    t.mock.timers.tick(30000);
    await settle();
    assert.equal(page.calls.filter((call) => call.path === 'setup/status').length, asked);
    page.unmount();
});

test('checks again when the box is saved, and says when the server is away', async () => {
    const page = await open();
    globalThis.fetch = async () => { throw new Error('offline'); };
    globalThis.dispatchEvent(new Event('box-saved'));
    await settle();
    assert.match(page.root.querySelector('.alert-danger').textContent, /could not be reached/);
    await page.vm.choose({skipped: []});
    assert.match(page.vm.error, /could not be reached/);
    page.unmount();
});

test('copies the report, or selects it', async () => {
    const page = await open();
    const copied = [];
    Object.defineProperty(globalThis.navigator, 'clipboard',
        {value: {writeText: async (text) => copied.push(text)}, configurable: true});
    await page.vm.copyReport();
    assert.deepEqual(copied, [STATUS.report]);
    assert.equal(page.vm.copyLabel, 'Copied');
    Object.defineProperty(globalThis.navigator, 'clipboard', {value: undefined, configurable: true});
    await page.vm.copyReport();
    assert.match(page.vm.copyLabel, /Selected/);
    page.unmount();
});

test('a change made during a check is checked again after it', async () => {
    const page = await open();
    const asked = () => page.calls.filter((call) => call.path === 'setup/status').length;
    const before = asked();
    const first = page.vm.load();
    await page.vm.load();  // as when the box is saved while a check runs
    await first;
    await settle();
    assert.equal(asked(), before + 2);
    page.unmount();
});

test('says what is chosen, and changes it', async () => {
    const existing = {...STATUS, have: {...HAVE, iptv: 'existing', epg: 'own'}};
    const page = await open(STATUS, {'POST setup/choices': existing});
    assert.match(page.root.querySelector('#summary-iptv').textContent, /IPTV channels.*Dispatcharr/s);
    const words = (name) => [...page.root.querySelectorAll(`[aria-labelledby="have-${name}"] button`)].map((b) => b.textContent);
    await go(page, 'guide');
    assert.deepEqual(words('epg'), ['Standard', 'Enhanced', 'Custom']);
    await go(page, 'pictures');
    assert.deepEqual(words('pictures'), ['Standard', 'Enhanced']);
    await go(page, 'iptv');
    assert.deepEqual(words('iptv'), ['None', 'Dispatcharr', 'Custom']);
    assert.equal(page.root.querySelector('#iptv-build').getAttribute('aria-pressed'), 'true');
    page.root.querySelector('#iptv-existing').click();
    await settle();
    assert.deepEqual(page.calls.filter((call) => call.body).at(-1).body, {iptv: 'existing'});
    assert.equal(page.root.querySelector('#iptv-existing').getAttribute('aria-pressed'), 'true');
    assert.ok(page.root.querySelector('#iptvFlow'));  // its source is to be given
    page.unmount();
});

test('asks only about the box until it is known', async () => {
    const page = await open({...STATUS, path: '', have: {...HAVE, box: ''}, steps: [step('box', 'todo')]});
    assert.deepEqual([...page.root.querySelectorAll('#menu a')].map((a) => a.id.slice(5)), ['summary', 'box']);
    await go(page, 'box');
    assert.ok(page.root.querySelector('#box-phoenix'));
    page.unmount();
});

const IPTV = {settings: {source: 'http://192.0.2.10:9191', relay: 'http://192.0.2.10:5007'},
    job: {running: false, stopping: false, total: 0, done: 0, current: '', results: []}};
const channel = (uuid, state) => ({uuid, number: '1001', name: 'Channel ' + uuid, state});

test('adds one IPTV channel to try, then the rest', async () => {
    let state = ['ready', 'ready', 'no_guide'];
    let job = IPTV.job;
    const replies = {'GET setup/iptv': {...IPTV}};
    const page = await open({...STATUS, relay_url: IPTV.settings.relay}, replies);
    Object.defineProperty(replies, 'POST setup/iptv/channels',
        {get: () => ({channels: state.map((s, i) => channel('abc'[i], s))})});
    page.root.querySelector('#menu-iptv').click();
    await settle();
    page.root.querySelector('#listChannels').click();
    await settle();
    assert.equal(page.root.querySelector('#addRest'), null);
    assert.match(page.root.querySelector('#channelList').textContent, /no listings, or a shared name/);
    job = {running: true, stopping: false, total: 1, done: 0, current: 'Channel a', results: []};
    replies['POST setup/iptv/jobs'] = job;
    replies['POST setup/iptv/stop'] = {...job, stopping: true};
    page.root.querySelector('#addOne').click();
    await settle();
    assert.deepEqual(page.calls.filter((call) => call.body).at(-1).body.uuids, ['a']);
    assert.match(page.root.querySelector('#job').textContent, /Adding Channel a/);
    page.root.querySelector('#stopJob').click();
    await settle();
    assert.match(page.root.querySelector('#job').textContent, /Stopping once those started are done/);
    state = ['added', 'ready', 'no_guide'];
    replies['GET setup/iptv'] = {...IPTV, job: {...job, running: false, done: 1,
        results: [{uuid: 'z', name: 'Dead', state: 'silent', message: 'does not play'}]}};
    await new Promise((resolve) => setTimeout(resolve, 2100));
    await settle();
    assert.match(page.root.querySelector('#job').textContent, /Finished: 1 of 1.*Dead: does not play/s);
    assert.match(page.root.querySelector('#addRest').textContent, /Add 1 channels/);
    page.unmount();
});

test('keeps the reason when a new address is refused, and what was unticked', async () => {
    const replies = {'GET setup/iptv': IPTV, 'POST setup/iptv/channels': {channels: [channel('a', 'ready'), channel('b', 'ready')]},
        'POST setup/iptv/settings': {ok: false, status: 422, json: {error: 'Dispatcharr: no channels there'}}};
    const page = await open({...STATUS, relay_url: IPTV.settings.relay}, replies);
    page.root.querySelector('#menu-iptv').click();
    await settle();
    page.root.querySelector('#listChannels').click();
    await settle();
    page.root.querySelector('#ch-b').click();
    await tick();
    page.root.querySelector('#listChannels').click();
    await settle();
    assert.equal(page.root.querySelector('#ch-b').checked, false);
    replies['GET setup/status'] = {...STATUS, relay_url: IPTV.settings.relay, dispatcharr_url: 'http://192.0.2.99:9191'};
    page.root.querySelector('#saveIptv').click();
    await settle();
    assert.match(page.root.querySelector('#step-iptv').textContent, /no channels there/);
    assert.equal(page.root.querySelector('#relayForm #dispatcharrUrl').value, 'http://192.0.2.99:9191');
    page.unmount();
});

test('starts the forms at the ports setup.sh chose', async () => {
    const page = await open({...STATUS, dispatcharr_url: '', defaults: {host: '192.0.2.10', dispatcharr_port: 9192, relay_port: 5008}},
        {'GET setup/dispatcharr': DP});
    page.root.querySelector('#menu-iptv').click();
    await settle();
    assert.equal(page.root.querySelector('#dpAddress').value, 'http://192.0.2.10:9192');
    assert.equal(page.root.querySelector('#relayUrl').value, 'http://192.0.2.10:5008');
    page.unmount();
});

test('asks for an admin login when the saved one is refused', async () => {
    const page = await open({...STATUS, relay_url: IPTV.settings.relay}, {'GET setup/iptv': IPTV,
        'POST setup/iptv/channels': {ok: false, status: 422, json: {error: 'Tvheadend refused the login.'}},
        'POST setup/iptv/settings': {ok: false, status: 502, json: {error: 'The relay does not answer'}}});
    page.root.querySelector('#menu-iptv').click();
    await settle();
    page.root.querySelector('#listChannels').click();
    await settle();
    assert.ok(page.root.querySelector('#adminLogin'));
    page.root.querySelector('#saveIptv').click();
    await settle();
    assert.match(page.root.querySelector('#step-iptv').textContent, /does not answer/);
    assert.ok(page.root.querySelector('#listChannels').disabled);
    page.unmount();
});

const DP = {connected: false, has_login: false, job: {running: false, doing: '', error: '', found: null, made: null},
    sources: [{id: 'mjh', name: 'Free channels', by: 'a volunteer', areas: ['Sydney'], checked: '2027-01-01'}]};

test('sets Dispatcharr up: a login, a source, then channels', async () => {
    const replies = {'GET setup/dispatcharr': DP, 'POST setup/dispatcharr/login': {connected: true}};
    const page = await open(STATUS, replies);
    page.root.querySelector('#menu-iptv').click();
    await settle();
    const type = async (id, value, event = 'input') => {
        const field = page.root.querySelector(id);
        field.value = value;
        field.dispatchEvent(new Event(event));
        await tick();
    };
    replies['GET setup/dispatcharr'] = {...DP, connected: true};
    await type('#dpPassword', 'made-up-passphrase');
    page.root.querySelector('#dispatcharrLogin').dispatchEvent(new Event('submit'));
    await settle();
    assert.ok(page.root.querySelector('#dpConnected'));
    await type('#dpSource', 'mjh', 'change');
    await type('#dpArea', 'Sydney', 'change');
    assert.ok(page.root.querySelector('#dpRead').disabled);  // not before it is agreed
    page.root.querySelector('#dpAgree').click();
    await tick();
    const found = {...DP.job, found: {account: 2, streams: 3, listings: 2}};
    replies['POST setup/dispatcharr/source'] = {...DP.job, running: true, doing: 'Reading the channels'};
    replies['GET setup/dispatcharr'] = {...DP, connected: true, job: found};
    page.root.querySelector('#dpRead').click();
    await settle();
    assert.deepEqual(page.calls.filter((call) => call.body).at(-1).body, {source: 'mjh', area: 'Sydney', agree: true});
    await new Promise((resolve) => setTimeout(resolve, 2100));
    await settle();
    assert.match(page.root.querySelector('#dpFound').textContent, /Found 3 channels and listings for 2/);
    replies['POST setup/dispatcharr/channels'] = {...found, made: 3};
    page.root.querySelector('#dpMake').click();
    await settle();
    assert.match(page.root.querySelector('#dpFound').textContent, /3 channels made/);
    await type('#dpSource', 'own', 'change');
    await type('#dpPlaylist', 'http://list.example.lan/list.m3u');
    replies['POST setup/dispatcharr/source'] = {ok: false, status: 409, json: {error: 'Busy'}};
    page.root.querySelector('#dpRead').click();
    await settle();
    assert.match(page.root.querySelector('#step-iptv .alert-danger').textContent, /Busy/);
    page.unmount();
});

// which of the eight IPTV steps is to be done now, and which are finished
const path = (page) => {
    const steps = [...page.root.querySelectorAll('.flow-step')];
    return {current: steps.filter((s) => s.dataset.state === 'current').map((s) => s.id.slice(-1)).join(),
        done: steps.filter((s) => s.dataset.state === 'done').map((s) => s.id.slice(-1)).join('')};
};
const FLOW = {...STATUS, dispatcharr_url: '', relay_url: '', iptv: {on_box: 0, listings: false, confirmed: false}};
const pressed = async (page, id) => {
    page.root.querySelector(id).click();
    await settle();
};

test('opens a step from the list beside the steps', async () => {
    const page = await open(FLOW, {'GET setup/dispatcharr': DP, 'GET setup/iptv': {settings: {source: '', relay: ''}, job: IPTV.job}});
    page.root.querySelector('#menu-iptv').click();
    await settle();
    assert.ok(page.root.querySelector('#iptvFlow'));
    page.unmount();
});

test('leads through IPTV one step at a time, adding the listings itself', async () => {
    const replies = {'GET setup/dispatcharr': DP, 'GET setup/iptv': {settings: {source: '', relay: ''}, job: IPTV.job}};
    const page = await open(FLOW, replies);
    await pressed(page, '#menu-iptv');
    assert.deepEqual(path(page), {current: '1', done: ''});
    assert.ok(page.root.querySelector('#iptv-step-6 button').disabled);  // a later step waits
    await pressed(page, '#noLogin');
    assert.deepEqual(path(page), {current: '5', done: '123'});

    // the relay is saved: Dispatcharr's address is known, so the listings are added, and the channels read
    const saved = {...FLOW, dispatcharr_url: IPTV.settings.source, relay_url: IPTV.settings.relay};
    replies['GET setup/status'] = saved;
    replies['POST setup/iptv/settings'] = IPTV.settings;
    replies['POST settings/guide'] = {iptv: '192.0.2.10'};
    replies['POST setup/iptv/channels'] = {channels: [channel('a', 'ready'), channel('b', 'ready')]};
    await pressed(page, '#saveIptv');
    const added = page.calls.find((call) => call.body?.action === 'iptv');
    assert.equal(added.body.url, IPTV.settings.source + '/output/epg?tvg_id_source=tvg_id');
    replies['GET setup/status'] = {...saved, iptv: {on_box: 0, listings: true, confirmed: false}};
    await pressed(page, '#again');
    assert.deepEqual(path(page), {current: '6', done: '12345'});
    const select = page.root.querySelector('#tryChannel');
    select.value = 'b';
    select.dispatchEvent(new Event('change'));
    await tick();
    replies['POST setup/iptv/jobs'] = {running: false, total: 1, done: 1, current: '', results: []};
    await pressed(page, '#addOne');
    assert.deepEqual(page.calls.filter((call) => call.body?.uuids).at(-1).body.uuids, ['b']);

    // one channel is on the box: it has to be seen to work before the rest
    replies['GET setup/status'] = {...saved, iptv: {on_box: 1, listings: true, confirmed: false}};
    await pressed(page, '#again');
    assert.deepEqual(path(page), {current: '7', done: '123456'});
    await pressed(page, '#playsNo');
    assert.match(page.root.querySelector('#trouble').textContent, /Play the same channel in Dispatcharr/);
    await pressed(page, '#noProgrammes');
    assert.match(page.root.querySelector('#trouble').textContent, /guide is rebuilt/);
    replies['POST setup/choices'] = saved;
    replies['GET setup/status'] = {...saved, iptv: {on_box: 1, listings: true, confirmed: true}};
    await pressed(page, '#playsYes');
    assert.deepEqual(page.calls.find((call) => call.body?.iptv_confirmed).body, {iptv_confirmed: true});
    assert.deepEqual(path(page), {current: '8', done: '1234567'});

    replies['GET setup/status'] = {...saved, iptv: {on_box: 2, listings: true, confirmed: true}};
    await pressed(page, '#again');
    assert.deepEqual(path(page), {current: '', done: '12345678'});
    assert.ok(page.root.querySelector('#iptvDone'));
    page.unmount();
});

test('says why the listings were not added, and can go on without them', async () => {
    const replies = {'GET setup/dispatcharr': {...DP, connected: true, channels: 3}, 'GET setup/iptv':
        {settings: {source: '', relay: ''}, job: IPTV.job},
        'POST settings/guide': {ok: false, status: 422, json: {error: 'That guide could not be read'}}};
    const page = await open({...FLOW, dispatcharr_url: IPTV.settings.source}, replies);
    await pressed(page, '#menu-iptv');
    assert.deepEqual(path(page), {current: '4', done: '123'});
    assert.match(page.root.querySelector('#listingsError').textContent, /could not be read/);
    assert.equal(page.calls.filter((call) => call.body?.action === 'iptv').length, 1);  // not over and over
    await pressed(page, '#addListings');
    assert.equal(page.calls.filter((call) => call.body?.action === 'iptv').length, 2);
    await pressed(page, '#skipListings');
    assert.equal(path(page).current, '5');
    page.unmount();
});

test('adds the listings only once Dispatcharr has finished with the channels', async () => {
    const reading = {running: true, doing: 'Reading the listings', error: '', found: {streams: 3, listings: 3}, made: null};
    for (const job of [reading, {...reading, running: false}]) {  // under way, or read and no channels made yet
        const page = await open({...FLOW, dispatcharr_url: IPTV.settings.source},
            {'GET setup/dispatcharr': {...DP, connected: true, channels: 3, job},
                'GET setup/iptv': {settings: {source: '', relay: ''}, job: IPTV.job}});
        await pressed(page, '#menu-iptv');
        assert.equal(path(page).current, '3');
        assert.equal(page.calls.filter((call) => call.body?.action === 'iptv').length, 0);
        page.unmount();
    }
});

test('marks each area in the menu, keeping the word for screen readers', async () => {
    const page = await open({...STATUS, steps: [step('box', 'ok'), step('pictures', 'todo')]});
    assert.ok(page.root.querySelector('#menu-box .bi-check-circle-fill'));
    assert.match(page.root.querySelector('#menu-box .visually-hidden').textContent, /Done/);
    assert.match(page.root.querySelector('#menu-pictures .visually-hidden').textContent, /To do/);
    page.unmount();
});

test('marks the guide done when told that the TV shows it', async () => {
    const waiting = step('guide', 'todo', [{state: 'todo', message: 'Not seen', confirm: 'guide_seen'}]);
    const page = await open({...STATUS, steps: [waiting]}, {'POST setup/choices': {...STATUS, steps: [step('guide', 'ok')]}});
    await go(page, 'guide');
    page.root.querySelector('#guideSeen').click();
    await settle();
    assert.deepEqual(page.calls.filter((call) => call.body).at(-1).body, {guide_seen: true});
    assert.ok(page.root.querySelector('#menu-guide .bi-check-circle-fill'));
    assert.equal(page.root.querySelector('#guideSeen'), null);
    page.unmount();
});

test('removes the IPTV channels only after saying how many', async () => {
    const kept = {...STATUS, have: {...HAVE, iptv: 'none'}, iptv: {on_box: 3}, steps: [step('iptv', 'todo')]};
    const replies = {'POST setup/iptv/remove': {channels: 3, kept: 1, removed: false}};
    const page = await open(kept, replies);
    const press = async (id) => {
        page.root.querySelector(id).click();
        await settle();
    };
    await go(page, 'iptv');
    await press('#removeAll');
    assert.match(page.root.querySelector('#removeAsk').textContent, /Remove 3 IPTV channels.*1 with a recording booked/s);
    await press('#removeNo');
    assert.equal(page.root.querySelector('#removeAsk'), null);
    await press('#removeAll');
    replies['POST setup/iptv/remove'] = {channels: 3, kept: 1, removed: true};
    await press('#removeYes');
    assert.deepEqual(page.calls.filter((call) => call.path === 'setup/iptv/remove').map((call) => call.body.preview),
        [true, true, false]);
    page.unmount();
});

test('asks for the box type in one place only', async () => {
    const page = await open({...STATUS, steps: [step('box', 'todo')]},
        {'GET settings': {type: 'phoenix', address: '', port: 9981, username: ''}});
    await go(page, 'box');
    assert.ok(page.root.querySelector('#step-box form'));
    assert.equal(page.root.querySelector('#typeFetch'), null);
    page.unmount();
});

test('shows the adding in the step that does it, without the list', async () => {
    const saved = {...FLOW, dispatcharr_url: IPTV.settings.source, relay_url: IPTV.settings.relay,
        iptv: {on_box: 2, listings: true, confirmed: true}};
    const job = {running: true, stopping: false, total: 5, done: 1, current: 'Channel c', results: []};
    const page = await open(saved, {'GET setup/dispatcharr': DP, 'GET setup/iptv': {settings: IPTV.settings, job},
        'POST setup/iptv/channels': {channels: [channel('a', 'added'), channel('b', 'added'), channel('c', 'ready')]}});
    await pressed(page, '#menu-iptv');
    assert.equal(path(page).current, '8');  // some are on the box, and it is not over
    assert.ok(page.root.querySelector('#iptv-step-8 #job'));
    assert.match(page.root.querySelector('#jobNote').textContent, /Setup is complete.*scanned.*four at a time.*come back/s);
    assert.equal(page.root.querySelectorAll('#job').length, 1);
    assert.equal(page.root.querySelector('#channelList'), null);
    assert.equal(page.root.querySelector('#addRest'), null);
    page.unmount();
});

test('says which step is still adding channels, and offers the box its guide back', async () => {
    const busy = step('iptv', 'ok', [{state: 'ok', message: '9 of 107', detail: 'adding', progress: {done: 9, total: 107}}]);
    const back = step('guide', 'todo', [{state: 'todo', message: 'Still set', command: 'ssh root@192.0.2.20 x', confirm: 'guide_restored'}]);
    const page = await open({...STATUS, iptv: {on_box: 9}, steps: [back, busy]}, {'POST setup/choices': {...STATUS, steps: [busy]}});
    assert.match(page.root.querySelector('#summary-iptv').textContent, /Adding channels/);
    assert.match(page.root.querySelector('#menu-iptv').textContent, /Adding channels/);
    await go(page, 'iptv');
    assert.match(page.root.querySelector('#step-iptv h2 small').textContent, /Adding channels/);
    assert.equal(page.root.querySelector('#removeAll'), null);
    await go(page, 'guide');
    assert.match(page.root.querySelector('#restoreCommand').value, /^ssh root@/);
    page.root.querySelector('#guideRestored').click();
    await settle();
    assert.deepEqual(page.calls.filter((call) => call.body).at(-1).body, {guide_restored: true});
    page.unmount();
});

test('keeps Artwork listed when they are the standard ones, with nothing to set up', async () => {
    const pictures = {...step('pictures', 'ok', [check('ok', 'Artwork is only what your TV guide provides')]), optional: true};
    const page = await open({...STATUS, have: {...STATUS.have, pictures: 'normal'}, steps: [step('box', 'ok'), pictures]});
    await go(page, 'pictures');
    const card = page.root.querySelector('#step-pictures');
    assert.match(card.textContent, /your TV guide provides/);
    assert.equal(card.querySelector('#tmdbKey, form'), null);
    assert.equal(card.querySelector('.skip'), null);
    page.unmount();
});

test('shows the guide for a Phoenix box as two steps', async () => {
    const guide = {id: 'guide', title: 'TV Guide', optional: true, state: 'todo',
        checks: [{state: 'todo', message: 'Not read yet', detail: 'not read', confirm: 'guide_seen', built: true}]};
    const page = await open({...STATUS, have: {...STATUS.have, box: 'phoenix', epg: 'setup'}, steps: [step('box', 'ok'), guide]},
        {'GET settings/guide': {available: true, can_change: true, guide: 'Area', guides: ['Area'], for_phoenix: true,
            chosen: false, address: 'http://192.0.2.10:5006', phoenix_command: 'ssh root@192.0.2.20 x'}});
    await go(page, 'guide');
    const state = (number) => page.root.querySelector('#guide-step-' + number).dataset.state;
    assert.deepEqual([state(1), state(2)], ['done', 'current']);
    assert.match(page.root.querySelector('#guide-step-1').textContent, /Choose the guide for your area/);
    assert.ok(page.root.querySelector('#guide-step-2 #command'));
    page.unmount();
});

test('does not offer IPTV with the standard guide, and says why', async () => {
    const page = await open({...STATUS, have: {...STATUS.have, box: 'phoenix', epg: 'standard', iptv: 'none'}, steps: [step('box', 'ok')]});
    await go(page, 'guide');
    assert.ok(!page.root.querySelector('#epg-standard').disabled);
    await go(page, 'iptv');
    assert.ok(!page.root.querySelector('#iptv-none').disabled);
    assert.ok(page.root.querySelector('#iptv-build').disabled);
    assert.ok(page.root.querySelector('#iptv-existing').disabled);
    assert.match(page.root.querySelector('#needs-iptv').textContent, /IPTV needs an Enhanced or Custom TV guide/);
    page.unmount();
});

const OWN = {settings: {source: '', relay: '', playlist: '', guide: '', streams: 8}, job: IPTV.job};

test('takes an IPTV source of the user\'s own, then the same steps', async () => {
    const status = {...FLOW, have: {...HAVE, iptv: 'existing'}};
    const replies = {'GET setup/iptv': OWN, 'POST setup/iptv/playlist': {channels: 400, listed: 390, listings_error: 'No luck'}};
    const page = await open({...status, iptv: {on_box: 99, listings: true, confirmed: true}}, replies);
    page.root.querySelector('#menu-iptv').click();
    await settle();
    const text = () => page.root.querySelector('#iptvFlow').textContent;
    assert.match(text(), /1\. Your IPTV source/);
    assert.match(text(), /3\. Add one channel/);
    assert.equal(page.root.querySelector('#iptvDone'), null);  // channels on the box already are not this source's
    assert.equal(page.root.querySelector('#dispatcharrUrl'), null);  // no Dispatcharr, and nothing to add sources to
    assert.equal(page.root.querySelector('#relayForm'), null);
    for (const [id, value] of [['#playlist', 'http://tv.example.lan'], ['#xtreamUser', 'u'], ['#xtreamPassword', 'p']]) {
        const field = page.root.querySelector(id);
        field.value = value;
        field.dispatchEvent(new Event('input'));
    }
    const many = Array.from({length: 400}, (_, i) => ({...channel('c' + i, 'ready'), name: 'Channel ' + i, group: i < 3 ? 'News' : ''}));
    replies['GET setup/iptv'] = {...OWN, settings: {source: '', relay: IPTV.settings.relay, playlist: 'tv.example.lan', guide: 'tv.example.lan', streams: 2}};
    replies['POST setup/iptv/channels'] = {channels: many};
    replies['GET setup/status'] = {...status, relay_url: IPTV.settings.relay, iptv: {on_box: 0, listings: true, confirmed: false}};
    page.root.querySelector('#playlistForm').dispatchEvent(new Event('submit'));
    await settle();
    await settle();
    const sent = page.calls.find((call) => call.path === 'setup/iptv/playlist').body;
    assert.deepEqual([sent.playlist, sent.user, sent.streams], ['http://tv.example.lan', 'u', 2]);
    assert.equal(page.root.querySelector('#xtreamPassword').value, '');  // not left on the page
    assert.match(text(), /Found 400 channels, 390 with listings/);
    assert.match(text(), /listings were not added: No luck/);
    assert.match(page.root.querySelector('#savedSource').textContent, /tv\.example\.lan/);
    const search = page.root.querySelector('#findOne');
    search.value = 'news';
    search.dispatchEvent(new Event('input'));
    await settle();
    assert.equal(page.root.querySelectorAll('#tryChannel option').length, 4);  // "choose one", and the three
    page.unmount();
});

test('a source with no listings asks only whether it plays, and says it is video only', async () => {
    const status = {...FLOW, have: {...HAVE, iptv: 'existing'}, relay_url: IPTV.settings.relay,
        iptv: {on_box: 1, listings: false, no_listings: true, confirmed: false}};
    const replies = {'GET setup/iptv': {settings: {playlist: 'tv.example.lan', guide: '', relay: IPTV.settings.relay}, job: IPTV.job},
        'POST setup/iptv/channels': {channels: [channel('a', 'added'), channel('b', 'ready')]}};
    const page = await open(status, replies);
    await pressed(page, '#menu-iptv');
    assert.ok(page.root.querySelector('#videoOnly'));
    assert.equal(path(page).current, '7');
    assert.equal(page.root.querySelector('#playsYes').textContent.trim(), 'It plays');
    assert.equal(page.root.querySelector('#noProgrammes'), null);
    page.unmount();
});

test('remembers carrying on without listings, and which channel profile to take', async () => {
    const replies = {'GET setup/dispatcharr': {...DP, connected: true, channels: 3},
        'GET setup/iptv': {settings: {source: '', relay: ''}, job: IPTV.job},
        'POST settings/guide': {ok: false, status: 422, json: {error: 'Not read'}}, 'POST setup/choices': FLOW};
    const page = await open({...FLOW, dispatcharr_url: IPTV.settings.source, profile: 'My TV'}, replies);
    await pressed(page, '#menu-iptv');
    const asked = page.calls.find((call) => call.body?.action === 'iptv').body.url;
    assert.equal(asked, IPTV.settings.source + '/output/epg/My%20TV?tvg_id_source=tvg_id');
    const profile = page.root.querySelector('#profile');
    profile.value = ' News ';
    profile.dispatchEvent(new Event('input'));
    await tick();
    page.root.querySelector('#profileForm').dispatchEvent(new Event('submit'));
    await settle();
    await pressed(page, '#skipListings');
    const chosen = page.calls.filter((call) => call.path === 'setup/choices').map((call) => call.body);
    assert.deepEqual(chosen, [{profile: 'News'}, {iptv_no_listings: true}]);
    page.unmount();
});

test('checks the box once with an admin login, and does not keep the password in the form', async () => {
    const blocked = step('iptv', 'todo', [check('todo', 'Cannot be checked', {confirm: 'verify'})]);
    const replies = {'POST setup/iptv/verify': {ok: false, status: 422, json: {error: 'That login cannot'}}};
    const page = await open({...STATUS, steps: [blocked]}, replies);
    await go(page, 'iptv');
    const type = async (id, value) => {
        const field = page.root.querySelector(id);
        field.value = value;
        field.dispatchEvent(new Event('input'));
        await tick();
    };
    const send = async () => {
        page.root.querySelector('#verifyForm').dispatchEvent(new Event('submit'));
        await settle();
    };
    await type('#verifyUser', 'viewer');
    await type('#verifyPassword', 'made-up');
    await send();
    assert.match(page.root.textContent, /That login cannot/);
    assert.equal(page.root.querySelector('#verifyPassword').value, '');
    replies['POST setup/iptv/verify'] = {...STATUS, steps: [step('iptv', 'ok')]};
    await type('#verifyPassword', 'made-up');
    await send();
    assert.deepEqual(page.calls.at(-1).body, {user: 'viewer', password: 'made-up'});
    assert.equal(page.root.querySelector('#verifyForm'), null);
    page.unmount();
});

test('follows the progress of work that a changed choice starts', async (t) => {
    const busy = step('guide', 'todo', [check('todo', 'Building', {progress: {done: 1, total: 2}})]);
    const page = await open(STATUS, {'POST setup/choices': {...STATUS, steps: [busy]}});
    await go(page, 'guide');
    t.mock.timers.enable({apis: ['setTimeout']});
    page.root.querySelector('#epg-own').click();
    await settle();
    const looks = () => page.calls.filter((call) => call.path === 'setup/status').length;
    const before = looks();
    t.mock.timers.tick(3000);
    await settle();
    assert.ok(looks() > before);
    page.unmount();
});

test('notes what is on the box with the admin login given, for when the page is opened again', async () => {
    const replies = {'GET setup/iptv': {settings: {source: IPTV.settings.source, relay: IPTV.settings.relay}, job: IPTV.job},
        'POST setup/iptv/channels': {ok: false, status: 422, json: {error: 'Tvheadend refused the login.'}},
        'POST setup/iptv/verify': STATUS};
    const status = {...FLOW, dispatcharr_url: IPTV.settings.source, relay_url: IPTV.settings.relay,
        iptv: {on_box: 1, listings: true, confirmed: false}};
    replies['GET setup/dispatcharr'] = DP;
    const page = await open(status, replies);
    await pressed(page, '#menu-iptv');
    const type = async (css, value) => {
        const field = page.root.querySelector(css);
        field.value = value;
        field.dispatchEvent(new Event('input'));
        await tick();
    };
    await type('#adminLogin input[placeholder="Tvheadend admin user"]', 'admin');
    await type('#adminLogin input[type="password"]', 'made-up');
    assert.equal(page.calls.filter((call) => call.path === 'setup/iptv/verify').length, 0);
    replies['POST setup/iptv/channels'] = {channels: [channel('a', 'added'), channel('b', 'ready')]};
    Object.assign(page.calls, []);
    await pressed(page, '#listChannels');
    assert.deepEqual(page.calls.find((call) => call.path === 'setup/iptv/verify').body, {user: 'admin', password: 'made-up'});
    page.unmount();
});

test('says on the closed card that the IPTV channels are video only', async () => {
    const iptv = step('iptv', 'ok', [check('ok', '6 IPTV channels are on your box', {count: 6}),
        check('ok', 'Video only: you gave no programme listings', {note: true})]);
    const page = await open({...STATUS, steps: [iptv]});
    assert.match(page.root.querySelector('#summary-iptv').textContent, /6 IPTV channels.*Video only/s);
    page.unmount();
});

test("offers no guide to choose for the box's own guide", async () => {
    const own = step('guide', 'todo', [check('todo', 'Still set', {command: 'ssh root@192.0.2.20 x', confirm: 'guide_restored'})]);
    const page = await open({...STATUS, have: {...HAVE, epg: 'standard', iptv: 'none'}, steps: [own]});
    await go(page, 'guide');
    assert.equal(page.root.querySelector('#step-guide form'), null);
    assert.ok(page.root.querySelector('#restoreCommand'));
    page.unmount();
});

test('asks for an admin login inside the step that needs it, without calling it a fault', async () => {
    const status = {...FLOW, dispatcharr_url: IPTV.settings.source, relay_url: IPTV.settings.relay,
        iptv: {on_box: 2, listings: true, confirmed: true}};
    const replies = {'GET setup/dispatcharr': DP, 'GET setup/iptv': {settings: {source: IPTV.settings.source,
        relay: IPTV.settings.relay}, job: IPTV.job},
        'POST setup/iptv/channels': {ok: false, status: 422, json: {error: 'Tvheadend refused the login.'}}};
    const page = await open({...status, iptv: {on_box: 1, listings: true, confirmed: true}}, replies);
    await pressed(page, '#menu-iptv');
    assert.equal(path(page).current, '8');
    assert.ok(page.root.querySelector('#iptv-step-8 #adminLogin'));
    assert.equal(page.root.querySelectorAll('#adminLogin').length, 1);
    assert.equal(page.root.querySelector('#step-iptv .alert-danger'), null);
    replies['POST setup/iptv/channels'] = {channels: [channel('b', 'ready')]};
    await pressed(page, '#listRest');
    assert.equal(page.root.querySelector('#listRest'), null);
    page.unmount();
});

const SAVED = {...FLOW, dispatcharr_url: IPTV.settings.source, relay_url: IPTV.settings.relay,
    iptv: {on_box: 1, listings: true, confirmed: true}};
const savedAs = (job) => ({settings: {source: IPTV.settings.source, relay: IPTV.settings.relay}, job});

test('keeps the admin login given while another area is looked at', async () => {
    const page = await open(SAVED, {'GET setup/dispatcharr': DP, 'GET setup/iptv': savedAs(IPTV.job),
        'POST setup/iptv/channels': {ok: false, status: 422, json: {error: 'Tvheadend refused the login.'}}});
    await pressed(page, '#menu-iptv');
    const field = () => page.root.querySelector('#adminLogin input[type="password"]');
    field().value = 'made-up';
    field().dispatchEvent(new Event('input'));
    await tick();
    await go(page, 'summary');
    await go(page, 'iptv');
    assert.equal(field().value, 'made-up');
    page.unmount();
});

test('asks nothing more of the relay once the IPTV area is left', async (t) => {
    t.mock.timers.enable({apis: ['setTimeout']});
    const replies = {'GET setup/dispatcharr': DP, 'GET setup/iptv': savedAs({...IPTV.job, running: true, total: 3, done: 1})};
    const page = await open(SAVED, replies);
    const settled = async () => {
        for (let turn = 0; turn < 20; turn++) {
            await tick();
        }
    };
    page.root.querySelector('#menu-iptv').click();
    await settled();
    const asked = () => page.calls.filter((call) => call.path === 'setup/iptv').length;
    t.mock.timers.tick(2000);  // a poll is on its way as the area is left
    const before = asked();
    page.root.querySelector('#menu-summary').click();
    await settled();
    t.mock.timers.tick(10000);
    await settled();
    assert.equal(asked(), before);
    page.unmount();
});

test("keeps the TV guide ticked when the box's own guide leaves nothing to set up", async () => {
    const page = await open({...STATUS, have: {...HAVE, epg: 'standard', iptv: 'none'}, steps: [step('box', 'ok')]});
    for (const where of ['#menu-guide', '#summary-guide']) {
        assert.ok(page.root.querySelector(where + ' .bi-check-circle-fill'), where);
    }
    await go(page, 'guide');
    assert.ok(page.root.querySelector('#step-guide h2 .bi-check-circle-fill'));
    page.unmount();
});

test('says what the chosen guide and IPTV options mean', async () => {
    const page = await open({...STATUS, have: {...HAVE, epg: 'setup', iptv: 'existing'}, steps: [step('box', 'ok')]});
    await go(page, 'guide');
    assert.match(page.root.querySelector('#step-guide .about').textContent, /A guide for your area/);
    await go(page, 'iptv');
    assert.match(page.root.querySelector('#step-iptv .about').textContent, /your own playlist or Xtream login/);
    page.unmount();
});
