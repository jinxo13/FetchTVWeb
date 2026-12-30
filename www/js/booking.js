// Booking and cancelling recordings from the guide, shared by the search results, the guide and the programme dialog.
// Each action shows that it is running, says how it went, and waits for the box to confirm the change.
import myStore from "./store.js";
import myActions from "./actions.js";

const store = myStore();
const state = store.state;
const actions = myActions();

export default function booking() {
    return {status, channelsOnBox, channelQuality, boxChannelsByEpgId, recordProgram, cancelProgram, recordSeries, cancelSeries,
        programKey, seriesKey};
}

const programKey = (programId) => 'record:' + programId;
const seriesKey = (seriesLink) => 'series:' + seriesLink;

/** The guide channel ids (epg ids) the box can record, mapped to the box's channels */
function boxChannelsByEpgId() {
    const best = new Set((state.bestChannels?.channels || []).map((c) => String(c.channel_id)));
    const result = {};
    for (const box of Object.values(state.boxes)) {
        for (const channel of Object.values(box.channels || {})) {
            const key = String(channel.epg_id);
            // of the box's ids for a guide channel, the best one (the server records on that one too)
            if (!result[key] || (best.has(String(channel.id)) && !best.has(String(result[key].id)))) {
                result[key] = channel;
            }
        }
    }
    return result;
}

/** A channel id as the channel scan found it (chosen or an alternative), or null */
function scanned(channelId) {
    for (const chosen of state.bestChannels?.channels || []) {
        for (const result of [chosen, ...(chosen.alternatives || [])]) {
            if (String(result.channel_id) === String(channelId)) {
                return result;
            }
        }
    }
    return null;
}

/** How a measured picture is scanned, for its label and title; a progressive one ranks higher. Not always known. */
function scanType(interlaced) {
    if (interlaced === null || interlaced === undefined) {
        return {suffix: ' lines', detail: '', bonus: 0};
    }
    return interlaced ? {suffix: 'i', detail: ', interlaced', bonus: 0} : {suffix: 'p', detail: ', progressive', bonus: 1};
}

/**
 * A box channel's picture: {label, title, rank}. The label is what a channel scan measured ('1080i', '576i'), or 'HD'
 * when the box lists it as high definition and it was not measured, else ''. A higher rank is a better picture.
 */
function channelQuality(channel) {
    // as a Fetch box's channel scan measured it, or as a Phoenix box's channels were measured
    const fromScan = scanned(channel?.id);
    const result = fromScan?.height ? fromScan : state.bestChannels?.pictures?.[channel?.id];
    if (result?.height) {
        const scan = scanType(result.interlaced);
        return {label: result.height + scan.suffix,
            title: (result === fromScan ? 'Picture measured in the channel scan: ' : 'Picture as measured: ') + (result.width ? result.width + ' × ' : '') +
                result.height + scan.detail,
            rank: result.height * 2 + scan.bonus};
    }
    const onPhoenix = Object.values(state.boxes).some((box) => box.capabilities?.live);
    if (onPhoenix && channel?.name?.endsWith(' IPTV')) {
        return {label: 'IPTV', title: 'Streamed over the internet: picture quality varies', rank: 0};
    }
    if (channel?.high_definition) {
        return {label: 'HD', title: 'High definition, as the box lists it (not measured)', rank: 720 * 2};
    }
    if (onPhoenix && channel) {
        return {label: 'SD', title: 'Standard definition, going by the channel\'s name', rank: 0};
    }
    return {label: '', title: '', rank: 0};
}

/** A channel as the guide describes it (its logo and name), by its guide id */
function guideChannel(epgChannelId) {
    return (state.epg || []).find((c) => String(c.channel.id) === String(epgChannelId))?.channel || null;
}

/**
 * A programme is listed once per channel it is on (programIds[i] is on epgChannels[i]). Returns those it can be
 * recorded on: [{epgChannelId, programId, channel, quality}], the best picture first (see channelQuality). Until the
 * box's channels are known, that is all of them (the server checks); after, only those the box has.
 */
