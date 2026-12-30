import myStore from "../store.js";
import myUtils from "../utils.js";
import myActions from "../actions.js";
import myBooking from "../booking.js";
import myProgrammeActions from "../programme-actions.js";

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
// The next programme starts while the channel is still playing
const ON_NOW_MSEC = 30 * 1000;

/** The player's button for a channel being watched: records the programme on it now, or stops that recording */
const recordElement = defineComponent({
    props: {
        channelId: String
    },
    data() {
        return {program: null}
    },
    computed: {
        /** The box's booking of this programme, if it has one */
        booked() {
            const id = Number(this.program?.program_id)
            return (state.activeRecordings || []).find((r) => Number(r.program_id) === id) || null
        },
        busy() {
            const key = booking.programKey(this.program?.program_id)
            return !!(actions.ui.busy[key] || actions.ui.pending[key])
        },
        label() {
            return this.booked ? 'Stop recording' : 'Record'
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
                }
            } catch (err) {
                console.log('Could not get what is on now: ' + err)
            }
        },
        press() {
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
    <button type="button" :class="['btn', 'btn-sm', 'text-nowrap', 'player-record', booked ? 'btn-danger' : 'btn-outline-danger']"
            :disabled="!program || busy" :title="title" @click="press()">
      <span v-if="busy" class="spinner-border spinner-border-sm me-1" aria-hidden="true"></span>
      <i v-else :class="['bi', 'me-1', booked ? 'bi-stop-fill' : 'bi-record-fill']" aria-hidden="true"></i>{{ label }}</button>
    `
})
