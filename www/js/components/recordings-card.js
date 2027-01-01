import store from "../store.js";
import myRecordingElement from "./recording-card.js";
import myUtils from "../utils.js";
import myActions from "../actions.js";
import myModalPrompt from "./modal-prompt.js";
import myProgramPoster from "./program-poster.js";
import myProgrammeBackdrop from "./programme-backdrop.js";
import myProgrammeAbout from "./programme-about.js";
import myBoxSpace from "./box-space.js";
import myWatch from "../watch.js";
import myLastPlayed from "./last-played.js";

export default function recordingsCard() {
    return {recordingsElement, classify, findDuplicates};
}

const { defineComponent } = Vue;

const utils = myUtils()
const actions = myActions()
const watch = myWatch()
const prompt = myModalPrompt()
// The most episodes named in the delete confirmation
const NAMED_IN_CONFIRM = 8
const myStore = store()
const state = myStore.state;
const recordingElement = myRecordingElement().recordingElement

const SETTINGS_KEY = 'fetchtvweb.recordings';
const FILTERS = [
    {id: 'all', label: 'All'},
    {id: 'series', label: 'Series'},
    {id: 'movies', label: 'Movies'},
    {id: 'specials', label: 'Specials'},
    {id: 'duplicates', label: 'Duplicates'}
];
const SORTS = [
    {id: 'newest', label: 'Newest first'},
    {id: 'oldest', label: 'Oldest first'},
    {id: 'name', label: 'Name'},
    {id: 'size', label: 'Largest first'}
];
// With this few shows left by a search, they open by themselves
const AUTO_EXPAND = 3;
// how many are listed as in progress
const LAST_PLAYED = 12;

/** series: has an episode number; specials: a season but no episode; movies: neither */
function classify(recording) {
    if (recording.episode) {
        return 'series'
    }
    return recording.season ? 'specials' : 'movies'
}

/** The recordings of the same episode (same name, season, episode and episode title) that are on the box more than once */
function findDuplicates(recordings) {
    const key = (r) => [r.name, r.season, r.episode, r.episode_title].join('\u0000')
    const counts = new Map()
    for (const r of recordings) {
        counts.set(key(r), (counts.get(key(r)) || 0) + 1)
    }
    return recordings.filter((r) => counts.get(key(r)) > 1)
}

function loadSettings() {
    try {
        return JSON.parse(globalThis.localStorage?.getItem(SETTINGS_KEY) || '{}') || {}
    } catch (err) {
        console.log('Ignoring the saved recordings settings: ' + err)
        return {}
    }
}

const compare = {
    newest: (a, b) => b.program_start - a.program_start,
    oldest: (a, b) => a.program_start - b.program_start,
    name: (a, b) => (a.name || '').localeCompare(b.name || '') || (Number(a.season) || 0) - (Number(b.season) || 0) ||
        (Number(a.episode) || 0) - (Number(b.episode) || 0) || a.program_start - b.program_start,
    size: (a, b) => b.size - a.size
};

