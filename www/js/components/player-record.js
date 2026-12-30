import myStore from "../store.js";
import myUtils from "../utils.js";
import myActions from "../actions.js";
import myBooking from "../booking.js";
import myProgrammeActions from "../programme-actions.js";
import myWatch from "../watch.js";

const { defineComponent } = Vue;

export default function playerRecord() {
    return {
        recordElement
    };
}

const state = myStore().state;
const utils = myUtils();
const actions = myActions();
const booking = myBooking();
const programmeActions = myProgrammeActions();
const watch = myWatch();
const REWIND_SEC = 30;
// The next programme starts while the channel is still playing
const ON_NOW_MSEC = 30 * 1000;

/**
 * The player's buttons for a channel being watched: rewind, back to live, and recording the programme on it now.
 * The programme is recorded while it is watched, to rewind in; Record keeps that recording.
 */
const recordElement = defineComponent({
    props: {
        channelId: String,
        // seconds the picture is behind the broadcast
        behind: {type: Number, default: 0}
    },
    data() {
        return {program: null, state}
    },
    computed: {
        /** The box's booking of this programme, if it has one */
        booked() {
            const id = Number(this.program?.program_id)
            return (state.activeRecordings || []).find((r) => Number(r.program_id) === id) || null
        },
        /** This programme's recording was made to rewind in, so goes unless kept */
        temporary() {
            const cleanup = state.player.cleanup
            return !!(cleanup?.rewind && this.booked && Number(cleanup.program_id) === Number(this.program.program_id))
        },
        recording() {
            return this.temporary ? state.player.keep : !!this.booked
        },
        live() {
            return state.player.channel
        },
        rewound() {
            return !!state.player.rewind && !state.player.channel
        },
        canRewind() {
            return !!state.player.rewind
        },
        busy() {
            const key = booking.programKey(this.program?.program_id)
            return !!(actions.ui.busy[key] || actions.ui.pending[key])
        },
        label() {
            return this.recording ? 'Stop recording' : 'Record'
        },
        title() {
            if (!this.program) {
                return 'Nothing is listed on this channel now, so there is nothing to record'
            }
            return this.label + ': ' + this.program.title + ', to ' + utils.getTime(this.program.end)
        }
    },
    watch: {
        channelId() {
            this.program = null
            this.load()
        },
        // the channel's stream starts after this has loaded
        'state.player.src'() {
            this.buffer()
        }
    },
    methods: {
        async load() {
            const channelId = this.channelId
            try {
                const response = await utils.request('on_now', {})
                const onNow = response.ok ? (await response.json()) || {} : {}
                if (channelId === this.channelId) {
                    this.program = onNow[String(channelId)] || null
                    await this.buffer()
                }
            } catch (err) {
                console.log('Could not get what is on now: ' + err)
            }
        },
        buffer() {
            return watch.bufferChannel(this.program)
        },
        rewind() {
            return watch.rewindLive(REWIND_SEC, this.behind)
        },
        goLive() {
            watch.backToLive()
        },
        press() {
            if (this.temporary) {
                state.player.keep = !state.player.keep
                return true
            }
            if (this.booked) {
                return programmeActions.cancelRecording(this.program,
                    {terminalId: this.booked.terminal_id, programId: this.booked.program_id})
            }
            return booking.recordProgram(this.program,
                {epgChannelId: String(this.channelId), programId: this.program.program_id})
        }
    },
    mounted() {
        this.load()
        this.timer = setInterval(() => this.load(), ON_NOW_MSEC)
    },
    beforeUnmount() {
        clearInterval(this.timer)
    },
    template: `
    <div class="d-flex align-items-center gap-2">
      <button v-if="live" type="button" class="btn btn-sm btn-outline-light text-nowrap player-rewind" :disabled="!canRewind"
              :title="canRewind ? 'Back 30 seconds' : 'Rewind is ready a few seconds after a listed programme starts playing'"
              @click="rewind()"><i class="bi bi-arrow-counterclockwise me-1" aria-hidden="true"></i>30 s</button>
      <button v-if="rewound" type="button" class="btn btn-sm btn-outline-light text-nowrap player-back-live" @click="goLive()"
              title="Back to what is being broadcast now">Go live<i class="bi bi-skip-end-fill ms-1" aria-hidden="true"></i></button>
      <button type="button" :class="['btn', 'btn-sm', 'text-nowrap', 'player-record', recording ? 'btn-danger' : 'btn-outline-danger']"
              :disabled="!program || busy" :title="title" @click="press()">
        <span v-if="busy" class="spinner-border spinner-border-sm me-1" aria-hidden="true"></span>
        <i v-else :class="['bi', 'me-1', recording ? 'bi-stop-fill' : 'bi-record-fill']" aria-hidden="true"></i>{{ label }}</button>
    </div>
    `
})
