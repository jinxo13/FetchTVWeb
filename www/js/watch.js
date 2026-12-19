import myStore from "./store.js";
import myUtils from "./utils.js";

export default ()=>({
    streamUrl,
    seekUrl,
    seekTo,
    streamInfo,
    findLiveRecording,
    showPlayer,
    closePlayer,
    watchRecording,
    watchLive,
    watchProgram,
    findProgramRecording,
    idle,
    latestMessageTime,
    recordingFailed,
    LIVE_POLL_COUNT,
    LIVE_POLL_MSEC
})

const store = myStore();
const state = store.state;
const utils = myUtils();

// How long to wait for the box to start recording the current program
const LIVE_POLL_COUNT = 15;
const LIVE_POLL_MSEC = 2000;

function streamUrl(terminalId, recordingId) {
    return 'stream?' + new URLSearchParams({terminal_id: terminalId, recording_id: recordingId});
}

/** The stream of a recording from `seconds` into it */
function seekUrl(url, seconds) {
    return seconds > 0 ? url + '&' + new URLSearchParams({start: Math.round(seconds * 10) / 10}) : url;
}

/**
 * How to play a recording: {url, duration, seekable}. The link carries a token so that a cast device,
 * which fetches the video without this browser's login, can play it too. Null if the server cannot say.
 */
async function streamInfo(request, terminalId, recordingId) {
    try {
        const response = await request('stream_info', {terminal_id: terminalId, recording_id: recordingId});
        return response.ok ? await response.json() : null;
    } catch (err) {
        console.log('Could not get the details of the recording: ' + err);
        return null;
    }
}

/**
 * Play from another point. The browser cannot seek in a stream that is being converted as it plays,
 * so the server starts a new one from that time, and the player counts from `offset`.
 */
function seekTo(seconds) {
    const seek = state.player.seek;
    if (!seek) {
        return;
    }
    const target = Math.max(0, Math.min(Number(seconds) || 0, seek.duration - 1));
    seek.offset = target;
    state.player.src = seekUrl(seek.url, target);
}

/**
 * The recording in progress on a channel: the latest one that has started and not yet ended.
 */
function findLiveRecording(recordings, terminalId, channelId, now) {
    const live = (recordings || []).filter(function (rec) {
        return rec.terminal_id === terminalId && String(rec.channel_id) === String(channelId) &&
            rec.record_start <= now && now <= rec.record_end
    });
    live.sort(function (a, b) { return b.record_start - a.record_start });
    return live.length > 0 ? live[0] : null;
}

// Identifies the current use of the player, so that a live lookup that finishes after the player
// was closed (or reopened for something else) does not start playing
let playerSession = 0;

function showPlayer(title, src, options = {}) {
    cleanUpRecording()
    playerSession++;
    state.player.title = title;
    state.player.src = src;
    state.player.live = !!options.live;
    state.player.cleanup = null;
    state.player.keep = false;
    state.player.seek = null;
    state.player.status = options.status || '';
    state.player.error = options.error || '';
    state.player.open = true;
}

/**
 * Live TV records the program in order to play it. When the player closes, a recording that was
 * started for it is cancelled (which stops and deletes it), unless the user chose to keep it.
 */
function cleanUpRecording(request = utils.request) {
    const cleanup = state.player.cleanup;
    state.player.cleanup = null;
    if (!cleanup || state.player.keep) {
        return;
    }
    removeRecording(request, cleanup.terminal_id, cleanup.program_id, cleanup.recording_id);
}

function closePlayer(request) {
    cleanUpRecording(request);
    playerSession++;
    // Dropping the source closes the connection, which stops the server's ffmpeg
    state.player.src = '';
    state.player.seek = null;
    state.player.status = '';
    state.player.error = '';
    state.player.open = false;
}

async function watchRecording(recording, deps = {}) {
    const request = deps.request || utils.request;
    const title = recording.name + (recording.episode_title ? ' - ' + recording.episode_title : '');
    showPlayer(title, '', {status: 'Opening the recording...'});
    const session = playerSession;
    const info = await streamInfo(request, recording.terminal_id, recording.id);
    if (session !== playerSession) {
        return;
    }
    state.player.status = '';
    const url = info?.url || streamUrl(recording.terminal_id, recording.id);
    state.player.seek = info?.seekable && info.duration > 0 ? {url, duration: info.duration, offset: 0} : null;
    state.player.src = url;
}

