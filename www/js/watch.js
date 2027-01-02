import myStore from "./store.js";
import myUtils from "./utils.js";

export default function createWatch() {
    return {
        streamUrl,
        playlistUrl,
        openInOwnPlayer,
        seekUrl,
        seekTo,
        streamInfo,
        findLiveRecording,
        showPlayer,
        closePlayer,
        savePosition,
        loadPlayed,
        howWatched,
        startAt,
        watchRecording,
        watchLive,
        watchProgram,
        watchChannel,
        findProgramRecording,
        idle,
        latestMessageSequence,
        recordingFailed,
        LIVE_POLL_COUNT,
        LIVE_POLL_MSEC,
        READY_POLL_COUNT,
        READY_POLL_MSEC,
        NOT_RECORDING,
        KEPT_UNREAD,
        CANNOT_LIST
    };
}

const store = myStore();
const state = store.state;
const utils = myUtils();

// How long to wait for the box to start recording the current program
const LIVE_POLL_COUNT = 15;
const LIVE_POLL_MSEC = 2000;
// How long to wait, once the box lists the recording, for it to have data. The box usually takes 3-7 s; one that
// takes a booking but never records it (its tuners stuck after earlier recordings) never does.
const READY_POLL_COUNT = 20;
const READY_POLL_MSEC = 1000;
const NOT_RECORDING = 'The box took the booking but is not recording it. Its tuners may be stuck: restarting the ' +
    'box fixes that (it takes about 10 minutes to come back).';
const KEPT_UNREAD = 'The recording could not be read in time to play it. It has been kept, as you asked.';
const CANNOT_LIST = 'The box\'s recordings could not be checked, so nothing was recorded. Try again.';

/** A playlist that opens the recording in the computer's own player, which plays it as the box holds it */
function playlistUrl(terminalId, recordingId) {
    return 'play.m3u?' + new URLSearchParams({terminal_id: terminalId, recording_id: recordingId});
}

/**
 * Hands the recording to the computer's own player: the browser opens the playlist with the program that plays
 * playlists (or offers to, or saves it, as it is set up to).
 */
function openInOwnPlayer(terminalId, recordingId, deps = {}) {
    return openPlaylist(playlistUrl(terminalId, recordingId), deps);
}

function openPlaylist(url, deps) {
    if (deps.open) {
        deps.open(url);
    } else {
        const link = document.createElement('a');
        link.href = url;
        link.rel = 'noopener';
        document.body.appendChild(link);
        link.click();
        link.remove();
    }
    return url;
}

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

// as the server counts them: less than this in is not played, nearer the end than this is watched
const PLAYED_SEC = 60;
const WATCHED_END_SEC = 120;

// Identifies the current use of the player, so that a live lookup that finishes after the player
// was closed (or reopened for something else) does not start playing
let playerSession = 0;

/** What has been played, and how far, as the server keeps it */
async function loadPlayed(request = utils.request) {
    try {
        const response = await request('positions');
        if (response.ok) {
            state.played = (await response.json()).played || [];
        }
    } catch (err) {
        console.log('Could not get what has been played: ' + err);
    }
}

/**
 * How far through its show a recording has been watched, or null if that cannot be told: {percent, finished}. A
 * recording runs on past its show, so the show's own end is what counts, where it is known.
 */
function howWatched(recording, entry) {
    // times are in ms, positions in seconds; one saved by an older version has no length
    const length = entry.duration || (recording.record_end - recording.record_start) / 1000;
    const aired = (recording.program_end - recording.record_start) / 1000;
    const end = aired > WATCHED_END_SEC && aired < length ? aired : length;
    if (!end || end < 0) {
        return null;
    }
    const finished = entry.position >= end - WATCHED_END_SEC;
    return {finished, percent: finished ? 100 : Math.min(99, Math.round(100 * entry.position / end))};
}

