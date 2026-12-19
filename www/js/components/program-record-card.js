import myUtils from "../utils.js";
import myStore from "../store.js";
import myModalPrompt from "./modal-prompt.js";
import myBooking from "../booking.js";
import myActions from "../actions.js";
import myWatch from "../watch.js";
import myProgramPoster from "./program-poster.js";
import myProgrammeAbout from "./programme-about.js";

const { defineComponent } = Vue;
const prompt = myModalPrompt();
const utils = myUtils();
const store = myStore()
const state = store.state;
const booking = myBooking();
const actions = myActions();
const watch = myWatch();

export default function programRecordCard() {
    return {programRecordElement, showModal};
}

/** Opens the dialog for a programme: {program, program_ids, epg_channels} (one programme id per channel it is on) */
function showModal(match) {
    state.selectedProgram = match;
    utils.sleep(50).then(() => {
        bootstrap.Modal.getOrCreateInstance(document.getElementById("guideModal")).show()
    })
}

const programRecordElement = defineComponent({
    components: {'program-poster': myProgramPoster().posterElement, 'programme-about': myProgrammeAbout().aboutElement},
    setup() {
        return {'state': state, ui: actions.ui}
    },
    data() {
        return {
            programIndex: 0
        }
    },
    watch: {
        'state.selectedProgram'() {
            this.programIndex = 0
        }
    },
    computed: {
        selectedProgram() {
            return state.selectedProgram ? state.selectedProgram['program'] : false;
        },
        channels() {
            return state.selectedProgram['epg_channels'] || [];
        },
        program_ids() {
            return state.selectedProgram['program_ids'] || [];
        },
        onBox() {
            const onBox = booking.channelsOnBox(this.program_ids, this.channels)
            if (onBox.length === 0 && this.selectedProgram?.epg_channel_id) {
                // from the guide grid: the programme knows its own channel
                return booking.channelsOnBox([this.selectedProgram.program_id], [this.selectedProgram.epg_channel_id])
            }
            return onBox
        },
        chosen() {
            return this.onBox[this.programIndex] || this.onBox[0] || null
        },
        booked() {
            return booking.status(this.selectedProgram, this.program_ids.length ? this.program_ids : [this.selectedProgram.program_id])
        },
        programKey() {
            return booking.programKey(this.booked.programId ?? this.chosen?.programId ?? this.selectedProgram.program_id)
        },
        seriesKey() {
            return booking.seriesKey(this.selectedProgram.series_link)
        },
        busy() {
            return !!(this.ui.busy[this.programKey] || this.ui.busy[this.seriesKey])
        },
        pending() {
            return this.ui.pending[this.programKey] || this.ui.pending[this.seriesKey] || ''
        },
        finished() {
            return this.selectedProgram.end < Date.now()
        },
        /** On now, so it can be watched: recorded on one of the box's channels and played as it is made */
        onNow() {
            const now = Date.now()
            return this.selectedProgram.start <= now && now < this.selectedProgram.end
        },
        episodeTitle() {
            const program = this.selectedProgram
            return utils.episodeLabel(program.series_no, program.episode_no, program.episode_title)
        },
        timeDetails() {
            const program = this.selectedProgram
            return utils.dayLabel(program.start) + ', ' + utils.timeRange(program.start, program.end) + ' · ' +
                utils.durationLabel(program.end - program.start)
        }
    },
    methods: {
        watchLive() {
            if (!this.chosen) {
                return
            }
            bootstrap.Modal.getInstance(document.getElementById('guideModal'))?.hide()
            return watch.watchProgram(this.selectedProgram, this.chosen)
        },
        isRecording() {
            return this.booked.kind
        },
        recordProgram() {
            if (this.chosen) {
                booking.recordProgram(this.selectedProgram, this.chosen)
            }
        },
        recordSeries() {
            if (this.chosen) {
                booking.recordSeries(this.selectedProgram, this.chosen)
            }
        },
        async cancelRecording() {
            const program = this.selectedProgram
            const yes = await prompt.confirmAction({title: 'Cancel this recording?',
                text: '<b>' + utils.escapeHtml(program.title) + '</b><br>' + utils.escapeHtml(this.timeDetails),
                confirm: 'Cancel recording'})
            if (yes) {
                booking.cancelProgram(program, {terminalId: this.booked.terminalId, programId: this.booked.programId})
            }
        },
        async cancelSeries() {
            const program = this.selectedProgram
            const yes = await prompt.confirmAction({title: 'Stop recording this series?',
                text: 'Future episodes of <b>' + utils.escapeHtml(program.title) + '</b> will not be recorded. ' +
                    'Recordings already made are kept.', confirm: 'Cancel series'})
            if (yes) {
                booking.cancelSeries(program.title, {terminalId: this.booked.terminalId, seriesLink: program.series_link,
                    programId: this.booked.programId || program.program_id})
            }
        }
    },
    template: `
    <div v-if="this.selectedProgram" class="modal fade" id="guideModal" tabindex="-1" aria-labelledby="guideModalLabel" aria-hidden="true">
      <div class="modal-dialog modal-dialog-centered modal-dialog-scrollable">
        <div class="modal-content border-0 shadow">
          <div class="modal-header align-items-start">
            <div class="min-w-0">
              <h5 class="modal-title" id="guideModalLabel">{{ selectedProgram.title }}</h5>
              <div v-if="episodeTitle" class="text-body-secondary">{{ episodeTitle }}</div>
            </div>
            <button type="button" class="btn-close" data-bs-dismiss="modal" aria-label="Close"></button>
          </div>
          <div class="modal-body d-flex gap-3">
            <program-poster :title="selectedProgram.title" :genre="selectedProgram.genre" large/>
            <div class="flex-grow-1 min-w-0">
              <div class="d-flex flex-wrap align-items-center gap-2 mb-2">
                <span class="text-body-secondary"><i class="bi bi-clock me-1" aria-hidden="true"></i>{{ timeDetails }}</span>
                <span v-if="booked.kind === 'S'" class="badge text-bg-danger"><i class="bi bi-collection me-1" aria-hidden="true"></i>Series recording</span>
                <span v-else-if="booked.kind === 'P'" class="badge text-bg-danger"><i class="bi bi-record-circle me-1" aria-hidden="true"></i>Booked</span>
              </div>
              <p v-if="selectedProgram.synopsis" class="mb-3">{{ selectedProgram.synopsis }}</p>
              <programme-about :title="selectedProgram.title" :genre="selectedProgram.genre" :synopsis="selectedProgram.synopsis"/>

              <div v-if="onBox.length > 1 && !booked.kind" class="mb-2">
                <div class="small text-body-secondary mb-1">Record on</div>
                <div class="d-flex flex-wrap gap-2" role="radiogroup" aria-label="Channel">
                  <button v-for="(option, i) in onBox" type="button" role="radio" :aria-checked="i === programIndex"
                          :class="['btn', 'btn-sm', 'p-1', i === programIndex ? 'btn-primary' : 'btn-outline-secondary']"
                          @click="programIndex = i" :title="option.channel.description || option.channel.name">
                    <img class="channel-logo channel-logo-md" :src="option.channel.image_url" :alt="option.channel.name">
                  </button>
                </div>
              </div>
              <div v-else-if="chosen" class="small text-body-secondary d-flex align-items-center gap-2">
                <img class="channel-logo channel-logo-sm" :src="chosen.channel.image_url" alt="">{{ chosen.channel.description || chosen.channel.name }}
              </div>
              <div v-if="onBox.length === 0" class="alert alert-secondary small mb-0 mt-2">
                None of this programme's channels are on the box, so it cannot be recorded.</div>
              <div v-if="pending" class="small text-body-secondary mt-2" role="status">
                <span class="spinner-border spinner-border-sm me-1" aria-hidden="true"></span>{{ pending }}</div>
            </div>
          </div>
          <div class="modal-footer">
            <button v-if="onNow && chosen" @click="watchLive()" type="button" class="btn btn-primary me-auto"
                    title="Record this programme on the box and watch it here, without changing the TV's channel">
              <i class="bi bi-broadcast me-1" aria-hidden="true"></i>Watch live</button>
            <template v-if="!finished">
              <button v-if="!['P', 'S'].includes(booked.kind)" @click="recordProgram()" type="button" class="btn btn-danger"
                      :disabled="busy || !!pending || !chosen">
                <span v-if="ui.busy[programKey]" class="spinner-border spinner-border-sm me-1" aria-hidden="true"></span>
                <i v-else class="bi bi-record-circle me-1" aria-hidden="true"></i>Record</button>
              <button v-if="booked.kind === 'P'" @click="cancelRecording()" type="button" class="btn btn-outline-danger"
                      :disabled="busy || !!pending">
                <span v-if="ui.busy[programKey]" class="spinner-border spinner-border-sm me-1" aria-hidden="true"></span>Cancel recording</button>
              <button v-if="booked.kind !== 'S' && selectedProgram.series_link" @click="recordSeries()" type="button"
                      class="btn btn-outline-danger" :disabled="busy || !!pending || !chosen">
                <span v-if="ui.busy[seriesKey]" class="spinner-border spinner-border-sm me-1" aria-hidden="true"></span>
                <i v-else class="bi bi-collection me-1" aria-hidden="true"></i>Record series</button>
              <button v-if="booked.kind === 'S'" @click="cancelSeries()" type="button" class="btn btn-outline-danger"
                      :disabled="busy || !!pending">
                <span v-if="ui.busy[seriesKey]" class="spinner-border spinner-border-sm me-1" aria-hidden="true"></span>Cancel series</button>
            </template>
            <span v-else class="text-body-secondary small me-auto">This programme has finished.</span>
            <button type="button" class="btn btn-secondary" data-bs-dismiss="modal">Close</button>
          </div>
        </div>
      </div>
    </div>
    `
});
