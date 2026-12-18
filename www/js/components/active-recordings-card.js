import myUtils from "../utils.js";
import myRecordingElement from "./recording-card.js";

const { defineComponent } = Vue;
const utils = myUtils();
const recordingElement = myRecordingElement().recordingElement

export default function activeRecordingsCard() {
    return {recordingsElement};
}

/** The recordings booked on the box, soonest first and grouped by day. With a limit, only the next few. */
const recordingsElement = defineComponent({
    props: {
        recordings: Array,
        title: {type: String, default: 'Scheduled recordings'},
        limit: {type: Number, default: 0},
        linkToScheduled: Boolean
    },
    components: {
        'recording-item': recordingElement
    },
    computed: {
        sorted() {
            return [...(this.recordings || [])].sort((a, b) => a.record_start - b.record_start)
        },
        shown() {
            return this.limit ? this.sorted.slice(0, this.limit) : this.sorted
        },
        days() {
            const days = []
            for (const recording of this.shown) {
                const label = utils.dayLabel(recording.record_start)
                if (days.length === 0 || days.at(-1).label !== label) {
                    days.push({label, recordings: []})
                }
                days.at(-1).recordings.push(recording)
            }
            return days
        },
        more() {
            return this.sorted.length - this.shown.length
        }
    },
    methods: {
        openScheduled() {
            const button = document.getElementById('scheduled-tab')
            if (button) {
                bootstrap.Tab.getOrCreateInstance(button).show()
            }
        }
    },
    template: `
    <div class="card shadow-sm h-100">
      <div class="card-header bg-transparent d-flex align-items-center gap-2">
        <i class="bi bi-calendar-event" aria-hidden="true"></i>
        <h2 class="h6 mb-0 flex-grow-1">{{ title }}</h2>
        <span v-if="recordings" class="badge rounded-pill text-bg-secondary">{{ sorted.length }}</span>
      </div>
      <div v-if="!recordings" class="card-body text-body-secondary" role="status">
        <span class="spinner-border spinner-border-sm me-2" aria-hidden="true"></span>Loading…
      </div>
      <div v-else-if="sorted.length === 0" class="card-body text-body-secondary">
        Nothing is booked to record. Find a programme in the Guide or Search to record it.
      </div>
      <div v-else class="list-group list-group-flush">
        <template v-for="day in days" :key="day.label">
          <div class="list-group-item bg-body-tertiary small text-uppercase text-body-secondary py-1">{{ day.label }}</div>
          <recording-item v-for="recording in day.recordings" :key="recording.program_id" :recording="recording" type="record"/>
        </template>
      </div>
      <div v-if="linkToScheduled && more > 0" class="card-footer bg-transparent">
        <button type="button" class="btn btn-link btn-sm p-0" @click="openScheduled()">
          {{ more }} more scheduled <i class="bi bi-arrow-right" aria-hidden="true"></i></button>
      </div>
    </div>
    `
});