/** Puts a recording at the head of what has been played, as the server will */
function markPlayed(terminalId, recordingId, position, duration) {
    const others = state.played.filter((p) => p.terminal_id !== terminalId || p.recording_id !== recordingId);
    const reached = position >= duration - WATCHED_END_SEC ? duration : position;
    state.played = position < PLAYED_SEC ? others :
        [{terminal_id: terminalId, recording_id: recordingId, position: reached, duration}, ...others];
}

/** Tells the server how far the recording in the player has been watched */
function savePosition(request = utils.request) {
    const {recording, seek, watched} = state.player;
    if (!recording || !seek || watched === null) {
        return;
    }
    const params = {terminal_id: recording.terminalId, recording_id: recording.recordingId,
        position: Math.round(watched), duration: Math.round(seek.duration)};
    markPlayed(params.terminal_id, params.recording_id, params.position, params.duration);
    Promise.resolve(request('save_position', params))
        .catch((err) => console.log('Could not save how far this was watched: ' + err));
}

/** Answers the offer to resume: plays from `seconds`, 0 for the start */
function startAt(seconds) {
    const seek = state.player.seek;
    state.player.resume = null;
    if (seek) {
        seekTo(seconds);
    }
}

function forgetRecording() {
    state.player.recording = null;
    state.player.watched = null;
    state.player.resume = null;
}

function showPlayer(title, src, options = {}) {
    savePosition()
    forgetRecording()
    cleanUpRecording()
    playerSession++;
    state.player.title = title;
    state.player.src = src;
    state.player.external = !!options.external;
    state.player.playlist = '';
    state.player.link = '';
    state.player.live = !!options.live;
    state.player.channel = !!options.channel;  // a channel as broadcast, not a recording
    state.player.channelId = '';
    state.player.channelSource = '';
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
    savePosition(request);
    forgetRecording();
    cleanUpRecording(request);
    playerSession++;
    // Dropping the source closes the connection, which stops the server's ffmpeg
    state.player.src = '';
    state.player.seek = null;
    state.player.status = '';
    state.player.error = '';
    state.player.external = false;
    state.player.playlist = '';
    state.player.link = '';
    state.player.open = false;
}

async function watchRecording(recording, deps = {}) {
    const request = deps.request || utils.request;
    const title = recording.name + (recording.episode_title ? ' - ' + recording.episode_title : '');
    if (state.ownPlayer) {
        // the page's player is not needed: close it, tidying up any live recording it was playing
        closePlayer(request);
        openInOwnPlayer(recording.terminal_id, recording.id, deps);
        return;
    }
    showPlayer(title, '', {status: 'Opening the recording...'});
    const session = playerSession;
    const info = await streamInfo(request, recording.terminal_id, recording.id);
    if (session !== playerSession) {
        return;
    }
    state.player.status = '';
    const url = info?.url || streamUrl(recording.terminal_id, recording.id);
    state.player.seek = info?.seekable && info.duration > 0 ?
        {url, duration: info.duration, offset: 0, breaks: info.breaks || []} : null;
    if (state.player.seek) {
        state.player.recording = {terminalId: recording.terminal_id, recordingId: recording.id};
        if (info.resume > 0 && info.resume < info.duration) {
            state.player.resume = info.resume;  // play nothing until it is chosen where from
            return;
        }
    }
    state.player.src = url;
}

async function errorOf(response) {
    try {
        return (await response.json()).error || ('Server returned ' + response.status);
    } catch (err) {
        console.log('The error sent is not JSON: ' + err);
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
            recording = find(await fetchActiveRecordings(request, terminalId) || [], now());
        } catch (err) {
            console.log('Could not look for the live recording to cancel: ' + err);
            return;
        }
        if (recording) {
            await removeRecording(request, terminalId, recording.program_id, recording.id);
            return;
        }
    }
}

async function fetchMessages(request, after) {
    try {
        const response = await request('messages', after ? {after} : {});
        const list = response.ok ? await response.json() : [];
        return Array.isArray(list) ? list : [];
    } catch (err) {
        console.log('Could not fetch the messages: ' + err);
        return [];
    }
}