const recordingsElement = defineComponent({
    setup() {
        return {state, FILTERS, SORTS, ui: actions.ui}
    },
    data() {
        const saved = loadSettings()
        return {
            searchQuery: '',
            filter: FILTERS.some((f) => f.id === saved.filter) ? saved.filter : 'all',
            sort: SORTS.some((s) => s.id === saved.sort) ? saved.sort : 'newest',
            groupByShow: saved.groupByShow ?? true,
            expanded: {}
        }
    },
    components: {
        'box-space': myBoxSpace().spaceElement,
        'recording-item': recordingElement,
        'last-played': myLastPlayed().lastPlayedElement,
        'program-poster': myProgramPoster().posterElement,
        'programme-about': myProgrammeAbout().aboutElement,
        'programme-backdrop': myProgrammeBackdrop().backdropElement
    },
    watch: {
        filter() { this.saveSettings() },
        sort() { this.saveSettings() },
        groupByShow() { this.saveSettings() }
    },
    computed: {
        /** The boxes that say how much space they have */
        boxesWithSpace() {
            return Object.values(state.boxes).filter((box) => box.storage?.recordings_space > 0)
        },
        available() {
            return (state.recordings || []).filter((r) => !r.pending_delete)
        },
        searched() {
            const query = this.searchQuery.trim().toLowerCase()
            if (!query) {
                return this.available
            }
            return this.available.filter((r) =>
                [r.name, r.episode_title, r.description].some((text) => (text || '').toLowerCase().includes(query)))
        },
        counts() {
            const counts = {all: this.searched.length, series: 0, movies: 0, specials: 0,
                duplicates: findDuplicates(this.searched).length}
            for (const r of this.searched) {
                counts[classify(r)]++
            }
            return counts
        },
        /** Those part way through that are still on the box, the latest first, while nothing narrows the list */
        lastPlayed() {
            if (this.searchQuery.trim() || this.filter !== 'all') {
                return []
            }
            const found = []
            for (const p of state.played.filter((entry) => !entry.hidden)) {
                const r = this.available.find((one) => one.terminal_id === p.terminal_id && String(one.id) === p.recording_id)
                if (r && watch.howWatched(r, p)?.finished === false) {
                    found.push(r)
                }
            }
            return found.slice(0, LAST_PLAYED)
        },
        filteredRecordings() {
            let result
            if (this.filter === 'duplicates') {
                result = findDuplicates(this.searched)
            } else if (this.filter === 'all') {
                result = [...this.searched]
            } else {
                result = this.searched.filter((r) => classify(r) === this.filter)
            }
            return result.sort(compare[this.sort])
        },
        totalSize() {
            return utils.getFileSize(this.filteredRecordings.reduce((sum, r) => sum + (Number(r.size) || 0), 0) * 1024)
        },
        filteredShows() {
            const shows = new Map()
            for (const r of this.filteredRecordings) {
                if (!shows.has(r.name)) {
                    shows.set(r.name, {id: 'show_' + shows.size, name: r.name, recordings: [], size: 0,
                        latest: 0, earliest: Infinity, first: r})
                }
                const show = shows.get(r.name)
                show.recordings.push(r)
                show.size += Number(r.size) || 0
                show.latest = Math.max(show.latest, r.program_start)
                show.earliest = Math.min(show.earliest, r.program_start)
            }
            const order = {
                newest: (a, b) => b.latest - a.latest,
                oldest: (a, b) => a.earliest - b.earliest,
                name: (a, b) => a.name.localeCompare(b.name),
                size: (a, b) => b.size - a.size
            }
            return [...shows.values()].sort(order[this.sort])
        },
        autoExpand() {
            return !!this.searchQuery.trim() && this.filteredShows.length <= AUTO_EXPAND
        }
    },
    mounted() {
        watch.loadPlayed()
    },
    methods: {
        /** A movie or other one-off recorded once: there is nothing to open, so its row is the recording itself */
        single(show) {
            return show.recordings.length === 1 && classify(show.recordings[0]) !== 'series'
        },
        isExpanded(show) {
            return this.expanded[show.name] ?? this.autoExpand
        },
        toggle(show) {
            this.expanded[show.name] = !this.isExpanded(show)
        },
        showSummary(show) {
            return 'Latest ' + utils.dayLabel(show.latest)
        },
        showCount(show) {
            const count = show.recordings.length
            return count + (count === 1 ? ' recording' : ' recordings')
        },
        showSize(show) {
            return utils.getFileSize(show.size * 1024)
        },
        deleteKey(show) {
            return 'delete-show:' + show.name
        },
        /** Deletes every recording listed under the show (as filtered and searched), after asking */
        async deleteShow(show) {
            const recordings = [...show.recordings]
            const count = recordings.length
            const names = recordings.slice(0, NAMED_IN_CONFIRM).map((r) =>
                '<li>' + utils.escapeHtml(utils.episodeLabel(r.season, r.episode, r.episode_title) ||
                    utils.dayLabel(r.record_start) + ', ' + utils.getTime(r.record_start)) + '</li>').join('')
            const more = count > NAMED_IN_CONFIRM ? '<li>and ' + (count - NAMED_IN_CONFIRM) + ' more</li>' : ''
            const narrowed = this.filter !== 'all' || this.searchQuery.trim()
            const yes = await prompt.confirmAction({
                title: count === 1 ? 'Delete this recording?' : 'Delete all ' + count + ' recordings?',
                text: 'Delete ' + (count === 1 ? 'the recording' : 'all ' + count + ' recordings') + ' of <b>' +
                    utils.escapeHtml(show.name) + '</b> listed here (' + utils.getFileSize(show.size * 1024) + ')?' +
                    '<ul class="small mt-2 mb-0">' + names + more + '</ul>' +
                    (narrowed ? '<p class="small text-body-secondary mt-2 mb-0">Only those your filter or search shows.</p>' : '') +
                    '<p class="mt-2 mb-0">This cannot be undone.</p>',
                confirm: count === 1 ? 'Delete recording' : 'Delete ' + count + ' recordings'})
            if (!yes) {
                return
            }
            const key = this.deleteKey(show)
            const byBox = new Map()
            for (const r of recordings) {
                byBox.set(r.terminal_id, [...(byBox.get(r.terminal_id) || []), r.id])
            }
            let ok = true
            for (const [terminalId, ids] of byBox) {
                ok = await actions.act(key, 'delete_recordings', {terminal_id: terminalId, recording_ids: ids.join(',')},
                    {failure: 'Could not delete the recordings of ' + show.name}) && ok
            }
            if (!ok) {
                return
            }
            const ids = new Set(recordings.map((r) => r.id))
            const gone = await actions.waitFor(key, 'Deleting ' + count + (count === 1 ? ' recording…' : ' recordings…'),
                () => !state.recordings.some((r) => ids.has(r.id) && !r.pending_delete),
                {msec: 30000 + 500 * count, late: 'The box has not yet confirmed deleting all of ' + show.name})
            if (gone) {
                actions.toast('Deleted ' + (count === 1 ? '1 recording' : count + ' recordings') + ' of ' + show.name)
            }
        },
        saveSettings() {
            try {
                globalThis.localStorage?.setItem(SETTINGS_KEY,
                    JSON.stringify({filter: this.filter, sort: this.sort, groupByShow: this.groupByShow}))
            } catch (err) {
                console.log('Could not save the recordings settings: ' + err)
            }
        }
    },
    template: `
    <box-space v-for="box in boxesWithSpace" :key="box.terminal_id" :box="box" :show-name="boxesWithSpace.length > 1" class="mb-3"/>
    <div class="d-flex flex-wrap gap-2 align-items-center mb-3">
      <div class="input-group flex-grow-1" style="max-width: 28rem;">
        <span class="input-group-text"><i class="bi bi-search" aria-hidden="true"></i></span>
        <input v-model="searchQuery" type="search" class="form-control" id="searchRecordings"
               placeholder="Filter by name, episode or description" aria-label="Filter recordings">
      </div>
      <select v-model="sort" class="form-select w-auto" aria-label="Sort recordings">
        <option v-for="s in SORTS" :value="s.id">{{ s.label }}</option>
      </select>
      <div class="form-check form-switch mb-0 ms-1">
        <input v-model="groupByShow" class="form-check-input" type="checkbox" role="switch" id="groupByShow">
        <label class="form-check-label" for="groupByShow">Group by show</label>
      </div>
    </div>

    <div class="d-flex flex-wrap gap-2 mb-3" role="group" aria-label="Show">
      <button v-for="f in FILTERS" type="button" @click="filter = f.id" :aria-pressed="filter === f.id"
              :class="['btn', 'btn-sm', 'rounded-pill', filter === f.id ? 'btn-primary' : 'btn-outline-secondary']">
        {{ f.label }} <span :class="['badge', 'rounded-pill', 'ms-1', filter === f.id ? 'text-bg-light' : 'text-bg-secondary']">{{ counts[f.id] }}</span>
      </button>
    </div>

    <div v-if="!state.recordingsLoaded" class="text-body-secondary py-4" role="status">
      <span class="spinner-border spinner-border-sm me-2" aria-hidden="true"></span>Loading recordings…
    </div>
    <template v-else>
      <last-played v-if="lastPlayed.length" :recordings="lastPlayed"/>

      <p class="small text-body-secondary mb-2">
        {{ filteredRecordings.length }} {{ filteredRecordings.length === 1 ? 'recording' : 'recordings' }} · {{ totalSize }}
        <template v-if="groupByShow"> · {{ filteredShows.length }} {{ filteredShows.length === 1 ? 'show' : 'shows' }}</template>
      </p>

      <div v-if="filteredRecordings.length === 0" class="text-center text-body-secondary py-5">
        <i class="bi bi-collection-play fs-1 d-block mb-2" aria-hidden="true"></i>
        <template v-if="available.length === 0">There are no recordings on the box.</template>
        <template v-else>No recordings match.</template>
      </div>

      <div v-else-if="groupByShow" class="list-group">
        <template v-for="show in filteredShows" :key="show.name">
          <recording-item v-if="single(show)" :recording="show.recordings[0]" type="stored" single/>
          <!-- one picture behind a show and all its recordings -->
          <div v-else class="show-group has-backdrop">
            <div class="list-group-item list-group-item-action show-row py-2">
              <i :class="['bi', 'bi-chevron-right', 'text-body-secondary', {'show-open': isExpanded(show)}]" aria-hidden="true"></i>
              <program-poster :title="show.name"/>
              <div class="flex-grow-1 min-w-0">
                <button type="button" class="show-header" @click="toggle(show)" :aria-expanded="isExpanded(show)" :aria-controls="show.id">
                  <span class="d-block fw-semibold text-truncate text-body">{{ show.name }}</span>
                  <span class="d-block small text-body-secondary">{{ showSummary(show) }}</span>
                </button>
                <programme-about :title="show.name" class="mt-1"/>
              </div>
              <div class="show-stats">
                <span class="badge rounded-pill text-bg-primary">{{ showCount(show) }}</span>
                <span class="small fw-semibold">{{ showSize(show) }}</span>
                <button type="button" class="btn btn-sm btn-outline-danger show-delete" @click="deleteShow(show)"
                        :disabled="!!ui.busy[deleteKey(show)] || !!ui.pending[deleteKey(show)]"
                        :aria-label="show.recordings.length === 1 ? 'delete the recording of ' + show.name : 'delete all ' + showCount(show) + ' of ' + show.name"
                        :title="show.recordings.length === 1 ? 'Delete this recording' : 'Delete all ' + showCount(show)">
                  <span v-if="ui.busy[deleteKey(show)]" class="spinner-border spinner-border-sm" aria-hidden="true"></span>
                  <i v-else class="bi bi-trash" aria-hidden="true"></i>
                </button>
                <span v-if="ui.pending[deleteKey(show)]" class="small text-body-secondary" role="status">
                  <span class="spinner-border spinner-border-sm me-1" aria-hidden="true"></span>{{ ui.pending[deleteKey(show)] }}</span>
              </div>
            </div>
            <div v-if="!single(show) && isExpanded(show)" :id="show.id" class="list-group-item p-0">
              <div class="list-group list-group-flush episodes">
                <recording-item v-for="recording in show.recordings" :key="recording.id" :recording="recording"
                                type="stored" grouped/>
              </div>
            </div>
              <programme-backdrop :title="show.name"/>
          </div>
        </template>
      </div>

      <div v-else class="list-group">
        <recording-item v-for="recording in filteredRecordings" :key="recording.id" :recording="recording" type="stored"/>
      </div>
    </template>
    `
})