async function errorOf(response) {
    try {
        return (await response.json()).error || ('Server returned ' + response.status);
    } catch (err) {
        return 'Server returned ' + response.status;
    }
}

// Clean-up that carries on after the player has gone, so that tests can wait for it
const background = new Set();

function track(promise) {
    background.add(promise);
    promise.finally(function () { background.delete(promise) });
    return promise;
}

function idle() {
    return Promise.all(background);
}

/**
 * Stop a recording and delete it. Both are needed: cancelling stops it but leaves what was
 * recorded in Stored. Cancelling a recording that has already finished does no harm.
 */
function removeRecording(request, terminalId, programId, recordingId) {
    return track((async function () {
        try {
            await request('cancel_recording', {terminal_id: terminalId, program_id: programId});
        } catch (err) {
            console.log('Could not stop the live recording: ' + err);
        }
        try {
            await request('delete_recording', {terminal_id: terminalId, recording_id: recordingId});
        } catch (err) {
            console.log('Could not delete the live recording: ' + err);
        }
    })());
}

/**
 * The player was closed after the box was told to record, but before the recording showed up.
 * Look for it for a while and cancel it, so closing the player does not leave a recording behind.
 * `find(recordings, now)` picks the recording that was asked for from the box's list.
 */
function cancelLater(request, terminalId, find, deps) {
    return track(cancelLaterNow(request, terminalId, find, deps));
}

async function cancelLaterNow(request, terminalId, find, deps) {
    const sleep = deps.sleep || utils.sleep;
    const now = deps.now || (() => Date.now());
    for (let i = 0; i < LIVE_POLL_COUNT; i++) {
        await sleep(LIVE_POLL_MSEC);
        let recording = null;
        try {
            recording = find(await fetchActiveRecordings(request, terminalId), now());
        } catch (err) {
            return;
        }
        if (recording) {
            await removeRecording(request, terminalId, recording.program_id, recording.id);
            return;
        }
    }
}

async function fetchMessages(request, since) {
    try {
        const response = await request('messages', {time: since});
        const list = response.ok ? await response.json() : [];
        return Array.isArray(list) ? list : [];
    } catch (err) {
        return [];
    }
}

/** The time of the newest message the server has, so later messages can be told apart */
async function latestMessageTime(request) {
    const times = (await fetchMessages(request, 0)).map(function (msg) { return Number(msg.time) || 0 });
    return Math.max(0, ...times);
}

/** True if the box reported, after `since`, that it could not start a recording */
async function recordingFailed(request, terminalId, since) {
    const messages = await fetchMessages(request, since);
    return messages.some(function (msg) {
        return msg.command === 'RECORD_PROGRAM_FAILURE' && msg.terminal_id === terminalId && Number(msg.time) > since
    });
}

async function fetchActiveRecordings(request, terminalId) {
    const response = await request('active_recordings', {terminal_id: terminalId});
    return response.ok ? await response.json() : [];
}

/**
 * Live TV: the box cannot stream what it is showing, so record the current program and play the
 * recording while it is being made. An existing recording of the program is used if there is one.
 */
async function watchLive(box, deps = {}) {
    const channelId = box.state.channel_id;
    const title = box.current_program.title || 'Live TV';
    if (!channelId) {
        showPlayer(title, '', {error: 'The box is not showing a channel.'});
        return false;
    }
    return recordAndPlay({
        terminalId: box.terminal_id,
        title,
        find: (recordings, now) => findLiveRecording(recordings, box.terminal_id, channelId, now),
        // the Record key records what the TV shows, without changing the channel
        record: (request) => request('send_remote_key', {terminal_id: box.terminal_id, remote_key: 'Record'})
    }, deps);
}

/**
 * The recording of a guide programme that is on now: the booking of that programme once it has started, or
 * failing that whatever is being recorded on its channel now (the same broadcast).
 */