/** The sequence number of the newest message the server has, so later messages can be told apart */
async function latestMessageSequence(request) {
    const sequences = (await fetchMessages(request, 0)).map(function (msg) { return Number(msg.sequence) || 0 });
    return Math.max(0, ...sequences);
}

/** True if the box reported, after message `after`, that it could not start a recording */
async function recordingFailed(request, terminalId, after) {
    const messages = await fetchMessages(request, after);
    return messages.some(function (msg) {
        return msg.command === 'RECORD_PROGRAM_FAILURE' && msg.terminal_id === terminalId && Number(msg.sequence) > after
    });
}

/** What the box is recording and has booked, or null if the server cannot say */
async function fetchActiveRecordings(request, terminalId) {
    const response = await request('active_recordings', {terminal_id: terminalId});
    return response.ok ? await response.json() : null;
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
    if (store.can(box, 'live')) {
        return watchChannel(channelId, title, deps);  // no recording needed to watch it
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
    if (store.can(box, 'live') && channelId) {
        return watchChannel(channelId, title, deps);  // no recording needed to watch it
    }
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
 * closes (unless the user keeps it); one that was already there, or already booked, is never touched.
 */
async function recordAndPlay({terminalId, title, find, record}, deps) {
    // with the computer's own player, the small window that looks after the recording shows how it is going
    showPlayer(title, '', {status: 'Looking for a recording of this program...', external: state.ownPlayer});
    const job = {
        terminalId, find, record,
        request: deps.request || utils.request,
        sleep: deps.sleep || utils.sleep,
        now: deps.now || (() => Date.now()),
        deps,
        session: playerSession
    };
    job.before = await listBefore(job);
    if (!stillOpen(job)) {
        return false;
    }
    if (!job.before) {
        showError(CANNOT_LIST);  // one already being made could be taken for ours, and deleted
        return false;
    }
    const recording = find(job.before, job.now()) || await startRecording(job);
    return recording ? play(job, recording, isOurs(job, recording)) : false;
}

async function listBefore(job) {
    try {
        return await fetchActiveRecordings(job.request, job.terminalId);
    } catch (err) {
        console.log('Could not list the recordings: ' + err);
        return null;
    }
}

/** The recording was not there, or booked, before the box was asked to record: only such a one may be deleted */
function isOurs(job, recording) {
    return !job.before.some(function (rec) {
        return String(rec.id) === String(recording.id) || String(rec.program_id) === String(recording.program_id);
    });
}

/** The player has not been closed (or reopened for something else) since the job began */
function stillOpen(job) {
    return job.session === playerSession;
}

/** The recording asked for, or failing that one booked before that has started on the channel since */
async function lookUp(job) {
    const recordings = await fetchActiveRecordings(job.request, job.terminalId) || [];
    return findOurs(job, recordings, job.now()) || job.find(recordings, job.now());
}

function findOurs(job, recordings, now) {
    return job.find(recordings.filter((rec) => isOurs(job, rec)), now);
}

/** Tidies up after a player closed before the recording it asked for appeared */
function cancelOurs(job) {
    cancelLater(job.request, job.terminalId, (recordings, now) => findOurs(job, recordings, now), job.deps);
}

function showError(message) {
    state.player.status = '';
    state.player.error = message;
}

/** Asks the box to record and waits for the recording. Null if it did not start, or the player was closed. */
async function startRecording(job) {
    state.player.status = 'Starting a recording of this program...';
    const after = await latestMessageSequence(job.request);
    if (!stillOpen(job)) {
        return null;
    }
    const response = await job.record(job.request);
    if (!stillOpen(job)) {
        if (response.ok) {
            cancelOurs(job);
        }
        return null;
    }
    if (!response.ok) {
        showError(await errorOf(response));
        return null;
    }
    return waitForRecording(job, after);
}

/** Looks for the recording the box was asked for, until it appears, the box says it failed, or time runs out */
async function waitForRecording(job, after) {
    for (let i = 0; i < LIVE_POLL_COUNT; i++) {
        await job.sleep(LIVE_POLL_MSEC);
        if (!stillOpen(job)) {
            cancelOurs(job);
            return null;
        }
        const recording = await lookUp(job);
        if (recording) {
            if (stillOpen(job)) {
                return recording;
            }
            cancelOurs(job);
            return null;
        }
        if (await recordingFailed(job.request, job.terminalId, after)) {
            if (stillOpen(job)) {
                showError('The box could not start a recording. It may already be recording as many programs as it can.');
            }
            return null;
        }
    }
    if (!stillOpen(job)) {
        cancelOurs(job);
        return null;
    }
    showError('The box did not start recording. Check that a tuner is free and try again.');
    return null;
}

/**
 * Waits until the box has data for the recording: its stream details, or null if it never does in time (the error
 * is shown, and a recording started for this is removed unless the user chose to keep it) or the player was closed (which removes it already).
 */
async function waitUntilReadable(job, recording, started) {
    state.player.status = 'Waiting for the box to start writing the recording...';
    for (let i = 0; i < READY_POLL_COUNT; i++) {
        const info = await streamInfo(job.request, job.terminalId, recording.id);
        if (!stillOpen(job)) {
            return null;
        }
        if (info) {
            return info;
        }
        await job.sleep(READY_POLL_MSEC);
        if (!stillOpen(job)) {
            return null;
        }
    }
    const kept = started && state.player.keep;  // not being readable yet does not mean it is not being made
    cleanUpRecording(job.request);
    showError(kept ? KEPT_UNREAD : NOT_RECORDING);
    return null;
}

async function play(job, recording, started) {
    if (started) {
        // Remove the recording again when the player closes, unless the user wants to keep it
        state.player.cleanup = {terminal_id: job.terminalId, program_id: recording.program_id, recording_id: recording.id};
    }
    const info = await waitUntilReadable(job, recording, started);
    if (!info) {
        return false;
    }
    state.player.status = started ? 'A recording was started to play this. It is deleted when you close the player.' : '';
    if (state.ownPlayer) {
        // Played as it is recorded, in the computer's own player. This window stays to stop that recording.
        state.player.external = true;
        state.player.live = true;
        state.player.playlist = openInOwnPlayer(job.terminalId, recording.id, job.deps);
        state.player.link = info.box_url || '';
        state.player.status = started
            ? 'A recording was started to play this. Close this when you have finished watching: that stops and deletes it.'
            : 'This was already being recorded, so it is left as it is.';
        return true;
    }
    state.player.live = true;
    state.player.src = info.url || streamUrl(job.terminalId, recording.id);
    return true;
}

/** Watch a channel as it is broadcast (a Phoenix box; a Fetch box can only be watched through a recording) */
async function watchChannel(channelId, title, deps = {}) {
    const request = deps.request || utils.request;
    if (state.ownPlayer) {
        // nothing is recorded for it, so there is nothing for the page to look after
        closePlayer(request);
        openPlaylist('live.m3u?' + new URLSearchParams({channel_id: channelId}), deps);
        return true;
    }
    showPlayer(title, '', {live: true, channel: true, status: 'Tuning to the channel...'});
    state.player.channelId = String(channelId);
    const session = playerSession;
    let info = null;
    let error = 'The channel cannot be watched';
    try {
        const response = await request('live_info', {channel_id: channelId});
        if (response.ok) {
            info = await response.json();
        } else {
            error = await errorOf(response);
        }
    } catch (err) {
        console.log('Could not get the channel: ' + err);
    }
    if (session !== playerSession) {
        return false;
    }
    if (!info?.url) {
        state.player.status = '';
        state.player.error = error;
        return false;
    }
    state.player.channelSource = info.source || '';
    state.player.src = info.url;
    return true;
}
