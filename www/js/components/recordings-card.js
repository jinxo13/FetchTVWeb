import store from "../store.js";
import myRecordingElement from "./recording-card.js";
import myUtils from "../utils.js";

export default function recordingsCard() {
    return {recordingsElement, classify, findDuplicates};
}

const { defineComponent } = Vue;

const utils = myUtils()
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
        return {state, FILTERS, SORTS}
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
        'recording-item': recordingElement
    },
    watch: {
        filter() { this.saveSettings() },
        sort() { this.saveSettings() },
        groupByShow() { this.saveSettings() }
    },
    computed: {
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
    methods: {
        isExpanded(show) {
            return this.expanded[show.name] ?? this.autoExpand
        },
        toggle(show) {
            this.expanded[show.name] = !this.isExpanded(show)
        },
        showSummary(show) {
            const count = show.recordings.length
            return count + (count === 1 ? ' recording' : ' recordings') + ' · ' + utils.getFileSize(show.size * 1024) +
                ' · latest ' + utils.dayLabel(show.latest)
        },
        channelOf(recording) {
            return myStore.getBox(recording.terminal_id)?.channels?.[recording.channel_id] || null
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
          <recording-item v-if="show.recordings.length === 1" :recording="show.first" type="stored"/>
          <button v-else type="button" class="list-group-item list-group-item-action show-header py-2" @click="toggle(show)"
                  :aria-expanded="isExpanded(show)" :aria-controls="show.id">
            <i class="bi bi-chevron-right text-body-secondary" aria-hidden="true"></i>
            <img v-if="channelOf(show.first)" class="channel-logo channel-logo-md" :src="channelOf(show.first).image_url" alt="">
            <span class="flex-grow-1 min-w-0">
              <span class="d-block fw-semibold text-truncate">{{ show.name }}</span>
              <span class="d-block small text-body-secondary">{{ showSummary(show) }}</span>
            </span>
            <span class="badge rounded-pill text-bg-secondary">{{ show.recordings.length }}</span>
          </button>
          <div v-if="show.recordings.length > 1 && isExpanded(show)" :id="show.id" class="list-group-item p-0">
            <div class="list-group list-group-flush episodes">
              <recording-item v-for="recording in show.recordings" :key="recording.id" :recording="recording"
                              type="stored" grouped/>
            </div>
          </div>
        </template>
      </div>

      <div v-else class="list-group">
        <recording-item v-for="recording in filteredRecordings" :key="recording.id" :recording="recording" type="stored"/>
      </div>
    </template>
    `
})
