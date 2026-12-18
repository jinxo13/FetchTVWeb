export default ()=>({
    state,
    channelIcons,
    getBox,
    setBox,
    getRecordingIds,
    getSeriesLinks,
    channelChoice,
    setShowAllChannels
})

const { reactive } = Vue
// whether every channel id is shown (see channelChoice)
const SHOW_ALL_KEY = 'fetchtvweb.allChannels'
const state = reactive({
    boxes: {},
    channels: null,
    epg: null,
    activeRecordings: null,
    seriesRecordings: null,
    epgRegions: null,
    selectedProgram: null,
    recordings: [],
    // false until the list of recordings has first arrived from the server
    recordingsLoaded: false,
    // the day the guide shows ('' for today), as sent to the server
    epgForDate: '',
    // the best id for each channel, from /channels (null until it arrives)
    bestChannels: null,
    // show every channel id the box lists, not just the best one per channel
    showAllChannels: loadShowAll(),
    // seek: {url, duration, offset} when the recording can be played from any point (offset is where src starts)
    // open: the player window is showing
    player: { 'open': false, 'title': '', 'src': '', 'status': '', 'error': '', 'live': false, 'cleanup': null, 'keep': false, 'seek': null},
    prompt: { 'title': 'Prompt', 'text': 'Do something....', 'buttons': [], 'action': false}
})

const channelIcons = {}

function loadShowAll() {
    try {
        return globalThis.localStorage?.getItem(SHOW_ALL_KEY) === 'true'
    } catch (err) {
        console.log('Cannot read the channels setting: ' + err)
        return false
    }
}

function setShowAllChannels(value) {
    state.showAllChannels = !!value
    try {
        globalThis.localStorage?.setItem(SHOW_ALL_KEY, String(state.showAllChannels))
    } catch (err) {
        console.log('Cannot save the channels setting: ' + err)
    }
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

function getBox(terminal_id) {
    if (terminal_id in state.boxes) {
        return state.boxes[terminal_id]
    }
    return null
}

function setBox(terminal_id, box) {
    box.channels = []
    box.current_program = {}
    box.lastReceived = new Date()
    state.boxes[terminal_id] = box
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
