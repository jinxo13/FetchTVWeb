import myUtils from "../utils.js";
import myStore from "../store.js";
import myModalPrompt from "./modal-prompt.js";
import myBooking from "../booking.js";
import myActions from "../actions.js";
import myProgramPoster from "./program-poster.js";

const { defineComponent } = Vue;
const prompt = myModalPrompt();
const utils = myUtils();
const store = myStore()
const booking = myBooking();
const actions = myActions();

export default function seriesCard() {
    return {seriesItemElement};
}

/** A series the box records, with a button to stop recording it */
const seriesItemElement = defineComponent({
    components: {'program-poster': myProgramPoster().posterElement},
    props: {
        series: Object
    },
    setup() {
        return {ui: actions.ui}
    },
    computed: {
        box() {
            return store.getBox(this.series.terminal_id)
        },
        channel() {
            return Object.values(this.box?.channels || {}).find((c) => c.id === this.series.channel_id) || null
        },
        lastRecorded() {
            if (!this.series.latest_episode && !this.series.latest_season) {
                return 'Nothing recorded yet'
            }
            return 'Last recorded ' + utils.episodeLabel(this.series.latest_season, this.series.latest_episode, '')
        },
        key() {
            return booking.seriesKey(this.series.id)
        },
        busy() {
            return !!this.ui.busy[this.key]
        },
        pending() {
            return this.ui.pending[this.key] || ''
        }
    },
    methods: {
        async cancel_clicked() {
            const series = this.series
            const yes = await prompt.confirmAction({title: 'Stop recording this series?',
                text: 'Future episodes of <b>' + utils.escapeHtml(series.name) + '</b> will not be recorded. ' +
                    'Recordings already made are kept.', confirm: 'Cancel series'})
            if (yes) {
                booking.cancelSeries(series.name, {terminalId: series.terminal_id, seriesLink: series.id})
            }
        }
    },
    template: `
    <div :class="['list-group-item', 'item-row', 'align-items-center', 'py-2', {'is-pending': pending}]">
      <program-poster :title="series.name"/>
      <div class="flex-grow-1 min-w-0">
        <div class="fw-semibold text-truncate">{{ series.name }}</div>
        <div class="small text-body-secondary">{{ lastRecorded }}</div>
        <img v-if="channel" class="channel-logo channel-logo-md d-block mt-1" :src="channel.image_url"
             :alt="channel.description || channel.name" :title="channel.description || channel.name">
        <div v-if="pending" class="small text-body-secondary" role="status">
          <span class="spinner-border spinner-border-sm me-1" aria-hidden="true"></span>{{ pending }}</div>
      </div>
      <button @click="cancel_clicked()" type="button" class="btn btn-sm btn-outline-danger flex-none" :disabled="busy || !!pending"
              aria-label="cancel" title="Stop recording this series">
        <span v-if="busy" class="spinner-border spinner-border-sm" aria-hidden="true"></span>
        <i v-else class="bi bi-x-lg" aria-hidden="true"></i></button>
    </div>
    `
});
