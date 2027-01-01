import myUtils from "../utils.js";
import myStore from "../store.js";
import myModalPrompt from "./modal-prompt.js";
import myWatch from "../watch.js";
import myActions from "../actions.js";
import myStreamLink from "./stream-link.js";
import myProgramPoster from "./program-poster.js";
import myProgrammeBackdrop from "./programme-backdrop.js";
import myProgrammeAbout from "./programme-about.js";

const { defineComponent } = Vue;
const prompt = myModalPrompt();
const watch = myWatch();
const utils = myUtils();
const store = myStore()
const state = store.state
const actions = myActions()

export default function recordingCard() {
    return {recordingElement};
}

/**
 * A recording on the box (type "stored") or one booked to record (type "record"). In a list grouped by show
 * ("grouped"), the show's name is in the group's heading, so the row leads with the episode. A movie or other one-off
 * there ("single") has no heading: its row says what TMDB does too, and has the columns of a show's row (.show-row), so
 * that they line up in the list.
 */
const recordingElement = defineComponent({
    components: {
        'stream-link': myStreamLink().streamLinkElement,
        'program-poster': myProgramPoster().posterElement,
        'programme-about': myProgrammeAbout().aboutElement,
        'programme-backdrop': myProgrammeBackdrop().backdropElement
    },
    props: {
        recording: Object,
        type: String,
        grouped: Boolean,
        single: Boolean
    },
    setup() {
        return {ui: actions.ui}
    },
    data() {
        return {expanded: false, now: Date.now()}
    },
    computed: {
        episodeAsked() {
            const {season, episode, episode_title, description} = this.recording
            return {season, episode, subtitle: episode_title, description}
        },
        episode() {
            return utils.episodeLabel(this.recording.season, this.recording.episode, this.recording.episode_title)
        },
        // kept for the delete confirmation and older callers
        recordingTitle() {
            return this.episode
        },
        mainTitle() {
            return this.grouped ? (this.episode || this.recording.name) : this.recording.name
        },
        subtitle() {
            return this.grouped ? '' : this.episode
        },
        details() {
            const parts = [utils.dayLabel(this.recording.record_start) + ', ' + utils.getTime(this.recording.record_start),
                utils.durationLabel(this.recording.record_end - this.recording.record_start)]
            if (this.single) {
                parts.push(this.channel?.description || this.channel?.name)  // a phone has no room for its logo
            } else if (this.type === 'stored') {
                parts.push(this.size)
            }
            return parts.filter(Boolean).join(' · ')
        },
        size() {
            return utils.getFileSize(this.recording.size * 1024)
        },
        downloadUrl() {
            return 'download?' + new URLSearchParams({terminal_id: this.recording.terminal_id, recording_id: this.recording.id})
        },
        /** How far this has been watched, as a percentage, or null if it has not been played */
        watched() {
            const found = this.type === 'stored' && state.played.find((p) =>
                p.terminal_id === this.recording.terminal_id && p.recording_id === String(this.recording.id))
            if (!found) {
                return null
            }
            // one saved by an older version has no length: go by the booked times
            const length = found.duration || (this.recording.record_end - this.recording.record_start) / 1000  // times are in ms
            return length > 0 ? Math.min(100, Math.round(100 * found.position / length)) : null
        },
        recordingNow() {
            return this.type === 'record' && this.now >= this.recording.record_start && this.now <= this.recording.record_end
        },
        recordingStatus() {
            if (this.recordingNow) {
                return 'Recording'
            }
            return utils.dayLabel(this.recording.program_start) === 'Today' ? 'Today' : 'Scheduled'
        },
        box() {
            return store.getBox(this.recording.terminal_id)
        },
        channel() {
            return this.box?.channels?.[this.recording.channel_id] || null
        },
        key() {
            return (this.type === 'stored' ? 'delete:' : 'cancel:') + this.recording.terminal_id + ':' +
                (this.type === 'stored' ? this.recording.id : this.recording.program_id)
        },
        busy() {
            return !!this.ui.busy[this.key]
        },
        pending() {
            return this.ui.pending[this.key] || ''
        }
    },
    methods: {
        playClicked() {
            watch.watchRecording(this.recording)
        },
        async cancel_clicked() {
            const recording = this.recording
            const yes = await prompt.confirmAction({title: 'Cancel this recording?',
                text: '<b>' + utils.escapeHtml(recording.name) + '</b> ' + utils.escapeHtml(this.episode) +
                    '<br>' + utils.escapeHtml(this.details), confirm: 'Cancel recording'})
            if (!yes) {
                return
            }
            const ok = await actions.act(this.key, 'cancel_recording',
                {terminal_id: recording.terminal_id, program_id: recording.program_id},
                {failure: 'Could not cancel the recording'})
            if (ok) {
                const gone = await actions.waitFor(this.key, 'Cancelling…', () =>
                    !(state.activeRecordings || []).some((r) => r.program_id === recording.program_id),
                    {late: 'The box has not yet confirmed cancelling ' + recording.name})
                if (gone) {
                    actions.toast('Recording cancelled: ' + recording.name)
                }
            }
        },
        async delete_clicked(e) {
            e?.preventDefault()
            const recording = this.recording
            const yes = await prompt.confirmAction({title: 'Delete this recording?',
                text: 'Are you sure you want to delete:<br><b>' + utils.escapeHtml(recording.name) + '</b>' +
                    (this.episode ? ' ' + utils.escapeHtml(this.episode) : '') + '?', confirm: 'Delete recording'})
            if (!yes) {
                return
            }
            const ok = await actions.act(this.key, 'delete_recording',
                {terminal_id: recording.terminal_id, recording_id: recording.id},
                {failure: 'Could not delete the recording'})
            if (ok) {
                const gone = await actions.waitFor(this.key, 'Deleting…', () =>
                    !state.recordings.some((r) => r.id === recording.id && !r.pending_delete),
                    {late: 'The box has not yet confirmed deleting ' + recording.name})
                if (gone) {
                    actions.toast('Deleted: ' + recording.name + (this.episode ? ' (' + this.episode + ')' : ''))
                }
            }
        },
        tick() {
            this.now = Date.now()
        }
    },
    mounted() {
        if (this.type === 'record') {
            this.timer = setInterval(this.tick, 30000)
        }
    },
    beforeUnmount() {
        clearInterval(this.timer)
    },
    template: `
    <div :class="['list-group-item', 'item-row', 'py-2', {'has-backdrop': !grouped, 'is-pending': pending}]">
      <i v-if="single" class="bi bi-film text-body-secondary" aria-hidden="true"></i>
      <div class="recording-art">
        <program-poster :title="recording.name" :picture="recording.picture" :episode="episodeAsked"/>
      </div>
      <div class="flex-grow-1 min-w-0">
        <div class="d-flex align-items-center gap-2 min-w-0">
          <span v-if="type === 'record' && recordingNow" class="badge text-bg-danger d-inline-flex align-items-center gap-1 flex-none">
            <span class="rec-dot bg-white"></span>Recording</span>
          <span v-else-if="type === 'record'" class="badge text-bg-secondary flex-none">{{ recordingStatus }}</span>
          <span class="fw-semibold text-truncate">{{ mainTitle }}</span>
        </div>
        <div v-if="subtitle" class="small text-truncate">{{ subtitle }}</div>
        <div class="d-flex align-items-center gap-2 small text-body-secondary">
          <span>{{ details }}</span>
        </div>
        <div v-if="watched !== null" class="d-flex align-items-center gap-2 small text-body-secondary watched">
          <div class="progress flex-grow-1" style="height: 0.35rem; max-width: 14rem;" role="progressbar" aria-label="How far watched"
               :aria-valuenow="watched" aria-valuemin="0" aria-valuemax="100">
            <div class="progress-bar" :style="{width: watched + '%'}"></div>
          </div>
          <span>{{ watched === 100 ? 'Watched' : watched + '% watched' }}</span>
        </div>
        <programme-about v-if="single" :title="recording.name" :synopsis="recording.description" fold class="mt-1">
          <p v-if="recording.description" :class="['text-body-secondary', 'mb-0', 'mt-1', 'cursor-pointer', {'line-clamp-2': !expanded}]"
             @click="expanded = !expanded" :title="expanded ? '' : 'Show more'">{{ recording.description }}</p>
        </programme-about>
        <p v-else-if="recording.description" :class="['small', 'text-body-secondary', 'mb-0', 'mt-1', 'cursor-pointer', {'line-clamp-2': !expanded}]"
           @click="expanded = !expanded" :title="expanded ? '' : 'Show more'">{{ recording.description }}</p>
        <div v-if="pending" class="small text-body-secondary mt-1" role="status">
          <span class="spinner-border spinner-border-sm me-1" aria-hidden="true"></span>{{ pending }}</div>
      </div>
      <div :class="single ? 'show-stats' : 'flex-shrink-0'">
        <div v-if="single" class="d-flex gap-2">
          <img v-if="channel" class="channel-logo channel-logo-md d-none d-sm-block" :src="channel.image_url"
               :alt="channel.description || channel.name" :title="channel.description || channel.name">
          <div class="show-stats">
            <span class="badge rounded-pill text-bg-primary">1 recording</span>
            <span class="small fw-semibold">{{ size }}</span>
          </div>
        </div>
        <div class="item-actions">
        <button v-if="type === 'stored' || recordingNow" @click="playClicked()" type="button" class="btn btn-sm btn-primary"
                aria-label="watch" title="Watch"><i class="bi bi-play-fill" aria-hidden="true"></i></button>
        <stream-link v-if="type === 'stored' || recordingNow" :terminal-id="recording.terminal_id" :recording-id="recording.id"
                     class="btn btn-sm btn-outline-secondary"></stream-link>
        <a v-if="type === 'stored'" :href="downloadUrl" class="btn btn-sm btn-outline-secondary" aria-label="download"
           title="Download"><i class="bi bi-download" aria-hidden="true"></i></a>
        <button v-if="type === 'record'" @click="cancel_clicked()" type="button" class="btn btn-sm btn-outline-danger"
                :disabled="busy || !!pending" aria-label="cancel" title="Cancel this recording">
          <span v-if="busy" class="spinner-border spinner-border-sm" aria-hidden="true"></span>
          <i v-else class="bi bi-x-lg" aria-hidden="true"></i></button>
        <button v-if="type === 'stored'" @click="delete_clicked($event)" type="button" class="btn btn-sm btn-outline-danger"
                :disabled="busy || !!pending" aria-label="delete" title="Delete this recording">
          <span v-if="busy" class="spinner-border spinner-border-sm" aria-hidden="true"></span>
          <i v-else class="bi bi-trash" aria-hidden="true"></i></button>
        </div>
        <img v-if="channel && !single" class="channel-logo channel-logo-md recording-channel mt-2" :src="channel.image_url"
             :alt="channel.description || channel.name" :title="channel.description || channel.name">
      </div>
      <programme-backdrop v-if="!grouped" :title="recording.name"/>
    </div>
    `
});