function channelsOnBox(programIds, epgChannels) {
    const onBox = boxChannelsByEpgId();
    const known = Object.keys(onBox).length > 0;
    const result = [];
    const choice = store.channelChoice();
    (epgChannels || []).forEach((epgChannelId, i) => {
        const channel = onBox[String(epgChannelId)] || null;
        if ((channel || !known) && programIds?.[i] !== undefined) {
            result.push({epgChannelId: String(epgChannelId), programId: programIds[i],
                channel: channel || guideChannel(epgChannelId) || {name: 'Channel ' + epgChannelId, image_url: ''},
                quality: channelQuality(channel)});
        }
    });
    // the best channels only, unless none of them shows it
    const shown = choice ? result.filter((option) => !choice.hidesGuide(option.epgChannelId)) : result;
    return (shown.length ? shown : result).sort((a, b) => b.quality.rank - a.quality.rank);
}

/**
 * Whether a series recording covers any of these guide channels. A Phoenix box records a series on one channel only,
 * and its channels are the guide's; other boxes go by the series alone.
 */
function records(series, epgChannels) {
    const oneChannel = state.boxes[series.terminal_id]?.capabilities && series.channel_id;
    return !oneChannel || (epgChannels || []).map(String).includes(String(series.channel_id));
}

/**
 * Whether a programme is booked: 'S' (its series is), 'P' (this programme is), or ''. Also gives the box it is on.
 */
function status(program, programIds = [program.program_id], epgChannels = [program.epg_channel_id]) {
    const series = (state.seriesRecordings || []).find((s) => program.series_link && s.id === program.series_link &&
        records(s, epgChannels));
    if (series) {
        const oneChannel = state.boxes[series.terminal_id]?.capabilities && series.channel_id;
        return {kind: 'S', terminalId: series.terminal_id, ...(oneChannel ? {channelId: String(series.channel_id)} : {})};
    }
    const ids = new Set((programIds || []).map(Number));
    const booked = (state.activeRecordings || []).find((r) => ids.has(Number(r.program_id)));
    if (booked) {
        return {kind: 'P', terminalId: booked.terminal_id, programId: booked.program_id};
    }
    return {kind: '', terminalId: null};
}

function isBooked(programId) {
    return (state.activeRecordings || []).some((r) => Number(r.program_id) === Number(programId));
}

function hasSeries(seriesLink) {
    return (state.seriesRecordings || []).some((s) => s.id === seriesLink);
}

async function recordProgram(program, {epgChannelId, programId}) {
    const key = programKey(programId);
    const ok = await actions.act(key, 'record_program',
        {epg_program_id: program.epg_program_id, program_id: programId, epg_channel_id: epgChannelId},
        {failure: 'Could not book ' + program.title});
    if (ok && await actions.waitFor(key, 'Waiting for the box…', () => isBooked(programId),
        {late: 'The box has not yet confirmed recording ' + program.title})) {
        actions.toast('Recording booked: ' + program.title);
    }
    return ok;
}

async function cancelProgram(program, {terminalId, programId}) {
    const key = programKey(programId);
    const ok = await actions.act(key, 'cancel_recording', {terminal_id: terminalId, program_id: programId},
        {failure: 'Could not cancel ' + program.title});
    if (ok && await actions.waitFor(key, 'Cancelling…', () => !isBooked(programId),
        {late: 'The box has not yet confirmed cancelling ' + program.title})) {
        actions.toast('Recording cancelled: ' + program.title);
    }
    return ok;
}

async function recordSeries(program, {epgChannelId, programId}) {
    const key = seriesKey(program.series_link);
    const ok = await actions.act(key, 'record_series',
        {series_link: program.series_link, program_id: programId, epg_program_id: program.epg_program_id,
            epg_channel_id: epgChannelId},
        {failure: 'Could not record the series ' + program.title});
    if (ok && await actions.waitFor(key, 'Waiting for the box…', () => hasSeries(program.series_link),
        {late: 'The box has not yet confirmed the series recording of ' + program.title})) {
        actions.toast('Series recording set up: ' + program.title);
    }
    return ok;
}

async function cancelSeries(name, {terminalId, seriesLink, programId = ''}) {
    const key = seriesKey(seriesLink);
    const ok = await actions.act(key, 'cancel_series',
        {terminal_id: terminalId, series_link: seriesLink, program_id: programId},
        {failure: 'Could not cancel the series ' + name});
    if (ok && await actions.waitFor(key, 'Cancelling…', () => !hasSeries(seriesLink),
        {late: 'The box has not yet confirmed cancelling the series ' + name})) {
        actions.toast('Series recording cancelled: ' + name);
    }
    return ok;
}
