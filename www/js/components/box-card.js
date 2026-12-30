import myStore from "../store.js";
import myModalPrompt from "./modal-prompt.js";
import myActiveRecordingsElement from "./active-recordings-card.js";
import myUtils from "../utils.js";
import myActions from "../actions.js";
import myChannelElement from "./modal-channels.js";
import myWatch from "../watch.js";
import myProgramPoster from "./program-poster.js";
import myLiveNow from "./live-now.js";

export default function boxCard() {
    return {
        boxElement
    };
}

const utils = myUtils()
const actions = myActions()
const channelElement = myChannelElement().channelElement
const prompt = myModalPrompt()
const watch = myWatch()
const activeRecordingsElement = myActiveRecordingsElement().recordingsElement;

const { defineComponent } = Vue;

  let store = myStore();
  let state = store.state;

  const boxElement = defineComponent({
    props: {
        box: Object
    },
    setup() {
        return {'state': state, ui: actions.ui}
    },
    data() {
      return {
        lastMessage: "None",
        filteredChannels: [],
        channels: [],
      }
    },
    components: {
        'modal-channels': channelElement,
        'active-recordings-card': activeRecordingsElement,
        'program-poster': myProgramPoster().posterElement,
        'live-now': myLiveNow().liveElement
    },
    methods: {
        tunerIcon(tuner) {
            if (!tuner) {
                return 'bi-check-circle text-success'
            }
            return tuner.use === 'Recording' ? 'bi-record-circle text-danger' : 'bi-play-circle text-primary'
        },
        tunerTitle(tuner) {
            return tuner ? [tuner.use || 'In use', tuner.channels?.join(', ')].filter(Boolean).join(': ') : 'Free'
        },
        getTime: utils.getTime,
        getData: utils.getData,
        displayData: utils.displayData,
        watchClicked() {
            // Live TV: record the current program and play the recording as it is made
            return watch.watchLive(this.box)
        },
        remoteClicked(btn) {
            if (!this.box) {
                return
            }
            if (btn === 'channel') {
                bootstrap.Modal.getOrCreateInstance(document.getElementById(this.channelsId)).show();
                return
            }
            const key = btn === 'play' || btn === 'pause' ? 'PlayPause' : btn.charAt(0).toUpperCase() + btn.slice(1)
            return actions.act(this.remoteKey(btn), 'send_remote_key', {'terminal_id': this.box.terminal_id, 'remote_key': key},
                {failure: 'The box did not take the ' + btn + ' key'})
        },
        /** Standby or wake. Asks first if the TV is showing something, then waits for the box to report it. */
        async powerClicked() {
            if (!this.box) {
                return
            }
            const terminalId = this.box.terminal_id
            const want = !this.standby
            if (want && this.watching) {
                const yes = await prompt.confirmAction({title: 'Put the box in standby?',
                    text: 'The TV is showing <b>' + utils.escapeHtml(this.currentProgramTitle) + '</b>. Standby turns the ' +
                        'picture off for anyone watching.<br>Scheduled recordings still happen.',
                    confirm: 'Standby', dismiss: 'Leave it on', danger: false})
                if (!yes) {
                    return
                }
            }
            const key = this.remoteKey('power')
            const ok = await actions.act(key, 'set_standby', {terminal_id: terminalId, standby: String(want)},
                {failure: want ? 'Could not put the box in standby' : 'Could not wake the box'})
            if (!ok) {
                return
            }
            const done = await actions.waitFor(key, want ? 'Going to standby…' : 'Waking up…',
                () => !!store.getBox(terminalId)?.is_in_standby === want,
                {late: 'The box has not yet reported that it is ' + (want ? 'in standby' : 'awake')})
            if (done) {
                actions.toast(want ? 'The box is in standby. Scheduled recordings still happen.' : 'The box is awake')
            }
        },
        remoteKey(btn) {
            return 'remote:' + this.box.terminal_id + ':' + btn
        },
        remoteBusy(btn) {
            return !!this.ui.busy[this.remoteKey(btn)]
        },
        checkDisabled(btn) {
            if (!this.box) {
                return
            }
            // The server sends the play state in upper case (LIVE, PLAYING, PAUSED, IDLE)
            let playState = String(this.box.state.play_state).toLowerCase();
            if (playState == 'idle') {
                return true;
            }
            switch(btn) {
                case 'play': return ['live', 'playing'].includes(playState);
                case 'pause': return ['paused'].includes(playState);
                case 'stop': return ['live'].includes(playState);
            }
            return false
        },
        getBtnImageName(btn) {
            const icons = {channel: 'list-ol', pause: 'pause-fill', play: 'play-fill', stop: 'stop-fill', record: 'record-fill',
                power: 'power'}
            return icons[btn] || btn
        }
    },
    computed: {
        currentProgramTitle() {
            return (this.box.current_program.title) ? this.box.current_program.title : 'No current program'
         },
        currentProgramDetail() {
            return (this.box.current_program.title) ? this.getTime(this.box.current_program.start) + ' - '
             + this.getTime(this.box.current_program.end) : ''
        },
        currentEpisode() {
            const program = this.box.current_program || {}
            return program.title ? utils.episodeLabel(program.series_no, program.episode_no, program.episode_title) : ''
        },
        channelsId() {
            return 'channels' + this.box.ip_address.replaceAll('.', '_')
        },
        current_channel() {
            return this.box?.channels?.[Number(this.box.state.channel_id)] || false
        },
        boxVersions() {
            const {sui_version, api_version} = this.box || {}
            return [sui_version && 'UI ' + sui_version, api_version != null && 'API ' + api_version].filter(Boolean).join(' · ')
        },
        accountRelease() {
            const {software_version, firmware_version} = this.box?.account_release || {}
            return [software_version, firmware_version && 'Firmware ' + firmware_version].filter(Boolean).join(' · ')
        },
        // what this kind of box does not offer is left out (a Fetch box sends no capabilities: everything)
        hasRemote() {
            return this.box?.capabilities?.remote !== false
        },
        isPhoenix() {
            return this.box?.hardware?.name === 'Phoenix'
        },
        /** {total, in_use} where the box says: the latest message's, or what the box was loaded with */
        tuners() {
            return this.box?.state?.tuners || this.box?.tuners || null
        },
        /** Where the icon leads: Tvheadend's pages on a Phoenix box, else Fetch's website */
        boxLink() {
            if (this.isPhoenix) {
                return {url: this.box.web_url, title: "Open the box's Tvheadend page"}
            }
            return {url: 'https://www.fetchtv.com.au/', title: "Open Fetch's website"}
        },
        /** One entry per tuner: what is using it, or null while it is free */
        tunerSlots() {
            const {total = 0, busy = []} = this.tuners || {}
            return Array.from({length: total}, (_, index) => busy[index] || null)
        },
        fetchBoxTitle() {
            if (this.isPhoenix) {
                return `Tvheadend on ${this.box.ip_address}`
            }
            if (this.box) {
                return `${this.box.hardware.name} (${this.box.hardware.type}) - ${this.box.ip_address}`
            }
            return 'Unknown'
        },
        statusClass() {
            if (!this.box) {
                return 'text-bg-secondary'
            }
            if (this.standby) {
                return 'text-bg-dark'
            }
            return (String(this.box.state.play_state).toLowerCase() == 'idle') ? 'text-bg-secondary' : 'text-bg-primary'
        },
        boxStateLabel() {
            const state = String(this.boxState).toLowerCase()
            return state.charAt(0).toUpperCase() + state.slice(1)
        },
        isAlive() {
            return this.box.reachable !== false && this.box.lastReceived >= Date.now() - 1 * 60 * 1000 // 1 minute
        },
        boxState() {
            if (!this.box) {
                return 'Unknown'
            }
            return this.standby ? 'Standby' : this.box.state.play_state
        },
        standby() {
            return !!this.box?.is_in_standby
        },
        watching() {
            return !this.standby && ['live', 'playing', 'paused'].includes(String(this.box?.state?.play_state).toLowerCase())
        },
        powerPending() {
            return this.ui.pending[this.remoteKey('power')] || ''
        },
        pendingDeleteCount() {
            // The server sends a count, or an empty list when there is nothing pending
            let pending = this.box.recordings.pending_delete
            return Array.isArray(pending) ? pending.length : pending
        },
        recordingCount() {
            // the server sends a count, or an empty object when there are none
            return (Number(this.box.recordings.items) || 0) - this.pendingDeleteCount
        },
        usedSpace() {
            if (this.box && this.box.storage.recordings_space > 0) {
              return Math.round((this.box.storage.recordings_space - this.box.storage.free_space)/this.box.storage.recordings_space * 100);
            }
            return 0
        },
        /** The figure shown: a little in use on a big drive must not read as none */
        usedText() {
            const {recordings_space: total, free_space: free} = this.box?.storage || {}
            return !this.usedSpace && total > 0 && free < total ? '<1' : String(this.usedSpace)
        },
        usedSpaceLabel() {
            if (this.box) {
              // the box gives its space in GB
              const gb = 1024 * 1024 * 1024
              return utils.getFileSize(this.box.storage.free_space * gb) + ' free of ' +
                  utils.getFileSize(this.box.storage.recordings_space * gb);
            }
            return ''
        },
        spaceClass() {
            if (this.usedSpace >= 90) {
                return 'bg-danger'
            }
            return this.usedSpace >= 75 ? 'bg-warning' : 'bg-primary'
        },
        activeRecordings() {
            if (!state.activeRecordings) return []
            let myBox = this.box
            return state.activeRecordings.filter(function(rec) { return rec.terminal_id == myBox.terminal_id })
        }
    },
    mounted() {
        // Force isAlive recheck every 10 seconds
        let myBox = this.box
        this.aliveTimer = setInterval(function() {
            myBox.lastReceived = new Date(myBox.lastReceived)
        }, 10000);
    },
    beforeUnmount() {
        clearInterval(this.aliveTimer)
    },
    template: `
    <div class="card shadow-sm mb-3">
      <div class="card-body">
        <div class="d-flex align-items-start gap-2 mb-1">
          <a class="flex-none box-link" :href="boxLink.url" :title="boxLink.title" :aria-label="boxLink.title" target="_blank"
             rel="noopener noreferrer">
            <i v-if="isPhoenix" class="bi bi-fire text-warning fs-3 lh-1 box-icon" role="img" aria-label="Phoenix box"
               title="Phoenix box"></i>
            <img v-else class="box-icon" src="img/fetchtv.png" alt="Fetch box" title="Fetch box" width="28" height="28"></a>
          <div class="flex-grow-1 min-w-0">
            <h2 class="h5 card-title mb-0 text-truncate">{{ (this.box) ? this.box.label : 'Fetch TV Box - Not Found' }}</h2>
            <div class="small text-body-secondary text-truncate">{{ this.fetchBoxTitle }}</div>
          </div>
          <button @click="displayData(this.box, $event)" type="button" title="Show the box's details"
                  :class="['btn', 'btn-sm', 'rounded-pill', 'd-inline-flex', 'align-items-center', 'gap-1', (this.isAlive) ? 'btn-outline-success' : 'btn-outline-danger']">
            <span :class="['rounded-circle', 'd-inline-block', (this.isAlive) ? 'bg-success' : 'bg-danger']" style="width: .5rem; height: .5rem;"></span>
            {{ (this.isAlive) ? 'Online' : 'Not responding' }}</button>
        </div>

        <div v-if="box?.serial_number || boxVersions || accountRelease" class="small text-body-secondary">
          <div v-if="box?.serial_number">Serial number · {{ box.serial_number }}</div>
          <div v-if="boxVersions">Box · {{ boxVersions }}</div>
          <div v-if="accountRelease">Account release · {{ accountRelease }}</div>
        </div>


        <div v-if="tuners" class="box-tuners mt-3">
          <div class="d-flex justify-content-between small text-body-secondary mb-1">
            <span><i class="bi bi-broadcast-pin me-1" aria-hidden="true"></i>Aerial tuners</span>
            <span class="tuners-free">{{ tuners.total - tuners.in_use }} of {{ tuners.total }} free</span>
          </div>
          <div class="d-flex gap-2">
            <div v-for="(tuner, index) in tunerSlots" :key="index" :title="tunerTitle(tuner)"
                 :class="['tuner', 'flex-fill', 'min-w-0', 'rounded-3', 'border', 'px-2', 'py-1', 'text-center', 'small',
                          tuner ? 'border-primary bg-primary-subtle' : 'border-success-subtle']">
              <div class="fw-semibold text-truncate">
                <i :class="['bi', 'me-1', tunerIcon(tuner)]" aria-hidden="true"></i>{{ tuner ? tuner.use || 'In use' : 'Free' }}</div>
              <div class="text-truncate text-body-secondary">{{ tuner?.channels?.join(', ') || (tuner ? '' : 'Ready') }}</div>
            </div>
          </div>
        </div>

        <div v-if="box?.storage?.recordings_space > 0 || !box?.capabilities" class="d-flex justify-content-between small text-body-secondary mt-3 mb-1">
          <span><i class="bi bi-hdd me-1" aria-hidden="true"></i>{{ usedText }}% used</span>
          <span>{{ usedSpaceLabel }}</span>
        </div>
        <div v-if="box?.storage?.recordings_space > 0 || !box?.capabilities" class="progress" style="height: .5rem;" role="progressbar" :aria-valuenow="usedSpace" aria-valuemin="0" aria-valuemax="100"
             aria-label="Recording space used">
          <div :class="['progress-bar', spaceClass]" :style="{width: usedSpace + '%'}"></div>
        </div>
        <div class="box-counts small text-body-secondary mt-2">
          <span class="me-3"><strong class="text-body">{{ (this.box) ? this.recordingCount : 'Unknown' }}</strong> recordings</span>
          <span v-if="!box?.capabilities"><strong class="text-body">{{ (this.box) ? this.pendingDeleteCount : 'Unknown' }}</strong> waiting to be deleted</span>
        </div>

        <div v-if="box?.server_version || box?.latest_release" class="box-versions small text-body-secondary border-top mt-3 pt-2">
          <div v-if="box.server_version">Tvheadend {{ box.server_version.split('~')[0] }}</div>
          <div v-if="box.latest_release" class="box-release">Latest Phoenix release:
            <a :href="box.latest_release.url" target="_blank" rel="noopener noreferrer">{{ box.latest_release.version }}</a></div>
        </div>

        <modal-channels v-if="hasRemote && box.channels" :boxId="box.terminal_id"/>
        <live-now v-else-if="box.capabilities?.live && box.channels" :box="box"/>

        <div v-if="hasRemote" class="now-playing d-flex align-items-start gap-3 p-2 mt-3 rounded-3 bg-body-tertiary">
          <program-poster :title="box.current_program?.title" :genre="box.current_program?.genre" large/>
          <div class="flex-grow-1 min-w-0 align-self-stretch d-flex flex-column">
            <div class="d-flex align-items-center gap-2">
              <span class="small text-body-secondary text-uppercase now-playing-label">Now on the TV</span>
              <span :class="['badge', 'rounded-pill', 'ms-auto', statusClass]">{{ boxStateLabel }}</span>
            </div>
            <div class="h5 fw-semibold mb-0 mt-1 line-clamp-2">{{ currentProgramTitle }}</div>
            <div v-if="currentEpisode" class="small text-truncate">{{ currentEpisode }}</div>
            <div class="small text-body-secondary">{{ currentProgramDetail }}</div>
            <p v-if="box.current_program?.synopsis" class="small text-body-secondary mb-0 mt-2 line-clamp-3">{{ box.current_program.synopsis }}</p>
            <div class="d-flex flex-wrap align-items-center gap-2 mt-auto pt-2">
              <img v-if="this.current_channel" class="channel-logo channel-logo-md" :src="this.current_channel.image_url"
                   :alt="this.current_channel.name" :title="this.current_channel.name">
              <button @click="watchClicked()" type="button" class="btn btn-sm btn-primary text-nowrap" aria-label="watch live"
                      :disabled="checkDisabled('watch')" title="Record what is on and watch it here">
                <i class="bi bi-broadcast me-1" aria-hidden="true"></i>Watch live</button>
            </div>
          </div>
        </div>

        <div v-if="hasRemote" class="remote d-flex flex-wrap align-items-center gap-2 mt-3">
          <button @click="powerClicked()" type="button" :class="['btn', standby ? 'btn-success' : 'btn-outline-secondary']"
                  :aria-label="standby ? 'wake' : 'standby'" :disabled="remoteBusy('power') || !!powerPending"
                  :title="standby ? 'Wake the box' : 'Put the box in standby (scheduled recordings still happen)'">
            <span v-if="remoteBusy('power') || powerPending" class="spinner-border spinner-border-sm me-1" aria-hidden="true"></span>
            <i v-else class="bi bi-power me-1" aria-hidden="true"></i>{{ powerPending || (standby ? 'Wake' : 'Standby') }}</button>
          <div class="btn-group" role="group" aria-label="Remote control">
            <template v-for="btn in ['channel', 'pause', 'play', 'stop', 'record']">
              <button @click="remoteClicked(btn)" type="button" :class="['btn', (btn == 'record') ? 'btn-danger' : 'btn-outline-secondary']"
                      :aria-label="btn" :title="btn === 'channel' ? 'Change channel' : btn.charAt(0).toUpperCase() + btn.slice(1)"
                      :disabled="checkDisabled(btn) || remoteBusy(btn)">
                <span v-if="remoteBusy(btn)" class="spinner-border spinner-border-sm" aria-hidden="true"></span>
                <i v-else :class="['bi', 'bi-' + getBtnImageName(btn)]" aria-hidden="true"></i>
              </button>
            </template>
          </div>
        </div>
      </div>
    </div>
    `
  })
