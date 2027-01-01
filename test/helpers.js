// Gives the browser code what it expects: a DOM, the Vue and bootstrap globals and fetch.
import { JSDOM } from 'jsdom';
import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import vm from 'node:vm';
import { ACTIONS } from '../www/js/api.js';

export const modal = { shown: 0, show() { modal.shown++; }, hide() {} };
export const tabs = { shown: [] };

export function setupBrowser() {
    const dom = new JSDOM('<!doctype html><html><body><div id="app"></div></body></html>',
        { url: 'http://192.168.1.10:5002/index.html', pretendToBeVisual: true });
    const { window } = dom;
    globalThis.window = window;
    globalThis.document = window.document;
    for (const name of ['Node', 'Element', 'HTMLElement', 'Event', 'MouseEvent', 'SVGElement',
        'Document', 'ShadowRoot']) {
        globalThis[name] = window[name];
    }
    Object.defineProperty(globalThis, 'navigator', { value: window.navigator, configurable: true });
    // In a browser these belong to globalThis (the window)
    for (const name of ['innerWidth', 'innerHeight', 'localStorage', 'location', 'history']) {
        Object.defineProperty(globalThis, name, { get: () => window[name], configurable: true });
    }
    for (const name of ['addEventListener', 'removeEventListener', 'dispatchEvent']) {
        globalThis[name] = window[name].bind(window);
    }
    // jsdom does not implement media playback
    window.HTMLMediaElement.prototype.play = function () { this.__played = true; return Promise.resolve(); };
    window.HTMLMediaElement.prototype.load = function () { this.__loaded = true; };
    // nor the video's picture-in-picture switch, which browsers reflect in an attribute
    Object.defineProperty(window.HTMLVideoElement.prototype, 'disablePictureInPicture', {
        configurable: true,
        get() { return this.hasAttribute('disablepictureinpicture'); },
        set(value) { this.toggleAttribute('disablepictureinpicture', !!value); },
    });
    // The page loads these as plain scripts. Running the file defines the global `Vue`.
    const vue = fileURLToPath(new URL('../www/js/ext/vue.global.prod.js', import.meta.url));
    vm.runInThisContext(readFileSync(vue, 'utf8'));
    globalThis.bootstrap = {
        Modal: { getOrCreateInstance: () => modal, getInstance: () => modal },
        Tab: { getOrCreateInstance: (button) => ({ show() { tabs.shown.push(button.id); } }) },
    };
    return dom;
}

/** Replaces fetch. `handler(path, params)` returns {ok, status, json} or a plain object (200). */
const asText = (values) => Object.fromEntries(Object.entries(values).map(([key, value]) => [key, String(value)]));

/** Which change of api.js a request is, with what its address holds, or null: tests name it, not its address */
function actionAt(method, address) {
    for (const [name, [itsMethod, template]] of Object.entries(ACTIONS)) {
        const keys = [...template.matchAll(/{(\w+)}/g)].map((found) => found[1]);
        const found = method === itsMethod && address.match('^' + template.replace(/{\w+}/g, '([^/]+)') + '$');
        if (found) {
            return { name, params: Object.fromEntries(keys.map((key, i) => [key, decodeURIComponent(found[i + 1])])) };
        }
    }
    return null;
}

export function stubFetch(handler) {
    const calls = [];
    globalThis.fetch = async (url, options = {}) => {
        const [address, query = ''] = String(url).split('?');
        let path = address;
        let params = Object.fromEntries(new URLSearchParams(query));
        const action = actionAt(options.method, address);
        if (action) {
            path = action.name;
            params = { ...action.params, ...asText(JSON.parse(options.body || '{}')), ...params };
        }
        calls.push(options.body && !action ? { path, params, body: JSON.parse(options.body) } : { path, params });
        const reply = await handler(path, params, options);
        const ok = reply && reply.ok !== undefined ? reply.ok : true;
        const body = reply && reply.ok !== undefined ? reply.json : reply;
        return { ok, status: reply?.status ?? (ok ? 200 : 500), statusText: '', json: async () => body };
    };
    return calls;
}

export function mount(component, props = {}) {
    const root = document.createElement('div');
    document.body.appendChild(root);
    const app = Vue.createApp(component, props);
    const vm = app.mount(root);
    return { app, vm, root, unmount() { app.unmount(); root.remove(); } };
}

export const tick = () => Vue.nextTick();
