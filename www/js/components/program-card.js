import myUtils from "../utils.js";
import myStore from "../store.js";
import myBooking from "../booking.js";
import myActions from "../actions.js";
import myWatch from "../watch.js";
import myProgrammeActions from "../programme-actions.js";
import myProgramPoster from "./program-poster.js";
import myProgrammeAbout from "./programme-about.js";

const { defineComponent } = Vue;
const utils = myUtils();
const store = myStore()
const state = store.state;
const booking = myBooking();
const actions = myActions();
const watch = myWatch();
const programmeActions = myProgrammeActions();

export default function programCard() {
    return {programElement};
}

// news and sport have no details to show (FetchTV-PVR does not match their generic titles)
const NO_DETAILS = ['news', 'sport']

/**
 * A programme from the guide: when and where it is on, the channel it records on (the best picture first, any other
 * can be chosen), whether it is booked, and buttons to watch it live, book or cancel it or its series. What TMDB says
 * about it opens below it. A search result shows one per match; the programme dialog (`dialog`) shows one, with its
 * title in the dialog's header, the details open and the whole synopsis, and is told when watching starts.
 */
const programElement = defineComponent({
    components: {'program-poster': myProgramPoster().posterElement, 'programme-about': myProgrammeAbout().aboutElement},
    props: {
        match: Object,
        dialog: Boolean
    },
    emits: ['watching'],
    setup() {
        return {'state': state, ui: actions.ui}
    },
    data() {
        // choice: the index in onBox the user picked (null: the best); about: the TMDB details are open
        return {choice: null, about: this.dialog}
    },
    computed: {
        program() { return this.match['program'] },
        // a programme from the guide grid comes with only its own channel
        program_ids() { return this.match['program_ids']?.length ? this.match['program_ids'] : [this.program.program_id] },
        epg_channels() {
            return this.match['epg_channels']?.length ? this.match['epg_channels'] : [this.program.epg_channel_id]
        },
        episodeTitle() {
            return utils.episodeLabel(this.program.series_no, this.program.episode_no, this.program.episode_title)
        },
        when() {
            const day = this.dialog ? utils.dayLabel(this.program.start) + ', ' : ''
            return day + utils.timeRange(this.program.start, this.program.end) + ' · ' +
                utils.durationLabel(this.program.end - this.program.start)
        },
        /** The guide's logos, for a programme on none of the box's channels */
        logos() {
            const seen = new Set()
            const logos = []
            const choice = store.channelChoice()
            const ids = (this.epg_channels || []).filter((id) => !choice?.hidesGuide(id))
            for (const id of ids.length ? ids : this.epg_channels || []) {
                const channel = this.guideChannel(id)
                if (channel?.image_url && !seen.has(channel.image_url)) {
                    seen.add(channel.image_url)
                    logos.push({image_url: channel.image_url, description: channel.description || ''})
                }
            }
            return logos
        },
        onBox() {
            return booking.channelsOnBox(this.program_ids, this.epg_channels)
        },
        booked() {
            return booking.status(this.program, this.program_ids)
        },
        /** The channel it records on: the one booked, else the user's pick, else the best picture */
        chosen() {
            if (this.booked.programId !== undefined) {
                const booked = this.onBox.find((o) => Number(o.programId) === Number(this.booked.programId))
                if (booked) {
                    return booked
                }
            }
            return this.onBox[this.choice ?? 0] || this.onBox[0] || null
        },
        key() {
            return booking.programKey(this.booked.programId ?? this.chosen?.programId ?? this.program.program_id)
        },
        seriesKey() {
            return booking.seriesKey(this.program.series_link)
        },
        busy() {
            return !!(this.ui.busy[this.key] || this.ui.busy[this.seriesKey])
        },
        pending() {
            return this.ui.pending[this.key] || this.ui.pending[this.seriesKey] || ''
        },
        finished() {
            return this.program.end < Date.now()
        },
        onNow() {
            const now = Date.now()
            return this.program.start <= now && now < this.program.end
        },
        hasDetails() {
            const genre = String(this.program.genre || '').trim().toLowerCase()
            return state.artworkEnabled && !NO_DETAILS.some((skipped) => genre.startsWith(skipped))
        },
        /** The channel can be changed only before anything is booked */
        canChoose() {
            return !this.booked.kind && !this.finished && !this.busy && !this.pending
        }
    },
    methods: {
        choose(i) {
            if (this.canChoose) {
                this.choice = i
            }
        },
        channelTitle(option) {
            const name = option.channel.description || option.channel.name || ''
            return [name, option.quality.label].filter(Boolean).join(', ')
        },
        record() {
            if (this.chosen) {
                booking.recordProgram(this.program, this.chosen)
            }
        },
        recordSeries() {
            if (this.chosen) {
                booking.recordSeries(this.program, this.chosen)
            }
        },
        cancelRecording() {
            return programmeActions.cancelRecording(this.program, this.booked)
        },
        cancelSeries() {
            return programmeActions.cancelSeries(this.program, this.booked)
        },
        watchLive() {
            if (this.chosen) {
                this.$emit('watching')
                return watch.watchProgram(this.program, this.chosen)
            }
        },
        guideChannel(channelId) {
            return (state.epg || []).find((c) => String(c.channel.id) === String(channelId))?.channel || null
        }
    },
    template: `
    <div :class="['item-row', dialog ? 'program-dialog' : 'list-group-item py-2']">
      <program-poster :title="program.title" :genre="program.genre" large/>
      <div class="flex-grow-1 min-w-0">
        <div class="d-flex align-items-center gap-2 min-w-0">
          <span v-if="!dialog" class="fw-semibold text-truncate">{{ program.title }}</span>
          <span v-if="booked.kind === 'S'" class="badge text-bg-danger flex-none"><i class="bi bi-collection me-1" aria-hidden="true"></i>Series</span>
          <span v-else-if="booked.kind === 'P'" class="badge text-bg-danger flex-none"><i class="bi bi-record-circle me-1" aria-hidden="true"></i>Booked</span>
        </div>
        <div v-if="episodeTitle" class="small text-truncate">{{ episodeTitle }}</div>
        <div class="small text-body-secondary">{{ when }}</div>
        <p v-if="program.synopsis" :class="['mb-0', 'mt-1', dialog ? '' : 'small text-body-secondary line-clamp-2']">{{ program.synopsis }}</p>
        <div v-if="onBox.length" class="d-flex flex-wrap gap-1 mt-2" role="radiogroup" aria-label="Record on">
          <button v-for="(option, i) in onBox" :key="option.epgChannelId" type="button" role="radio"
                  :aria-checked="option === chosen" :disabled="!canChoose && option !== chosen"
                  :class="['btn', 'btn-sm', 'p-1', 'channel-option', option === chosen ? 'btn-primary' : 'btn-outline-secondary']"
                  @click="choose(i)" :title="channelTitle(option)">
            <img class="channel-logo channel-logo-md" :src="option.channel.image_url" :alt="option.channel.name || ''">
            <span v-if="option.quality.label" class="badge channel-quality" :title="option.quality.title">{{ option.quality.label }}</span>
          </button>
        </div>
        <div v-else-if="logos.length" class="d-flex gap-1 mt-1" title="None of these channels are on the box">
          <img v-for="channel in logos.slice(0, 2)" class="channel-logo channel-logo-md channel-logo-plain" :src="channel.image_url"
               :alt="channel.description" :title="channel.description">
        </div>
        <button v-if="hasDetails && !dialog" type="button" class="btn btn-link btn-sm p-0 mt-1 text-decoration-none" @click="about = !about"
                :aria-expanded="about"><i :class="['bi', about ? 'bi-chevron-down' : 'bi-chevron-right', 'me-1']" aria-hidden="true"></i>About</button>
        <programme-about v-if="about" class="mt-1" :title="program.title" :genre="program.genre" :synopsis="program.synopsis"/>
        <div v-if="pending" class="small text-body-secondary mt-1" role="status">
          <span class="spinner-border spinner-border-sm me-1" aria-hidden="true"></span>{{ pending }}</div>
      </div>
      <div v-if="finished && dialog" class="small text-body-secondary">This programme has finished.</div>
      <div v-else-if="!finished" class="item-actions program-actions">
        <button v-if="onNow && chosen" type="button" class="btn btn-sm btn-primary text-nowrap" @click="watchLive()"
                title="Record this programme on the box and watch it here, without changing the TV's channel" aria-label="watch live">
          <i class="bi bi-broadcast" aria-hidden="true"></i> Watch live</button>
        <button v-if="!booked.kind" type="button" class="btn btn-sm btn-outline-danger text-nowrap"
                @click="record()" :disabled="busy || !!pending || !chosen"
                :title="chosen ? 'Record this programme' : 'None of its channels are on the box'" aria-label="record">
          <span v-if="ui.busy[key]" class="spinner-border spinner-border-sm" aria-hidden="true"></span>
          <i v-else class="bi bi-record-circle" aria-hidden="true"></i> Record</button>
        <button v-if="booked.kind === 'P'" type="button" class="btn btn-sm btn-outline-danger text-nowrap"
                @click="cancelRecording()" :disabled="busy || !!pending" aria-label="cancel recording">
          <span v-if="ui.busy[key]" class="spinner-border spinner-border-sm" aria-hidden="true"></span>
          <i v-else class="bi bi-x-lg" aria-hidden="true"></i> Cancel recording</button>
        <button v-if="booked.kind !== 'S' && program.series_link" type="button"
                class="btn btn-sm btn-outline-danger text-nowrap" @click="recordSeries()"
                :disabled="busy || !!pending || !chosen"
                :title="chosen ? 'Record every episode of this series' : 'None of its channels are on the box'"
                aria-label="record series">
          <span v-if="ui.busy[seriesKey]" class="spinner-border spinner-border-sm" aria-hidden="true"></span>
          <i v-else class="bi bi-collection" aria-hidden="true"></i> Record series</button>
        <button v-if="booked.kind === 'S'" type="button" class="btn btn-sm btn-outline-danger text-nowrap"
                @click="cancelSeries()" :disabled="busy || !!pending" aria-label="cancel series">
          <span v-if="ui.busy[seriesKey]" class="spinner-border spinner-border-sm" aria-hidden="true"></span>
          <i v-else class="bi bi-x-lg" aria-hidden="true"></i> Cancel series</button>
      </div>
    </div>
    `
});
