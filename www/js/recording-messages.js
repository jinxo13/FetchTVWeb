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
        const deleted = Array.isArray(message) ? message : Object.values(message || {});
        for (const item of deleted) {
            if (item?.id === undefined || item?.id === null) {
                continue;
            }
            const index = recordings.findIndex((r) => r.id === item.id);
            if (index >= 0) {
                recordings[index] = {...recordings[index], ...item, pending_delete: true};
            }
        }
        return;
    }
    if (!message || typeof message !== 'object' || Array.isArray(message) || message.id === undefined || message.id === null) {
        return;
    }
    const index = recordings.findIndex((r) => r.id === message.id);
    if (index >= 0) {
        if (message.size) {
            recordings[index] = message;
        }
    } else if (message.size) {
        recordings.push(message);
    }
}
