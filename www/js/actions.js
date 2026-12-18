// Feedback for everything the user does: a button shows that its request is running, a toast says how it went,
// and an item can show that the box has still to confirm the change (the box reports changes a few seconds later).
import myUtils from "./utils.js";

const { reactive, watch } = Vue;
const utils = myUtils();

export default function actions() {
    return {ui, toast, dismiss, act, waitFor, isBusy, isPending, reset, TOAST_MSEC, CONFIRM_MSEC};
}

const TOAST_MSEC = 4000;
const ERROR_TOAST_MSEC = 8000;
// How long to wait for the box to report a change before saying it has not yet
const CONFIRM_MSEC = 20000;

// busy: key -> true while its request runs; pending: key -> label while the box has still to confirm it
const ui = reactive({busy: {}, pending: {}, toasts: []});
let nextToast = 1;
// Every timer still to run, so reset() can stop them
const timers = new Set();

function later(fn, msec) {
    const timer = setTimeout(() => {
        timers.delete(timer);
        fn();
    }, msec);
    timers.add(timer);
    return timer;
}

function cancel(timer) {
    clearTimeout(timer);
    timers.delete(timer);
}

/** Forgets every toast, busy button and wait (when the page is torn down, and between tests) */
function reset() {
    for (const timer of timers) {
        clearTimeout(timer);
    }
    timers.clear();
    ui.toasts.splice(0);
    for (const map of [ui.busy, ui.pending]) {
        for (const key of Object.keys(map)) {
            delete map[key];
        }
    }
}

/** kind: success, danger, warning or info */
function toast(message, kind = 'success', msec = kind === 'danger' ? ERROR_TOAST_MSEC : TOAST_MSEC) {
    const id = nextToast++;
    ui.toasts.push({id, message, kind});
    if (msec > 0) {
        later(() => dismiss(id), msec);
    }
    return id;
}

function dismiss(id) {
    const index = ui.toasts.findIndex((t) => t.id === id);
    if (index !== -1) {
        ui.toasts.splice(index, 1);
    }
}

function isBusy(key) {
    return !!ui.busy[key];
}

function isPending(key) {
    return ui.pending[key] || '';
}

async function errorOf(response) {
    try {
        const body = await response.json();
        return body?.error || '';
    } catch (err) {
        console.log('The error had no details: ' + err);
        return '';
    }
}

/**
 * Sends a request for a button. While it runs, `isBusy(key)` is true (and a second press is ignored).
 * Shows `success` when it works, and `failure` with the server's reason when it does not. Returns whether it worked.
 */
async function act(key, path, params, {success = '', failure = 'That did not work', request = utils.request} = {}) {
    if (ui.busy[key]) {
        return false;
    }
    ui.busy[key] = true;
    try {
        const response = await request(path, params);
        if (!response.ok) {
            const reason = await errorOf(response);
            toast(failure + (reason ? ': ' + reason : ''), 'danger');
            return false;
        }
        if (success) {
            toast(success);
        }
        return true;
    } catch (err) {
        toast(failure + ': the server could not be reached', 'danger');
        console.log(err);
        return false;
    } finally {
        delete ui.busy[key];
    }
}

/**
 * Shows `label` on an item (isPending(key)) until `done()` becomes true, as the box reports the change.
 * If it does not within `msec`, says so. Resolves to whether the box confirmed it.
 */
function waitFor(key, label, done, {msec = CONFIRM_MSEC, late = 'The box has not confirmed it yet'} = {}) {
    ui.pending[key] = label;
    return new Promise((resolve) => {
        let stop = null;
        let finished = false;
        const finish = (confirmed) => {
            if (finished) {
                return;
            }
            finished = true;
            cancel(timer);
            stop?.();
            delete ui.pending[key];
            if (!confirmed) {
                toast(late, 'warning');
            }
            resolve(confirmed);
        };
        const timer = later(() => finish(false), msec);
        stop = watch(done, (value) => { if (value) finish(true) }, {immediate: true, flush: 'sync'});
        if (finished) {
            stop();  // it was already done: the watch ran before it could be stopped
        }
    });
}