function findProgramRecording(recordings, terminalId, programId, channelId, now) {
    const booked = (recordings || []).find(function (rec) {
        return rec.terminal_id === terminalId && Number(rec.program_id) === Number(programId) &&
            rec.record_start <= now && now <= rec.record_end
    });
    return booked || findLiveRecording(recordings, terminalId, channelId, now);
}

/**
 * Watch a programme from the guide that is on now, on any channel: book it (on the box's best id for the
 * channel, as Record does) and play the recording as it grows. The TV's channel is not changed. A recording
 * that was already being made is used as it is, and left alone afterwards.
 * `option` is a channel the programme can be recorded on: {epgChannelId, programId, channel} (see booking.js).
 */
async function watchProgram(program, option, deps = {}) {
    const box = deps.box || Object.values(state.boxes)[0];
    const title = program.title + (program.episode_title ? ' - ' + program.episode_title : '');
    if (!box) {
        showPlayer(title, '', {error: 'No Fetch box was found.'});
        return false;
    }
    const channelId = option.channel?.id;
    return recordAndPlay({
        terminalId: box.terminal_id,
        title,
        find: (recordings, now) => findProgramRecording(recordings, box.terminal_id, option.programId, channelId, now),
        record: (request) => request('record_program', {epg_program_id: program.epg_program_id,
            program_id: option.programId, epg_channel_id: option.epgChannelId})
    }, deps);
}

/**
 * Play a recording in progress, starting one first if there is none: `find(recordings, now)` looks for it in the
 * box's list, `record(request)` asks the box to record. A recording started here is removed when the player
 * closes (unless the user keeps it); one that was already there is never touched.
 */
async function recordAndPlay({terminalId, title, find, record}, deps) {
    const request = deps.request || utils.request;
    const sleep = deps.sleep || utils.sleep;
    const now = deps.now || (() => Date.now());
    showPlayer(title, '', {status: 'Looking for a recording of this program...'});
    const session = playerSession;
    let recording = find(await fetchActiveRecordings(request, terminalId), now());
    if (session !== playerSession) {
        return false;
    }
    let started = false;
    if (!recording) {
        state.player.status = 'Starting a recording of this program...';
        const since = await latestMessageTime(request);
        if (session !== playerSession) {
            return false;
        }
        const response = await record(request);
        if (response.ok) {
            started = true;
        }
        if (session !== playerSession) {
            if (started) {
                cancelLater(request, terminalId, find, deps);
            }
            return false;
        }
        if (!response.ok) {
            state.player.status = '';
            state.player.error = await errorOf(response);
            return false;
        }
        for (let i = 0; i < LIVE_POLL_COUNT && !recording; i++) {
            await sleep(LIVE_POLL_MSEC);
            if (session !== playerSession) {
                cancelLater(request, terminalId, find, deps);
                return false;
            }
            recording = find(await fetchActiveRecordings(request, terminalId), now());
            if (!recording && await recordingFailed(request, terminalId, since)) {
                if (session === playerSession) {
                    state.player.status = '';
                    state.player.error = 'The box could not start a recording. It may already be recording as many programs as it can.';
                }
                return false;
            }
        }
        if (session !== playerSession) {
            if (recording) {
                removeRecording(request, terminalId, recording.program_id, recording.id);
            } else {
                cancelLater(request, terminalId, find, deps);
            }
            return false;
        }
    }
    if (!recording) {
        state.player.status = '';
        state.player.error = 'The box did not start recording. Check that a tuner is free and try again.';
        return false;
    }
    if (started) {
        // Remove the recording again when the player closes, unless the user wants to keep it
        state.player.cleanup = {terminal_id: terminalId, program_id: recording.program_id, recording_id: recording.id};
        state.player.status = 'A recording was started to play this. It is deleted when you close the player.';
    } else {
        state.player.status = '';
    }
    const info = await streamInfo(request, terminalId, recording.id);
    if (session !== playerSession) {
        return false;  // closing the player already removed a recording made for it (state.player.cleanup)
    }
    state.player.live = true;
    state.player.src = info?.url || streamUrl(terminalId, recording.id);
    return true;
}
