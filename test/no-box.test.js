import { test } from 'node:test';
import assert from 'node:assert/strict';
import { setupBrowser } from './helpers.js';

setupBrowser();
const { default: noBox } = await import('../www/js/no-box.js');

function show(status, reload) {
    const panel = document.createElement('div');
    noBox(panel, status, reload);
    return panel;
}

test('a new user is welcomed, not warned', () => {
    const panel = show({error: 'MISSING_CONFIGURATION'});
    assert.match(panel.textContent, /Welcome/);
    assert.doesNotMatch(panel.textContent, /MISSING/);
    assert.equal(panel.querySelector('a.btn').getAttribute('href'), 'settings.html');
    assert.ok(!panel.classList.contains('alert'));
});

test('says what went wrong, in words', () => {
    assert.match(show({error: 'TIMEOUT', message: 'Fetch did not answer in time (TIMEOUT)'}).textContent, /in time.*Open Settings/);
    assert.match(show({error: 'OTHER'}).textContent, /not available \(OTHER\)/);
});

test('opens by itself once the box has been changed', (t) => {
    t.mock.timers.enable({apis: ['setTimeout']});
    let reloads = 0;
    assert.match(show({error: 'SWITCHING'}, () => reloads++).textContent, /being changed/);
    t.mock.timers.tick(3000);
    assert.equal(reloads, 1);
});
