import myStore from "../store.js";
import myUtils from "../utils.js";
import myActions from "../actions.js";
import myModalPrompt from "./modal-prompt.js";
import myWatch from "../watch.js";

const { defineComponent } = Vue;
const store = myStore();
const state = store.state;
const utils = myUtils();
const actions = myActions();
const prompt = myModalPrompt();
const watch = myWatch();

export default function channelsCard() {
    return {channelsElement, POLL_MSEC, SCAN_SECONDS};
}

const POLL_MSEC = 2000;
const SCAN_SECONDS = 20;
// What a test costs on top of its recording: booking, waiting for it to play, cancelling and deleting
const OVERHEAD_SECONDS = 20;

/** The best id of each channel, how it was chosen, and the channel scan that checks which ids work here */
const channelsElement = defineComponent({
    setup() {
        return {state, ui: actions.ui};
    },
    data() {
        return {scan: null, showLog: false, measuring: null};
    },
    computed: {
        best() {
            return state.bestChannels;
        },
        chosen() {
            return this.best?.channels || [];
        },
        favourites() {
            return store.favourites();
        },
        /** What pressing the button measures: the channels not yet done, if only some are */
        measureLabel() {
            const {left, measured} = this.measuring || {};
            if (!measured) {
                return 'Measure picture quality';
            }
            if (!left) {
                return 'Measure them all again';
            }
            return 'Measure the ' + left + ' not yet measured';
        },
        measuringText() {
            const {waiting, index, total} = this.measuring;
            return waiting ? 'Waiting: ' + waiting : 'Measuring ' + index + ' of ' + total + '…';
        },
        /** A Phoenix box: its channels need no scan or region, and can be watched live */
        canScan() {
            return Object.values(state.boxes).every((box) => box.capabilities?.scan !== false);
        },
        canWatch() {
            return Object.values(state.boxes).some((box) => box.capabilities?.live);
        },
        scanning() {
            return !!(this.scan?.running || this.best?.scanning);
        },
        /** The channels in the list: the best of each, or every one when that is asked for */
        shown() {
            return state.showAllChannels ? this.everyChannel : this.chosen;
        },
        /** Every channel the box has, with what is known of each */
        everyChannel() {
            const known = new Map(this.chosen.flatMap((c) => [c, ...c.alternatives]).map((c) => [String(c.channel_id), c]));
            const all = Object.values(this.boxChannels).map((c) => known.get(String(c.id)) || {
                channel_id: String(c.id), epg_id: c.epg_id, number: c.number, name: c.name, hd: c.high_definition,
                status: 'listed'});
            return all.sort((a, b) => Number(a.number) - Number(b.number) || String(a.name).localeCompare(b.name));
        },
        boxChannels() {
            const result = {};
            for (const box of Object.values(state.boxes)) {
                Object.assign(result, box.channels || {});
            }
            return result;
        },
        progress() {
            const total = this.scan?.total || 0;
            return total ? Math.round(Math.max(0, (this.scan.index - 1)) / total * 100) : 0;
        },
        minutes() {
            return Math.max(1, Math.round((this.best?.ids || 0) * (SCAN_SECONDS + OVERHEAD_SECONDS) / 60));
        },
        scanSummary() {
            const scan = this.best?.scan;
            if (!scan) {
                return '';
            }
            const counts = scan.counts || {};
            const failed = Object.entries(counts).filter(([status]) => !['working', 'listed'].includes(status))
                .reduce((sum, [, n]) => sum + n, 0);
            const when = scan.time ? utils.dayLabel(new Date(scan.time).getTime()) + ', ' + utils.getTime(new Date(scan.time).getTime()) : '';
            return 'Scanned ' + when + ': ' + (counts.working || 0) + ' ids work here, ' + failed + ' do not' +
                (this.best.untested?.length ? ', ' + this.best.untested.length + ' not tested' : '') + '.';
        },
        log() {
            return [...(this.scan?.log || [])].reverse();
        }
    },
    methods: {
        watchChannel(channel) {
            return watch.watchChannel(channel.channel_id, channel.name);
        },
        logo(channelId) {
            return this.boxChannels[channelId]?.image_url || '';
        },
        stream(channel) {
            if (channel.status === 'listed') {
                // a box that is not scanned has nothing to test, whatever was saved from another box
                return this.canScan && this.best?.source === 'scan' ? 'Not tested' : '';
            }
            const parts = [channel.video || '?', channel.megabits ? channel.megabits.toFixed(1) + ' Mb/s' : ''];
            parts.push(channel.errors ? channel.errors + ' stream errors' : 'clean');
            return parts.filter(Boolean).join(' · ');
        },
        /** The picture a scan measured: '1080i', '720p', '576i', or '' if it was not measured */
        picture(channel) {
            if (!channel.height || channel.interlaced === null || channel.interlaced === undefined) {
                return '';
            }
            return channel.height + (channel.interlaced ? 'i' : 'p');
        },
        pictureTitle(channel) {
            return channel.width + ' × ' + channel.height + ', ' + (channel.interlaced ? 'interlaced' : 'progressive') +
                ' (measured in the scan)';
        },
        /** 'Aerial' or 'IPTV', on a box that says */
        source(channel) {
            return this.best?.sources?.[channel.channel_id] || '';
        },
        /** The picture measured on a Phoenix box, such as '1080i', or '' */
        measured(channel) {
            const found = this.best?.pictures?.[channel.channel_id];
            if (!found) {
                return '';
            }
            if (found.audio) {
                return 'Audio only';
            }
            return found.height + (found.interlaced ? 'i' : 'p');
        },
        measuredTitle(channel) {
            const found = this.best.pictures[channel.channel_id];
            if (found.audio) {
                return 'A radio station: no picture';
            }
            return found.width + ' × ' + found.height + ', ' + (found.interlaced ? 'interlaced' : 'progressive') +
                ' (measured)';
        },
        async loadMeasuring() {
            clearTimeout(this.measureTimer);
            const wasRunning = this.measuring?.running;
            try {
                const response = await utils.request('picture_scan');
                if (response.ok) {
                    this.measuring = await response.json();
                }
            } catch (err) {
                console.log('Could not read how far the measuring is: ' + err);
            }
            if (wasRunning) {
                await this.loadChannels();
            }
            if (this.measuring?.running) {
                this.measureTimer = setTimeout(() => this.loadMeasuring(), POLL_MSEC);
            }
        },
        async loadChannels() {
            const response = await utils.request('channels');
            if (response.ok) {
                state.bestChannels = await response.json();
            }
        },
        async measure(start) {
            const ok = await actions.act('channels:measure', start ? 'start_picture_scan' : 'stop_picture_scan', {},
                {failure: start ? 'Could not start measuring' : 'Could not stop measuring'});
            if (ok) {
                await this.loadMeasuring();
            }
        },
        /** HD or SD by what the box lists; '' when measured (see picture) or not known */
        listedQuality(channel) {
            if (!this.source(channel) || this.picture(channel) || this.measured(channel)) {
                return '';
            }
            if (channel.hd) {
                return 'HD';
            }
            // an aerial channel not called HD is SD; an internet one could be either
            return this.source(channel) === 'Aerial' ? 'SD' : '';
        },
        async refresh() {
            try {
                const [channels, scan] = await Promise.all([utils.request('channels'), utils.request('channel_scan')]);
                if (channels.ok) {
                    state.bestChannels = await channels.json();
                }
                if (scan.ok) {
                    this.setScan(await scan.json());
                }
            } catch (err) {
                console.log('Could not load the channels: ' + err);
            }
        },
        setScan(scan) {
            const wasRunning = this.scan?.running;
            this.scan = scan;
            if (scan.running) {
                this.poll();
            } else {
                clearTimeout(this.timer);
                if (wasRunning) {
                    this.finished(scan);
                }
            }
        },
        finished(scan) {
            if (scan.error) {
                actions.toast('The channel scan failed: ' + scan.error, 'danger');
            } else if (scan.stopped) {
                actions.toast('Channel scan stopped. The results so far are used.', 'warning');
            } else {
                actions.toast('Channel scan finished');
            }
            utils.request('channels').then((r) => r.ok && r.json()).then((best) => {
                if (best) {
                    state.bestChannels = best;
                }
            });
        },
        poll() {
            clearTimeout(this.timer);
            this.timer = setTimeout(async () => {
                try {
                    const response = await utils.request('channel_scan');
                    if (response.ok) {
                        this.setScan(await response.json());
                        return;
                    }
                } catch (err) {
                    console.log('Could not read the scan: ' + err);
                }
                this.poll();
            }, POLL_MSEC);
        },
        async setRegion(region) {
            const ok = await actions.act('channels:region', 'set_channel_region', {region},
                {success: region ? 'Region set to ' + region : 'The region is worked out from the channels again',
                    failure: 'Could not set the region'});
            if (ok) {
                await this.refresh();
            }
        },
        setShowAll: store.setShowAllChannels,
        toggleFavourite(channel) {
            return store.setFavourite(utils.request, channel.epg_id, !this.favourites.has(String(channel.epg_id)));
        },
        async startScan() {
            const yes = await prompt.confirmAction({title: 'Scan the channels?',
                text: 'The scan makes a ' + SCAN_SECONDS + '-second test recording of each of the <b>' +
                    (this.best?.ids || 0) + '</b> channel ids, checks the picture arrives, then cancels and deletes it. ' +
                    'It takes about <b>' + this.minutes + ' minutes</b>.<br><br>It waits whenever the box is recording ' +
                    'or about to, and never touches your recordings. You can stop it at any time.',
                confirm: 'Start the scan', dismiss: 'Not now', danger: false});
            if (!yes) {
                return;
            }
            const ok = await actions.act('channels:scan', 'start_channel_scan', {seconds: SCAN_SECONDS},
                {success: 'Channel scan started', failure: 'Could not start the scan'});
            if (ok) {
                await this.refresh();
            }
        },
        async stopScan() {
            const ok = await actions.act('channels:stop', 'stop_channel_scan', {},
                {failure: 'Could not stop the scan'});
            if (ok) {
                actions.toast('Stopping: removing the test recording…', 'info');
                this.poll();
            }
        },
        async forgetScan() {
            const yes = await prompt.confirmAction({title: 'Forget the scan?',
                text: 'The channels will be chosen from the box\'s list again, without knowing which ids work here.',
                confirm: 'Forget the scan', dismiss: 'Keep it'});
            if (yes && await actions.act('channels:forget', 'forget_channel_scan', {},
                {success: 'Scan results forgotten', failure: 'Could not forget the scan'})) {
                await this.refresh();
            }
        },
        tabShown(event) {
            if (event.detail === '#channels') {
                this.refresh();
                if (!this.canScan) {
                    this.loadMeasuring();
                }
            }
        }
    },
    mounted() {
        this.onTab = (event) => this.tabShown(event);
        document.addEventListener('fetchtv:tab', this.onTab);
        this.refresh();
    },
    beforeUnmount() {
        clearTimeout(this.timer);
        clearTimeout(this.measureTimer);
        document.removeEventListener('fetchtv:tab', this.onTab);
    },
    template: `
    <div v-if="!best" class="text-body-secondary py-4" role="status">
      <span class="spinner-border spinner-border-sm me-2" aria-hidden="true"></span>Loading the channels…
    </div>
    <div v-else class="row g-3">
      <div class="col-lg-5">
        <div class="card shadow-sm mb-3">
          <div class="card-body">
            <h2 class="h5 card-title">Channels</h2>
            <p v-if="!canScan" class="mb-2"><strong>{{ shown.length }}</strong> channels{{ state.showAllChannels ? ' on the box.' : ', one of each.' }}</p>
            <p v-else class="mb-2">
              <strong>{{ chosen.length }}</strong> channels, the best id of each, from the <strong>{{ best.ids }}</strong>
              ids the box lists.
            </p>
            <p v-if="canScan && best.source === 'listing'" class="small text-body-secondary mb-3">
              Chosen from the box's list: your region, then HD, then the lowest number. The list can't tell which ids
              actually receive at your place, or their picture (1080i, 576i…). A scan checks.
            </p>
            <p v-else-if="canScan" class="small text-body-secondary mb-3">{{ scanSummary }} Only ids that work are used.</p>

            <label v-if="canScan" class="form-label small mb-1" for="channelRegion">Region</label>
            <div v-if="canScan" class="d-flex gap-2 align-items-center mb-3">
              <select id="channelRegion" class="form-select form-select-sm" :disabled="!!ui.busy['channels:region']"
                      :value="best.region_set ? best.region : ''" @change="setRegion($event.target.value)">
                <option value="">Automatic{{ best.region && !best.region_set ? ' (' + best.region + ')' : '' }}</option>
                <option v-for="region in best.regions" :value="region">{{ region }}</option>
              </select>
              <span v-if="ui.busy['channels:region']" class="spinner-border spinner-border-sm" aria-hidden="true"></span>
            </div>

            <div class="form-check form-switch mb-0">
              <input class="form-check-input" type="checkbox" role="switch" id="channelsAllIds"
                     :checked="state.showAllChannels" @change="setShowAll($event.target.checked)">
              <label class="form-check-label" for="channelsAllIds">Show every channel{{ canScan ? ' id' : '' }}, here and in the guide and lists</label>
            </div>
          </div>
        </div>

        <div v-if="!canScan" class="card shadow-sm picture-quality">
          <div class="card-body">
            <h2 class="h6 card-title"><i class="bi bi-aspect-ratio me-2" aria-hidden="true"></i>Picture quality</h2>
            <p class="small text-body-secondary">Opens each channel for a few seconds to see what it sends (1080i,
              720p…). It takes a few minutes and waits while anything is recording.</p>
            <template v-if="measuring?.running">
              <p class="small mb-2" role="status">{{ measuringText }}</p>
              <button type="button" class="btn btn-sm btn-outline-danger" @click="measure(false)">Stop</button>
            </template>
            <button v-else type="button" class="btn btn-sm btn-primary" @click="measure(true)"
                    :disabled="!!ui.busy['channels:measure']">{{ measureLabel }}</button>
          </div>
        </div>

        <div v-if="canScan" class="card shadow-sm">
          <div class="card-body">
            <h2 class="h6 card-title d-flex align-items-center gap-2">
              <i class="bi bi-broadcast" aria-hidden="true"></i>Channel scan
              <span v-if="scanning" class="badge text-bg-primary">Running</span>
            </h2>
            <template v-if="scanning && scan">
              <div class="d-flex justify-content-between small text-body-secondary mb-1">
                <span>{{ scan.index ? 'Testing ' + scan.index + ' of ' + scan.total : 'Starting…' }}</span>
                <span>{{ progress }}%</span>
              </div>
              <div class="progress mb-2" style="height: .5rem;" role="progressbar" :aria-valuenow="progress"
                   aria-valuemin="0" aria-valuemax="100" aria-label="Scan progress">
                <div class="progress-bar progress-bar-striped progress-bar-animated" :style="{width: progress + '%'}"></div>
              </div>
              <p v-if="scan.current" class="mb-1">
                <span class="text-body-secondary">no. {{ scan.current.number }}</span> {{ scan.current.name }}
              </p>
              <p v-if="scan.waiting" class="small text-warning-emphasis mb-2" role="status">
                <i class="bi bi-hourglass-split me-1" aria-hidden="true"></i>Waiting: {{ scan.waiting }}
              </p>
              <button type="button" class="btn btn-sm btn-outline-danger" @click="stopScan()"
                      :disabled="scan.stopping || !!ui.busy['channels:stop']">
                <span v-if="scan.stopping || ui.busy['channels:stop']" class="spinner-border spinner-border-sm me-1" aria-hidden="true"></span>
                {{ scan.stopping ? 'Stopping…' : 'Stop the scan' }}
              </button>
            </template>
            <template v-else>
              <p class="small text-body-secondary">
                Makes a short test recording of each id to find the ones that work at your place, then picks the best of
                each channel. About {{ minutes }} minutes; it waits while the box is busy.
              </p>
              <div class="d-flex flex-wrap gap-2">
                <button type="button" class="btn btn-primary" @click="startScan()" :disabled="!!ui.busy['channels:scan']">
                  <span v-if="ui.busy['channels:scan']" class="spinner-border spinner-border-sm me-1" aria-hidden="true"></span>
                  <i v-else class="bi bi-broadcast me-1" aria-hidden="true"></i>{{ best.scan ? 'Scan again' : 'Scan channels' }}
                </button>
                <button v-if="best.scan" type="button" class="btn btn-outline-secondary" @click="forgetScan()"
                        :disabled="!!ui.busy['channels:forget']">Forget the scan</button>
              </div>
            </template>
            <div v-if="log.length" class="mt-3">
              <button type="button" class="btn btn-link btn-sm p-0" @click="showLog = !showLog" :aria-expanded="showLog">
                {{ showLog ? 'Hide' : 'Show' }} the scan's progress</button>
              <ul v-if="showLog" class="list-unstyled small text-body-secondary mt-2 mb-0" style="max-height: 16rem; overflow: auto;">
                <li v-for="line in log">{{ line.text }}</li>
              </ul>
            </div>
          </div>
        </div>
      </div>

      <div class="col-lg-7">
        <div class="card shadow-sm">
          <div class="card-header bg-transparent d-flex align-items-center gap-2">
            <i class="bi bi-list-ol" aria-hidden="true"></i>
            <h2 class="h6 mb-0 flex-grow-1">{{ state.showAllChannels ? 'All channels' : 'Best channels' }}</h2>
            <span class="badge rounded-pill text-bg-secondary">{{ shown.length }}</span>
          </div>
          <div v-if="shown.length === 0" class="card-body text-body-secondary">
            No channels yet. They appear once the box has sent its channel list.
          </div>
          <div v-else class="list-group list-group-flush">
            <div v-for="channel in shown" :key="channel.channel_id" class="list-group-item item-row align-items-center py-2">
              <span class="text-body-secondary small text-end" style="width: 2rem;">{{ channel.number }}</span>
              <img loading="lazy" class="channel-logo channel-logo-md" :src="logo(channel.channel_id)" :alt="channel.name" :title="channel.name">
              <div class="flex-grow-1 min-w-0">
                <div class="fw-semibold text-truncate">{{ channel.name }}</div>
                <div v-if="picture(channel) || measured(channel) || source(channel)" class="d-flex flex-wrap gap-1 mt-1 channel-labels">
                  <span v-if="picture(channel)" class="badge text-bg-secondary" :title="pictureTitle(channel)">{{ picture(channel) }}</span>
                  <span v-if="measured(channel)" class="badge text-bg-secondary channel-picture"
                        :title="measuredTitle(channel)">{{ measured(channel) }}</span>
                  <span v-if="listedQuality(channel)" class="badge text-bg-secondary channel-picture"
                        title="As the box lists it (not measured)">{{ listedQuality(channel) }}</span>
                  <span v-if="source(channel)" :class="['badge', 'channel-source', source(channel) === 'IPTV' ? 'text-bg-info' : 'text-bg-success']"
                        :title="source(channel) === 'IPTV' ? 'Streamed over the internet' : 'Received by your aerial'">
                    <i :class="['bi', 'me-1', source(channel) === 'IPTV' ? 'bi-globe' : 'bi-broadcast-pin']" aria-hidden="true"></i>{{ source(channel) }}</span></div>
                <div v-if="stream(channel)" class="small text-body-secondary">{{ stream(channel) }}</div>
              </div>
              <button v-if="channel.epg_id" type="button" class="btn btn-sm btn-link favourite"
                      :aria-pressed="favourites.has(String(channel.epg_id))" :aria-label="'favourite ' + channel.name"
                      :title="favourites.has(String(channel.epg_id)) ? 'Remove from favourites' : 'Add to favourites'"
                      @click="toggleFavourite(channel)">
                <i :class="['bi', favourites.has(String(channel.epg_id)) ? 'bi-star-fill text-warning' : 'bi-star']" aria-hidden="true"></i></button>
              <button v-if="canWatch" type="button" class="btn btn-sm btn-primary watch-channel" @click="watchChannel(channel)"
                      :aria-label="'watch ' + channel.name" title="Watch live"><i class="bi bi-play-fill" aria-hidden="true"></i></button>
            </div>
          </div>
        </div>

        <div v-if="best.not_working?.length" class="card shadow-sm mt-3">
          <div class="card-header bg-transparent d-flex align-items-center gap-2">
            <i class="bi bi-slash-circle" aria-hidden="true"></i>
            <h2 class="h6 mb-0 flex-grow-1">Ids that don't work here</h2>
            <span class="badge rounded-pill text-bg-secondary">{{ best.not_working.length }}</span>
          </div>
          <div class="list-group list-group-flush">
            <div v-for="channel in best.not_working" :key="channel.channel_id" class="list-group-item item-row py-2">
              <span class="text-body-secondary small text-end" style="width: 2rem;">{{ channel.number }}</span>
              <div class="flex-grow-1 min-w-0">
                <div class="text-truncate">{{ channel.name }}</div>
                <div class="small text-body-secondary">{{ channel.reason }}</div>
              </div>
            </div>
          </div>
        </div>
      </div>
    </div>
    `
});
