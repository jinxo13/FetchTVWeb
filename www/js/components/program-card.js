import myUtils from "../utils.js";
import myStore from "../store.js";
import myProgramRecord from "./program-record-card.js";
import myBooking from "../booking.js";
import myActions from "../actions.js";
import myProgramPoster from "./program-poster.js";

const { defineComponent } = Vue;
const utils = myUtils();
const store = myStore()
const state = store.state;
const programRecord = myProgramRecord();
const booking = myBooking();
const actions = myActions();

export default function programCard() {
    return {programElement};
}

/** A programme found in the guide: when and where it is on, whether it is booked, and a button to book it */
const programElement = defineComponent({
    components: {'program-poster': myProgramPoster().posterElement},
    props: {
        match: Object
    },
    setup() {
        return {'state': state, ui: actions.ui}
    },
    computed: {
        program() { return this.match['program'] },
        program_ids() { return this.match['program_ids'] },
        epg_channels() { return this.match['epg_channels'] },
        episodeTitle() {
            return utils.episodeLabel(this.program.series_no, this.program.episode_no, this.program.episode_title)
        },
        when() {
            return utils.timeRange(this.program.start, this.program.end) + ' · ' +
                utils.durationLabel(this.program.end - this.program.start)
        },
        logos() {
            // the box's logo (as on the Channels page) where the box has the channel, else the guide's own
            const seen = new Set()
            const logos = []
            const choice = store.channelChoice()
            const onBox = booking.boxChannelsByEpgId()
            const ids = (this.epg_channels || []).filter((id) => !choice?.hidesGuide(id))
            for (const id of ids.length ? ids : this.epg_channels || []) {
                const channel = this.guideChannel(id)
                const boxLogo = onBox[String(id)]?.image_url
                const url = boxLogo || channel?.image_url
                if (url && !seen.has(url)) {
                    seen.add(url)
                    logos.push({image_url: url, description: channel?.description || onBox[String(id)]?.description || '',
                        plain: !boxLogo})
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
        key() {
            return booking.programKey(this.onBox[0]?.programId ?? this.program.program_id)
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
        }
    },
    methods: {
        programClicked(e) {
            e?.preventDefault()
            programRecord.showModal(this.match);
        },
        record() {
            booking.recordProgram(this.program, this.onBox[0])
        },
        recordSeries() {
            booking.recordSeries(this.program, this.onBox[0])
        },
        guideChannel(channelId) {
            return (state.epg || []).find((c) => String(c.channel.id) === String(channelId))?.channel || null
        }
    },
    template: `
    <div class="list-group-item list-group-item-action item-row py-2 cursor-pointer" @click="programClicked($event)">
      <program-poster :title="program.title" :genre="program.genre" large/>
      <div class="flex-grow-1 min-w-0">
        <div class="d-flex align-items-center gap-2 min-w-0">
          <span class="fw-semibold text-truncate">{{ program.title }}</span>
          <span v-if="booked.kind === 'S'" class="badge text-bg-danger flex-none"><i class="bi bi-collection me-1" aria-hidden="true"></i>Series</span>
          <span v-else-if="booked.kind === 'P'" class="badge text-bg-danger flex-none"><i class="bi bi-record-circle me-1" aria-hidden="true"></i>Booked</span>
        </div>
        <div v-if="episodeTitle" class="small text-truncate">{{ episodeTitle }}</div>
        <div class="small text-body-secondary">{{ when }}</div>
        <p v-if="program.synopsis" class="small text-body-secondary mb-0 mt-1 line-clamp-2">{{ program.synopsis }}</p>
        <div v-if="logos.length" class="d-flex gap-1 mt-1">
          <img v-for="channel in logos.slice(0, 2)" :class="['channel-logo', 'channel-logo-md', {'channel-logo-plain': channel.plain}]" :src="channel.image_url"
               :alt="channel.description || ''" :title="channel.description || ''">
        </div>
        <div v-if="pending" class="small text-body-secondary mt-1" role="status">
          <span class="spinner-border spinner-border-sm me-1" aria-hidden="true"></span>{{ pending }}</div>
      </div>
      <div class="item-actions" @click.stop>
        <button v-if="!booked.kind && !finished" type="button" class="btn btn-sm btn-outline-danger text-nowrap"
                @click="record()" :disabled="busy || !!pending || onBox.length === 0"
                :title="onBox.length ? 'Record this programme' : 'None of its channels are on the box'" aria-label="record">
          <span v-if="ui.busy[key]" class="spinner-border spinner-border-sm" aria-hidden="true"></span>
          <i v-else class="bi bi-record-circle" aria-hidden="true"></i> Record</button>
        <button v-if="booked.kind !== 'S' && !finished && program.series_link" type="button"
                class="btn btn-sm btn-outline-danger text-nowrap" @click="recordSeries()"
                :disabled="busy || !!pending || onBox.length === 0"
                :title="onBox.length ? 'Record every episode of this series' : 'None of its channels are on the box'"
                aria-label="record series">
          <span v-if="ui.busy[seriesKey]" class="spinner-border spinner-border-sm" aria-hidden="true"></span>
          <i v-else class="bi bi-collection" aria-hidden="true"></i> Record series</button>
      </div>
    </div>
    `
});
