// Following the server's messages (/messages?after=<sequence>) between full reloads of the page's data.
//
// Each message has a sequence number one more than the one before it. When the next one is not, something was missed
// (more messages than the server keeps, or the server restarted and its numbering began again at 1), so everything is
// reloaded instead. So it is when polling works again after failing, and when the tab is shown again (a hidden tab's
// timers are slowed down).
import myRecordingMessages from "./recording-messages.js";

const recordingMessages = myRecordingMessages();

export default function messageFeed() {
    return {createFeed, handleMessage};
}

/**
 * A feed that calls processMessage(msg) for each new message, in order, or reload() when some may have been missed.
 * request(path, params) is utils.request. Call poll() every second, and refresh() when the tab is shown again.
 */
function createFeed({request, processMessage, reload, log = console.log}) {
    let last = null;  // the sequence of the last message taken; null until the first poll has said where things are
    let stale = false;  // set when messages may have been missed: the next poll that works reloads everything
    let busy = false;

    async function fetchMessages(params) {
        const response = await request('messages', params);
        if (!response.ok) {
            throw new Error('messages did not load: ' + response.status);
        }
        const list = await response.json();
        return Array.isArray(list) ? list : [];
    }

    const newest = (list) => Math.max(0, ...list.map((msg) => Number(msg.sequence) || 0));

    async function poll() {
        if (busy) {
            return;  // the last poll is still waiting: asking again would take the same messages twice
        }
        busy = true;
        try {
            await take();
        } finally {
            busy = false;
        }
    }

    async function take() {
        const restart = last === null || stale;
        let list;
        try {
            // after a gap or a failure the numbering may have begun again, so it is asked from the start
            list = await fetchMessages(restart ? {} : {after: last});
        } catch (err) {
            stale = true;  // the server is unreachable for the moment: try again on the next tick
            log(err);
            return;
        }
        if (restart) {
            last = newest(list);
            if (stale) {
                reload();  // the first poll needs none: the page loads everything as it opens
            }
            stale = false;
            return;
        }
        for (const msg of list) {
            const sequence = Number(msg.sequence);
            if (sequence !== last + 1) {
                last = newest(list);
                reload();
                return;
            }
            last = sequence;
            processMessage(msg);
        }
    }

    function refresh() {
        if (last !== null) {
            stale = true;
        }
    }

    return {poll, refresh, get last() { return last; }};
}

/**
 * Updates the page from one message. setData(path, params) reloads one kind of data, reloadAll() all of it.
 * After a reconnect, pyfetchtv reports what changed while away as the usual RECORDING, RECORDINGS and SERIES
 * messages, followed by BOX_FOUND (group BOX).
 */
function handleMessage(msg, {store, setData, reloadAll}) {
    const state = store.state;
    if (msg.group === 'BOX') {
        reloadAll();
        return;
    }
    const box = store.getBox(msg.terminal_id);
    if (!box) {
        return;
    }
    box.lastReceived = new Date();
    switch (msg.group) {
        case 'STATE':
            box.state = msg.message;
            if ('reachable' in (msg.message || {})) {
                box.reachable = msg.message.reachable;  // a Phoenix box says when it stops answering
            }
            setData('current_program', {'box_id': box.terminal_id});
            break;
        case 'FUTURE_RECORDINGS':
            state.activeRecordings = msg.message;
            break;
        case 'SERIES':
            setData('series_recordings');
            break;
        case 'RECORDINGS':
        case 'RECORDING':
            recordingMessages.applyRecordingMessage(state.recordings, msg);
            setData('active_recordings');
            break;
    }
}
