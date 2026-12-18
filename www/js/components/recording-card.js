import myUtils from "../utils.js";
import myStore from "../store.js";
import myModalPrompt from "./modal-prompt.js";
import myWatch from "../watch.js";
import myActions from "../actions.js";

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
 * ("grouped"), the show's name is in the group's heading, so the row leads with the episode.
 */
const recordingElement = defineComponent({
    props: {
        recording: Object,
        type: String,
        grouped: Boolean
    },
    setup() {
        return {ui: actions.ui}
    },
    data() {
        return {expanded: false, now: Date.now()}
    },
    computed: {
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
            if (this.type === 'stored') {
                parts.push(utils.getFileSize(this.recording.size * 1024))
            }
            return parts.join(' · ')
        },
        recordingVideoUrl() {
            return this.recording.dlna_url + '.mpg'
        },
        downloadUrl() {
            return 'download?' + new URLSearchParams({terminal_id: this.recording.terminal_id, recording_id: this.recording.id})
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
        watchClicked() {
            prompt.showModalOk('Open in VLC', prompt.helpItems['watch'])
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
    <div :class="['list-group-item', 'item-row', 'py-2', {'is-pending': pending}]">
      <img v-if="!grouped && channel" class="channel-logo channel-logo-md mt-1" :src="channel.image_url"
           :alt="channel.description || ''" :title="channel.description || ''">
      <div class="flex-grow-1 min-w-0">
        <div class="d-flex align-items-center gap-2 min-w-0">
          <span v-if="type === 'record' && recordingNow" class="badge text-bg-danger d-inline-flex align-items-center gap-1 flex-none">
            <span class="rec-dot bg-white"></span>Recording</span>
          <span v-else-if="type === 'record'" class="badge text-bg-secondary flex-none">{{ recordingStatus }}</span>
          <span class="fw-semibold text-truncate">{{ mainTitle }}</span>
        </div>
        <div v-if="subtitle" class="small text-truncate">{{ subtitle }}</div>
        <div class="small text-body-secondary">{{ details }}</div>
        <p v-if="recording.description" :class="['small', 'text-body-secondary', 'mb-0', 'mt-1', 'cursor-pointer', {'line-clamp-2': !expanded}]"
           @click="expanded = !expanded" :title="expanded ? '' : 'Show more'">{{ recording.description }}</p>
        <div v-if="pending" class="small text-body-secondary mt-1" role="status">
          <span class="spinner-border spinner-border-sm me-1" aria-hidden="true"></span>{{ pending }}</div>
      </div>
      <div class="item-actions">
        <button v-if="type === 'stored' || recordingNow" @click="playClicked()" type="button" class="btn btn-sm btn-primary"
                aria-label="watch" title="Watch"><i class="bi bi-play-fill" aria-hidden="true"></i></button>
        <a v-if="type === 'stored'" :href="downloadUrl" class="btn btn-sm btn-outline-secondary" aria-label="download"
           title="Download"><i class="bi bi-download" aria-hidden="true"></i></a>
        <button v-if="type === 'record'" @click="cancel_clicked()" type="button" class="btn btn-sm btn-outline-danger"
                :disabled="busy || !!pending" aria-label="cancel" title="Cancel this recording">
          <span v-if="busy" class="spinner-border spinner-border-sm" aria-hidden="true"></span>
          <i v-else class="bi bi-x-lg" aria-hidden="true"></i></button>
        <div v-if="type === 'stored'" class="dropdown">
          <button type="button" class="btn btn-sm btn-outline-secondary" data-bs-toggle="dropdown" aria-expanded="false"
                  aria-label="More actions" title="More" :disabled="busy || !!pending">
            <span v-if="busy" class="spinner-border spinner-border-sm" aria-hidden="true"></span>
            <i v-else class="bi bi-three-dots" aria-hidden="true"></i></button>
          <ul class="dropdown-menu dropdown-menu-end shadow-sm">
            <li><a class="dropdown-item" :href="recordingVideoUrl" @click.prevent="watchClicked()">
              <i class="bi bi-tv me-2" aria-hidden="true"></i>Open in VLC</a></li>
            <li><hr class="dropdown-divider"></li>
            <li><button type="button" class="dropdown-item text-danger" aria-label="delete" @click="delete_clicked($event)">
              <i class="bi bi-trash me-2" aria-hidden="true"></i>Delete…</button></li>
          </ul>
        </div>
      </div>
    </div>
    `
});
