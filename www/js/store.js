export default function createStore() {
    return {
        state,
        channelIcons,
        getBox,
        can,
        setBox,
        setSpace,
        getRecordingIds,
        getSeriesLinks,
        channelChoice,
        setShowAllChannels,
        favourites,
        setFavourite,
        setFavouritesOnly,
        setOwnPlayer
    };
}

const VERSIONS_KEY = 'artworkVersions'

function keptVersions() {
    try {
        const kept = JSON.parse(globalThis.localStorage?.getItem(VERSIONS_KEY) || '{}')
        return kept && typeof kept === 'object' ? kept : {}
    } catch {
        return {}
    }
}

/** Call after a title's match has changed: its pictures and details are then asked for afresh */
export function artworkChanged(state, title) {
    state.artworkVersions[title] = Date.now()
    try {
        globalThis.localStorage?.setItem(VERSIONS_KEY, JSON.stringify(state.artworkVersions))
    } catch (err) {
        console.log('The change is not remembered: ' + err)
    }
}

/** What to add to the address of a title's pictures or details */
export function artworkVersion(state, title) {
    const v = state.artworkVersions[title]
    return v ? {v} : {}
}

const { reactive } = Vue
// whether every channel id is shown (see channelChoice)
const SHOW_ALL_KEY = 'fetchtvweb.allChannels'
// whether videos open in the computer's own player (VLC, Media Player...) instead of the page's player
const FAVOURITES_ONLY_KEY = 'fetchtvweb.favouritesOnly'
const OWN_PLAYER_KEY = 'fetchtvweb.ownPlayer'
const state = reactive({
    boxes: {},
    channels: null,
    epg: null,
    activeRecordings: null,
    seriesRecordings: null,
    epgRegions: null,
    played: [],  // what has been played, the latest first: {terminal_id, recording_id, position, duration}
    selectedProgram: null,
    recordings: [],
    // false until the list of recordings has first arrived from the server
    recordingsLoaded: false,
    // the server passes on programme pictures from EPG-Art-Enhancer (from /artwork_status)
    artworkEnabled: false,
    // for each title whose match was changed, a number that goes into its picture addresses, so that the browser
    // does not show the old pictures it kept
    artworkVersions: keptVersions(),
    // the day the guide shows ('' for today), as sent to the server
    epgForDate: '',
    // the best id for each channel, from /channels (null until it arrives)
    bestChannels: null,
    // show every channel id the box lists, not just the best one per channel
    showAllChannels: loadFlag(SHOW_ALL_KEY),
    // show only the favourite channels in the guide and the channel picker (when there are any)
    favouritesOnly: loadFlag(FAVOURITES_ONLY_KEY),
    // play in the computer's own player (see watch.js)
    ownPlayer: loadFlag(OWN_PLAYER_KEY),
    // seek: {url, duration, offset} when the recording can be played from any point (offset is where src starts)
    // open: the player window is showing
    // external: it is playing in the computer's own player, from `playlist`; the window only manages its recording
    player: { 'external': false, 'playlist': '', 'link': '', 'open': false, 'title': '', 'src': '', 'status': '', 'error': '', 'live': false, 'channel': false, 'channelId': '', 'channelSource': '', 'cleanup': null, 'keep': false, 'seek': null, 'recording': null, 'watched': null, 'resume': null},
    prompt: { 'title': 'Prompt', 'text': 'Do something....', 'buttons': [], 'action': false}
})

const channelIcons = {}

function loadFlag(key) {
    try {
        return globalThis.localStorage?.getItem(key) === 'true'
    } catch (err) {
        console.log('Cannot read the setting ' + key + ': ' + err)
        return false
    }
}

function saveFlag(key, value) {
    try {
        globalThis.localStorage?.setItem(key, String(value))
    } catch (err) {
        console.log('Cannot save the setting ' + key + ': ' + err)
    }
}

function setShowAllChannels(value) {
    state.showAllChannels = !!value
    saveFlag(SHOW_ALL_KEY, state.showAllChannels)
}

/** The guide ids of the favourite channels (they come with /channels) */
function favourites() {
    return new Set((state.bestChannels?.favourites || []).map(String))
}

async function setFavourite(request, epgId, favourite) {
    const response = await request('set_favourite', {epg_id: String(epgId), favourite: !!favourite})
    if (response.ok && state.bestChannels) {
        state.bestChannels.favourites = (await response.json()).favourites
    }
    return response.ok
}

function setFavouritesOnly(value) {
    state.favouritesOnly = !!value
    saveFlag(FAVOURITES_ONLY_KEY, state.favouritesOnly)
}

function setOwnPlayer(value) {
    state.ownPlayer = !!value
    saveFlag(OWN_PLAYER_KEY, state.ownPlayer)
}

/**
 * Which channels to show. null: show everything (all ids asked for, or the best are not known yet). Otherwise
 * {hidesChannel(id), hidesGuide(epgId), number(epgId)}: the ids considered but not chosen are hidden, and anything
 * the choice did not consider (radio, say) is kept.
 */
function channelChoice() {
    const best = state.bestChannels
    if (state.showAllChannels || !best?.channels?.length) {
        return null
    }
    const chosenIds = new Set(best.channels.map((c) => String(c.channel_id)))
    const chosenEpg = new Map(best.channels.map((c) => [String(c.epg_id), Number(c.number)]))
    const consideredIds = new Set((best.considered?.channel_ids || []).map(String))
    const consideredEpg = new Set((best.considered?.epg_ids || []).map(String))
    return {
        hidesChannel: (id) => consideredIds.has(String(id)) && !chosenIds.has(String(id)),
        hidesGuide: (epgId) => consideredEpg.has(String(epgId)) && !chosenEpg.has(String(epgId)),
        number: (epgId) => chosenEpg.get(String(epgId)),
        chosen: (id) => chosenIds.has(String(id))
    }
}

// what a box can do if it does not say: what a Fetch box can (as server/fetch_system.py says of one)
const FETCH_ABILITIES = {remote: true, live: false, pending_delete: true, storage: true,
    series_one_channel: false, regions: true, scan_records: true, channel_from_menu: false}

/** Whether a box offers `ability`; the pages ask this, not which kind of box it is */
function can(box, ability) {
    return box?.capabilities?.[ability] ?? FETCH_ABILITIES[ability]
}

function getBox(terminal_id) {
    if (terminal_id in state.boxes) {
        return state.boxes[terminal_id]
    }
    return null
}

function setBox(terminal_id, box) {
    box.channels = []
    box.current_program = {}
    // loading the page is not hearing from the box: a silent one stays silent
    box.lastReceived = new Date(Date.now() - (box.silent_for || 0) * 1000)
    state.boxes[terminal_id] = box
}

/** Takes the space left from newly read boxes, and leaves the rest of what is shown alone */
function setSpace(boxes) {
    for (const [terminalId, box] of Object.entries(boxes || {})) {
        if (box.storage && state.boxes[terminalId]) {
            state.boxes[terminalId].storage = box.storage
        }
    }
}

function getRecordingIds() {
    let result = {}
    if (state.activeRecordings) {
        for (let key in state.activeRecordings) {
            let recording = state.activeRecordings[key]
            result[recording.program_id] = recording.terminal_id
        }
    }
    return result
}

function getSeriesLinks() {
    let result = {}
    if (state.seriesRecordings) {
        for (let key in state.seriesRecordings) {
            let series = state.seriesRecordings[key]
            result[series.id] = series.terminal_id
        }
    }
    return result
}
