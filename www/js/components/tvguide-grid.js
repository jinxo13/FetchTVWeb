import myStore from "../store.js";
import myUtils from "../utils.js";
import myProgramRecord from "./program-record-card.js";
import myBooking from "../booking.js";
import myWatch from "../watch.js";
const { defineComponent } = Vue;
const utils = myUtils();

export default function tvGuideGrid() {
    return {guideElement, windowStart, HOURS_SHOWN};
}

const store = myStore()
const state = store.state
const programRecord = myProgramRecord();
const booking = myBooking();
const watch = myWatch();

const REGION_ALL = 0
const HALF_HOUR = 30 * 60 * 1000
const HOURS_SHOWN = 24
const DAYS_SHOWN = 7
// The width of half an hour, in the --slot units of the grid's styles
const SLOTS = HOURS_SHOWN * 2

/** Where the grid starts: for today, an hour before now (to the half hour); for another day, midnight */
function windowStart(dayOffset, now = Date.now()) {
    if (dayOffset === 0) {
        return Math.floor(now / HALF_HOUR) * HALF_HOUR - 2 * HALF_HOUR
    }
    const day = new Date(now)
    return new Date(day.getFullYear(), day.getMonth(), day.getDate() + dayOffset).getTime()
}

const guideElement = defineComponent({
    props: {
        channels: Object
    },
    setup() {
        return {'state': state, SLOTS, PROGRAM_KINDS: utils.PROGRAM_KINDS}
    },
    data() {
        return {
            regionFilter: REGION_ALL,
            dayOffset: 0,
            channelFilter: 'All',
            channelQuery: '',
            programQuery: '',
            // only programmes of this type (utils.programKind) or genre, '' for any
            kindFilter: '',
            genreFilter: '',
            matchIndex: -1,
            loadingEpg: false,
            now: Date.now()
        }
    },
    computed: {
        start() {
            return windowStart(this.dayOffset, this.now)
        },
        end() {
            return this.start + HOURS_SHOWN * 60 * 60 * 1000
        },
        days() {
            const today = new Date(this.now)
            return Array.from({length: DAYS_SHOWN}, (_, offset) => {
                const date = new Date(today.getFullYear(), today.getMonth(), today.getDate() + offset)
                const label = offset < 2 ? utils.dayLabel(date.getTime(), this.now)
                    : date.toLocaleDateString([], {weekday: 'short', day: 'numeric'})
                return {offset, label}
            })
        },
        halfHours() {
            return Array.from({length: SLOTS}, (_, i) => utils.getTime(this.start + i * HALF_HOUR))
        },
        regions() {
            return this.getRegions()
        },
        choice() {
            return store.channelChoice()
        },
        favourites() {
            return store.favourites()
        },
        /** A Phoenix box's channels can be watched as they are broadcast */
        canWatch() {
            return Object.values(state.boxes).some((box) => store.can(box, 'live'))
        },
        filteredChannels() {
            let result = state.epg || []
            const choice = this.choice
            if (choice) {
                // one row per channel, in channel number order (anything not chosen between, such as radio, after)
                const order = (row) => choice.number(row.channel.id) ?? Infinity
                result = result.filter((row) => !choice.hidesGuide(row.channel.id))
                    .sort((a, b) => (order(a) - order(b)) || a.channel.name.localeCompare(b.channel.name))
            } else if (Number(this.regionFilter) !== REGION_ALL) {
                const region = Number(this.regionFilter)
                result = result.filter((channel) => channel['regionIds'].length > 0 && channel['regionIds'][0] === region)
            }
            const kind = this.channelFilter
            if (kind !== 'All') {
                result = result.filter(({channel}) => {
                    switch (kind) {
                        case 'HD': return channel.high_definition;
                        case 'Radio': return channel.type === 'radio';
                        case 'TV': return channel.type === 'tv';
                    }
                    return false
                })
            }
            if (state.favouritesOnly && this.favourites.size) {
                result = result.filter(({channel}) => this.favourites.has(String(channel.id)))
            }
            const query = this.channelQuery.trim().toLowerCase()
            if (query) {
                result = result.filter(({channel}) =>
                    [channel.name, channel.description].some((t) => (t || '').toLowerCase().includes(query)))
            }
            if (this.filtering) {
                result = result.filter((channel) => this.sortPrograms(channel.programs).some((p) => this.isMatch(p)))
            }
            return result
        },
        findText() {
            return this.programQuery.trim().toLowerCase()
        },
        /** Programmes are being picked out: by name, type or genre */
        filtering() {
            return !!(this.findText || this.kindFilter || this.genreFilter)
        },
        /** The genres in the day's guide, for the genre filter */
        genres() {
            const genres = new Set()
            for (const channel of state.epg || []) {
                for (const program of channel.programs || []) {
                    if (program.genre) {
                        genres.add(String(program.genre).trim())
                    }
                }
            }
            if (this.genreFilter) {
                genres.add(this.genreFilter)
            }
            return [...genres].sort((a, b) => a.localeCompare(b))
        },
        /** The box's logos (as on the Channels page), by guide channel id; the guide's own logos are used for the rest */
        /** The number each channel has on the box, by guide id: broadcasters give several channels one name */
        boxNumbers() {
            return Object.fromEntries(Object.entries(booking.boxChannelsByEpgId()).map(([epgId, channel]) => [epgId, channel.number]))
        },
        boxLogos() {
            const result = {}
            for (const [epgId, channel] of Object.entries(booking.boxChannelsByEpgId())) {
                if (channel.image_url) {
                    result[epgId] = channel.image_url
                }
            }
            return result
        },
        /** The programmes found, in time order (then channel order) */
        found() {
            if (!this.filtering) {
                return []
            }
            const found = []
            for (const channel of this.filteredChannels) {
                found.push(...this.sortPrograms(channel.programs).filter((p) => this.isMatch(p)))
            }
            return found.sort((a, b) => a.start - b.start)
        },
        currentMatch() {
            return this.found[this.matchIndex] || null
        },
        nowOffset() {
            if (this.now < this.start || this.now > this.end) {
                return null
            }
            return this.position(this.now)
        }
    },
    methods: {
        channelTitle(channel) {
            const name = channel.description || channel.name
            const number = this.boxNumbers[channel.id]
            return number ? number + ' · ' + name : name
        },
        getTime: utils.getTime,
        setShowAll: store.setShowAllChannels,
        setFavouritesOnly: store.setFavouritesOnly,
        toggleFavourite(channel) {
            return store.setFavourite(utils.request, channel.id, !this.favourites.has(String(channel.id)))
        },
        watchChannel(channel) {
            return watch.watchChannel(channel.id, channel.name)
        },
        /** A time as a CSS length from the start of the programmes */
        position(time) {
            return 'calc(var(--slot) * ' + ((time - this.start) / HALF_HOUR).toFixed(4) + ')'
        },
        programStyle(program) {
            const from = Math.max(program.start, this.start)
            const to = Math.min(program.end, this.end)
            return {left: this.position(from), width: 'calc(var(--slot) * ' + ((to - from) / HALF_HOUR).toFixed(4) + ' - 2px)'}
        },
        sortPrograms(programs) {
            return [...(programs || [])]
                .filter((p) => p.end > this.start && p.start < this.end)
                .sort((a, b) => a.start - b.start)
        },
        getDetails(program) {
            return utils.episodeLabel(program.series_no, program.episode_no, program.episode_title)
        },
        getHoverDetails(program) {
            return [program.title, this.getDetails(program),
                utils.dayLabel(program.start) + ', ' + utils.timeRange(program.start, program.end)].filter(Boolean).join('\n')
        },
        programClicked(program, e) {
            e?.preventDefault()
            programRecord.showModal({'program': program, 'program_ids': [program.program_id], 'epg_channels': [program.epg_channel_id]});
        },
        isRecording(program) {
            return booking.status(program).kind
        },
        /** Whether a programme passes the filters (name, type and genre): false when nothing is being filtered */
        isMatch(program) {
            if (!this.filtering) {
                return false
            }
            if (this.findText &&
                ![program.title, program.episode_title].some((t) => (t || '').toLowerCase().includes(this.findText))) {
                return false
            }
            if (this.kindFilter && utils.programKind(program) !== this.kindFilter) {
                return false
            }
            return !this.genreFilter || String(program.genre || '').trim() === this.genreFilter
        },
        clearFilters() {
            this.programQuery = ''
            this.kindFilter = ''
            this.genreFilter = ''
        },
        /** Scrolls to the next programme found (or the previous, with -1), starting from the first not yet over */
        nextMatch(step = 1) {
            if (this.found.length === 0) {
                return
            }
            if (this.matchIndex < 0) {
                const upcoming = this.found.findIndex((p) => p.end > this.now)
                this.matchIndex = Math.max(upcoming, 0)
            } else {
                this.matchIndex = (this.matchIndex + step + this.found.length) % this.found.length
            }
            this.$nextTick(() => {
                const element = this.$refs.guide?.querySelector('.guide-program.current')
                element?.scrollIntoView?.({block: 'nearest', inline: 'center', behavior: 'smooth'})
            })
        },
        isOnNow(program) {
            return program.start <= this.now && program.end > this.now
        },
        getRegions() {
            // The two regions with the most channels, as a channel's first region
            let regionCount = {}
            let regions = {}
            let primaryRegions = new Set()
            for (const channel of state.epg || []) {
                if (channel['regionIds'].length !== 0) {
                    primaryRegions.add(String(channel['regionIds'][0]))
                }
                for (const region of channel['regions']) {
                    regions[region.id] = region
                    regionCount[region.id] = (regionCount[region.id] || 0) + 1
                }
            }
            const LOCATIONS_TO_DISPLAY = 2
            const popular = Object.keys(regions)
                .sort((a, b) => regionCount[b] - regionCount[a])
                .filter((id) => primaryRegions.has(String(regions[id].id)))
                .slice(0, LOCATIONS_TO_DISPLAY)
                .map((id) => regions[id])
            return [{'id': REGION_ALL, 'location': 'All regions'}, ...popular]
        },
        setEpgDay(offset) {
            if (offset === this.dayOffset && !this.loadingEpg) {
                return
            }
            this.dayOffset = offset
            this.now = Date.now()
            this.loadingEpg = true
            // The moment the day starts here, with its time zone: the server may be in another one
            state.epgForDate = offset === 0 ? '' : new Date(this.start).toISOString()
            const request = ++this.requests
            utils.request('epg', {'for_date': state.epgForDate})
                .then(response => {
                    if (!response.ok) {
                        throw new Error('The guide did not load: ' + response.status)
                    }
                    return response.json()
                })
                .then(response => {
                    if (request === this.requests) {
                        state.epg = response
                    }
                })
                .catch(err => console.log(err))
                .finally(() => {
                    if (request === this.requests) {
                        this.loadingEpg = false
                        this.$nextTick(() => (this.filtering ? this.nextMatch(1) : this.scrollToNow()))
                    }
                })
        },
        scrollToNow() {
            const guide = this.$refs.guide
            if (!guide) {
                return
            }
            if (this.dayOffset !== 0) {
                guide.scrollLeft = 0
                return
            }
            const slot = Number.parseFloat(getComputedStyle(guide).getPropertyValue('--slot')) *
                Number.parseFloat(getComputedStyle(document.documentElement).fontSize) || 0
            guide.scrollLeft = Math.max(0, ((this.now - this.start) / HALF_HOUR - 1) * slot)
        },
        /** The filters changed: go to the first programme that passes them, once the grid has caught up */
        findAgain(delay) {
            this.matchIndex = -1
            clearTimeout(this.findTimer)
            this.findTimer = setTimeout(() => (this.filtering ? this.nextMatch(1) : this.scrollToNow()), delay)
        },
        tabShown(event) {
            if (event.detail === '#guide') {
                this.now = Date.now()
                this.$nextTick(() => this.scrollToNow())
            }
        }
    },
    watch: {
        programQuery() {
            this.findAgain(400)
        },
        kindFilter() {
            this.findAgain(0)
        },
        genreFilter() {
            this.findAgain(0)
        },
        dayOffset() {
            this.matchIndex = -1
        }
    },
    created() {
        this.requests = 0
    },
    mounted() {
        this.timer = setInterval(() => { this.now = Date.now() }, 60000)
        this.onTab = (event) => this.tabShown(event)
        document.addEventListener('fetchtv:tab', this.onTab)
        this.scrollToNow()
    },
    beforeUnmount() {
        clearInterval(this.timer)
        clearTimeout(this.findTimer)
        document.removeEventListener('fetchtv:tab', this.onTab)
    },
    template: `
    <div class="d-flex flex-wrap gap-2 align-items-center mb-2">
      <div class="d-flex flex-wrap gap-1" role="group" aria-label="Day">
        <button v-for="day in days" type="button" @click="setEpgDay(day.offset)" :aria-pressed="day.offset === dayOffset"
                :class="['btn', 'btn-sm', 'rounded-pill', day.offset === dayOffset ? 'btn-primary' : 'btn-outline-secondary']">
          {{ day.label }}</button>
      </div>
    </div>
    <div class="d-flex flex-wrap gap-2 align-items-center mb-3">
      <div class="input-group input-group-sm" style="max-width: 16rem;">
        <span class="input-group-text"><i class="bi bi-funnel" aria-hidden="true"></i></span>
        <input v-model="channelQuery" type="search" class="form-control" placeholder="Filter channels" aria-label="Filter channels">
      </div>
      <form class="input-group input-group-sm" style="max-width: 22rem;" role="search" @submit.prevent="nextMatch(1)">
        <span class="input-group-text"><i class="bi bi-search" aria-hidden="true"></i></span>
        <input v-model="programQuery" type="search" class="form-control" placeholder="Find a programme"
               aria-label="Find a programme in the guide" id="guideFind">
        <template v-if="filtering">
          <span class="input-group-text small" role="status">{{ found.length ? (matchIndex + 1 || '–') + ' of ' + found.length : 'None' }}</span>
          <button type="button" class="btn btn-outline-secondary" @click="nextMatch(-1)" :disabled="!found.length"
                  aria-label="Previous match" title="Previous"><i class="bi bi-chevron-left" aria-hidden="true"></i></button>
          <button type="submit" class="btn btn-outline-secondary" :disabled="!found.length"
                  aria-label="Next match" title="Next (Enter)"><i class="bi bi-chevron-right" aria-hidden="true"></i></button>
        </template>
      </form>
      <select v-model="kindFilter" :class="['form-select', 'form-select-sm', 'w-auto', {'border-primary': kindFilter}]"
              aria-label="Type of programme" title="The guide does not mark movies: a long programme with no episode details counts as one">
        <option value="">Any type</option>
        <option v-for="kind in PROGRAM_KINDS" :value="kind[0]">{{ kind[1] }}</option>
      </select>
      <select v-model="genreFilter" :class="['form-select', 'form-select-sm', 'w-auto', {'border-primary': genreFilter}]" aria-label="Genre">
        <option value="">Any genre</option>
        <option v-for="genre in genres" :value="genre">{{ genre }}</option>
      </select>
      <button v-if="kindFilter || genreFilter" type="button" class="btn btn-sm btn-link px-1" @click="clearFilters()">Clear</button>
      <select v-if="!choice" v-model="regionFilter" class="form-select form-select-sm w-auto" aria-label="Region">
        <option v-for="region in regions" :value="region.id">{{ region.location }}</option>
      </select>
      <div v-if="state.bestChannels?.channels?.length" class="form-check form-switch mb-0 small"
           title="The box lists some channels several times (other transmitters, regions, HD and SD). Switched on, only the best one of each is shown.">
        <input class="form-check-input" type="checkbox" role="switch" id="guideAllIds" :checked="!state.showAllChannels"
               @change="setShowAll(!$event.target.checked)">
        <label class="form-check-label" for="guideAllIds">Hide duplicate channels</label>
      </div>
      <div class="btn-group btn-group-sm" role="group" aria-label="Kind of channel">
        <button v-for="btn in ['All', 'TV', 'HD', 'Radio']" type="button" @click="channelFilter = btn" :aria-pressed="channelFilter === btn"
                :class="['btn', channelFilter === btn ? 'btn-primary' : 'btn-outline-secondary']">{{ btn }}</button>
      </div>
      <button v-if="favourites.size" type="button" :aria-pressed="state.favouritesOnly"
              :class="['btn', 'btn-sm', 'favourites-only', state.favouritesOnly ? 'btn-warning' : 'btn-outline-secondary']"
              @click="setFavouritesOnly(!state.favouritesOnly)">
        <i class="bi bi-star-fill me-1" aria-hidden="true"></i>Favourites</button>
      <button v-if="dayOffset === 0" type="button" class="btn btn-sm btn-outline-secondary ms-auto" @click="scrollToNow()">
        <i class="bi bi-clock me-1" aria-hidden="true"></i>Now</button>
    </div>

    <div v-if="loadingEpg || !state.epg" class="text-body-secondary py-4" role="status">
      <span class="spinner-border spinner-border-sm me-2" aria-hidden="true"></span>Loading the guide…
    </div>
    <div v-else-if="filteredChannels.length === 0" class="text-center text-body-secondary py-5">
      <template v-if="findText">Nothing in this day's guide matches “{{ programQuery.trim() }}”<template v-if="kindFilter || genreFilter"> with these filters</template>. Try another day, or the Search tab for the whole week.</template>
      <template v-else-if="filtering">Nothing in this day's guide passes these filters. <button type="button" class="btn btn-link p-0 align-baseline" @click="clearFilters()">Clear them</button></template>
      <template v-else>No channels match.</template>
    </div>
    <div v-else ref="guide" id="tvGuide" class="guide">
      <div class="guide-inner">
        <div class="guide-times">
          <div class="corner"></div>
          <div class="slot" v-for="halfHour in halfHours">{{ halfHour }}</div>
        </div>
        <div v-for="channel in filteredChannels" :key="channel.channel.id" class="guide-row">
          <div class="channel">
            <img loading="lazy" v-if="boxLogos[channel.channel.id]" class="channel-logo channel-logo-md" :src="boxLogos[channel.channel.id]"
                 :alt="channel.channel.description || channel.channel.name" :title="channelTitle(channel.channel)"/>
            <img loading="lazy" v-else class="channel-logo channel-logo-md channel-logo-plain" :src="channel.channel.image_url" :alt="channel.channel.description || channel.channel.name"
                 :title="channelTitle(channel.channel)"/>
            <span class="d-flex flex-column ms-1">
              <button type="button" class="btn btn-sm btn-link p-0 favourite" :aria-pressed="favourites.has(String(channel.channel.id))"
                      :title="favourites.has(String(channel.channel.id)) ? 'Remove from favourites' : 'Add to favourites'"
                      :aria-label="'favourite ' + channel.channel.name" @click="toggleFavourite(channel.channel)">
                <i :class="['bi', favourites.has(String(channel.channel.id)) ? 'bi-star-fill text-warning' : 'bi-star']" aria-hidden="true"></i></button>
              <button v-if="canWatch" type="button" class="btn btn-sm btn-link p-0 watch-channel" title="Watch live"
                      :aria-label="'watch ' + channel.channel.name" @click="watchChannel(channel.channel)">
                <i class="bi bi-play-circle" aria-hidden="true"></i></button>
            </span>
          </div>
          <div class="guide-programs">
            <button v-for="program in sortPrograms(channel.programs)" :key="program.program_id" type="button"
                    :class="['guide-program', 'program', {'on-now': isOnNow(program), 'recording': isRecording(program),
                             'match': isMatch(program), 'dimmed': filtering && !isMatch(program), 'current': program === currentMatch}]"
                    :style="programStyle(program)" :title="getHoverDetails(program)" :name="program.id"
                    :seriesLink="program.series_link" @click="programClicked(program, $event)">
              <div class="title"><i v-if="isRecording(program)" class="bi bi-record-circle-fill text-danger me-1"
                 :aria-label="isRecording(program) === 'S' ? 'series recording' : 'booked'"></i>{{ program.title }}</div>
              <div class="sub">{{ getTime(program.start) }}<template v-if="getDetails(program)"> · {{ getDetails(program) }}</template></div>
            </button>
          </div>
        </div>
        <div v-if="nowOffset" class="guide-now" :style="{left: 'calc(var(--chan) + ' + nowOffset + ')'}"></div>
      </div>
    </div>
    `
});
