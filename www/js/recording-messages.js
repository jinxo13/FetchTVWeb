// Keeping the list of recordings up to date from the box's messages, between full reloads of /recordings.

export default function recordingMessages() {
    return {applyRecordingMessage};
}

/**
 * Applies a RECORDING or RECORDINGS message to the list (in place). A recording the box reports is updated, or added
 * once it has data (as /recordings lists only those). RECORDINGS_DELETE carries the recordings being deleted, as a
 * list or keyed by id (possibly none): each is marked pending_delete. Anything else, or anything without an id, is
 * ignored: the list holds recordings only.
 */
function applyRecordingMessage(recordings, msg) {
    const message = msg?.message;
    if (msg?.command === 'RECORDINGS_DELETE') {
        markDeleted(recordings, Array.isArray(message) ? message : Object.values(message || {}));
    } else if (isRecording(message)) {
        update(recordings, message);
    }
}

function hasId(item) {
    return item?.id !== undefined && item?.id !== null;
}

function isRecording(message) {
    return !!message && typeof message === 'object' && !Array.isArray(message) && hasId(message);
}

function markDeleted(recordings, deleted) {
    for (const item of deleted.filter(hasId)) {
        const index = recordings.findIndex((r) => r.id === item.id);
        if (index >= 0) {
            recordings[index] = {...recordings[index], ...item, pending_delete: true};
        }
    }
}

function update(recordings, recording) {
    if (!recording.size) {
        return;  // no data yet, or an update that does not carry it: keep what is known
    }
    const index = recordings.findIndex((r) => r.id === recording.id);
    if (index >= 0) {
        recordings[index] = recording;
    } else {
        recordings.push(recording);
    }
}
