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
// What opening a channel and seeing its picture takes, more or less
const LIVE_SECONDS = 6;
const ON_NOW_MSEC = 60 * 1000;

/** The best id of each channel, how it was chosen, and the channel scan that checks which ids work here */
const channelsElement = defineComponent({
    setup() {
        return {state, ui: actions.ui};
    },
    data() {
        // what is on now, by guide channel id (from /on_now, as the channel chooser shows it)
        return {scan: null, showLog: false, onNow: {}, now: Date.now()};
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
        /** A box whose ids are tagged by region, with more than one for a channel */
        hasRegions() {
            return Object.values(state.boxes).every((box) => store.can(box, 'regions'));
        },
        /** Whether a test is a short recording, rather than the channel opened as it is broadcast */
        scanRecords() {
            return Object.values(state.boxes).every((box) => store.can(box, 'scan_records'));
        },
        /** How many a scan has not tested, or got no answer from */
        leftToTest() {
            if (!this.best?.scan) {
                return 0;
            }
            const silent = (this.best.not_working || []).filter((channel) => channel.status === 'no answer');
            return (this.best.untested?.length || 0) + silent.length;
        },
        /** The button's words: one that got no answer has been tested, and is only tried again */
        testWords() {
            const untested = this.best?.untested?.length || 0;
            const silent = this.leftToTest - untested;
            if (!silent) {
                return `Test the ${untested} not yet tested`;
            }
            return untested ? `Test ${this.leftToTest} not tested or not answering` : `Retry the ${silent} that did not answer`;
        },
        canWatch() {
            return Object.values(state.boxes).some((box) => store.can(box, 'live'));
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
            const each = this.scanRecords ? SCAN_SECONDS + OVERHEAD_SECONDS : LIVE_SECONDS;
            return Math.max(1, Math.round((this.best?.ids || 0) * each / 60));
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
            return 'Scanned ' + when + ': ' + (counts.working || 0) + (this.hasRegions ? ' ids work here, ' : ' channels answered, ') +
                failed + (this.hasRegions ? ' do not' : ' did not') +
                (this.best.untested?.length ? ', ' + this.best.untested.length + ' not tested' : '') + '.';
        },
        log() {
            return [...(this.scan?.log || [])].reverse();
        }
    },
    methods: {
        /** The programme on a channel now, if the guide has it and it has not ended */
        programOn(channel) {
            const program = this.onNow[String(channel.epg_id)];
            return program && program.start <= this.now && this.now < program.end ? program : null;
        },
        programDetail(program) {
            return 'Until ' + utils.getTime(program.end);
        },
        programProgress(program) {
            return Math.round((this.now - program.start) / (program.end - program.start) * 100);
        },
        async loadOnNow() {
            this.now = Date.now();
            try {
                const response = await utils.request('on_now', {});
                if (response.ok) {
                    this.onNow = (await response.json()) || {};
                }
            } catch (err) {
                console.log('Could not get what is on now: ' + err);
            }
        },
        /** Whether there is a way to watch a channel: as it is broadcast, or by recording what is on it now */
        playable(channel) {
            return this.canWatch || !!this.programOn(channel);
        },
        watchChannel(channel) {
            if (this.canWatch) {
                return watch.watchChannel(channel.channel_id, channel.name);
            }
            // as the guide's Watch live: record the programme on this channel and play it as it grows
            const program = this.programOn(channel);
            return watch.watchProgram(program, {epgChannelId: String(channel.epg_id), programId: program.program_id,
                channel: {id: channel.channel_id}});
        },
        /** How an aerial channel was last received, from a box that says */
        reception(channel) {
            const reading = this.best?.reception?.[channel.channel_id];
            return reading ? reading.frequency + ' MHz · Signal ' + reading.strength + '% · Quality ' + reading.quality + '%' : '';
        },
        receptionTitle(channel) {
            const read = this.best.reception[channel.channel_id].time * 1000;
            return 'Read ' + utils.dayLabel(read) + ', ' + utils.getTime(read) + '. The same for every channel on this frequency.';
        },
        logo(channelId) {
            return this.boxChannels[channelId]?.image_url || '';
        },
        stream(channel) {
            if (channel.status === 'listed') {
                // a box that is not scanned has nothing to test, whatever was saved from another box
                return this.best?.source === 'scan' ? 'Not tested' : '';
            }
            if (!channel.megabits) {
                return '';  // opened as broadcast: there is only its picture to say, which its label does
            }
            const parts = [channel.video || '?', channel.megabits ? channel.megabits.toFixed(1) + ' Mb/s' : ''];
            parts.push(channel.errors ? channel.errors + ' stream errors' : 'clean');
            return parts.filter(Boolean).join(' · ');
        },
        /** The picture a scan measured: '1080i', '720p', '576i', or '' if it was not measured */
        picture(channel) {
            if (channel.detail === 'audio only') {
                return 'Audio only';
            }
            if (!channel.height || channel.interlaced === null || channel.interlaced === undefined) {
                return '';
            }
            return channel.height + (channel.interlaced ? 'i' : 'p');
        },
        pictureTitle(channel) {
            if (channel.detail === 'audio only') {
                return 'A radio station: no picture';
            }
            return channel.width + ' × ' + channel.height + ', ' + (channel.interlaced ? 'interlaced' : 'progressive') +
                ' (measured in the scan)';
        },
        /** 'Aerial' or 'IPTV', on a box that says */
        source(channel) {
            return this.best?.sources?.[channel.channel_id] || '';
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
        async testTheRest() {
            const ok = await actions.act('channels:scan', 'start_channel_scan', {seconds: SCAN_SECONDS, untested: true},
                {success: 'Channel scan started', failure: 'Could not start the scan'});
            if (ok) {
                await this.refresh();
            }
        },
        async startScan() {
            const yes = await prompt.confirmAction({title: 'Scan the channels?',
                text: (this.scanRecords ? 'The scan makes a ' + SCAN_SECONDS + '-second test recording of each of the <b>' +
                    (this.best?.ids || 0) + '</b> channel ids, checks the picture arrives, then cancels and deletes it. ' +
                    'It takes about <b>' + this.minutes + ' minutes</b>.<br><br>It waits whenever the box is recording ' +
                    'or about to, and never touches your recordings. You can stop it at any time.' :
                    'The scan opens each of the <b>' + (this.best?.ids || 0) + '</b> channels for a few seconds, to check ' +
                    'it arrives and see its picture. It takes about <b>' + this.minutes + ' minutes</b>.<br><br>It waits ' +
                    'while anything is recording or about to. You can stop it at any time.'),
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
            }
        }
    },
    mounted() {
        this.loadOnNow();
        this.onNowTimer = setInterval(() => this.loadOnNow(), ON_NOW_MSEC);
        this.onTab = (event) => this.tabShown(event);
        document.addEventListener('fetchtv:tab', this.onTab);
        this.refresh();
    },
    beforeUnmount() {
        clearInterval(this.onNowTimer);
        clearTimeout(this.timer);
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
            <p v-if="!hasRegions" class="mb-2"><strong>{{ shown.length }}</strong> channels{{ state.showAllChannels ? ' on the box.' : ', one of each.' }}</p>
            <p v-else class="mb-2">
              <strong>{{ chosen.length }}</strong> channels, the best id of each, from the <strong>{{ best.ids }}</strong>
              ids the box lists.
            </p>
            <p v-if="hasRegions && best.source === 'listing'" class="small text-body-secondary mb-3">
              Chosen from the box's list: your region, then HD, then the lowest number. The list can't tell which ids
              actually receive at your place, or their picture (1080i, 576i…). A scan checks.
            </p>
            <p v-else-if="best.scan" class="small text-body-secondary mb-3">{{ scanSummary }}{{ hasRegions ? ' Only ids that work are used.' : '' }}</p>

            <label v-if="hasRegions" class="form-label small mb-1" for="channelRegion">Region</label>
            <div v-if="hasRegions" class="d-flex gap-2 align-items-center mb-3">
              <select id="channelRegion" class="form-select form-select-sm" :disabled="!!ui.busy['channels:region']"
                      :value="best.region_set ? best.region : ''" @change="setRegion($event.target.value)">
                <option value="">Automatic{{ best.region && !best.region_set ? ' (' + best.region + ')' : '' }}</option>
                <option v-for="region in best.regions" :value="region">{{ region }}</option>
              </select>
              <span v-if="ui.busy['channels:region']" class="spinner-border spinner-border-sm" aria-hidden="true"></span>
            </div>

            <div class="form-check form-switch mb-0">
              <input class="form-check-input" type="checkbox" role="switch" id="channelsAllIds"
                     :checked="!state.showAllChannels" @change="setShowAll(!$event.target.checked)">
              <label class="form-check-label" for="channelsAllIds">Hide duplicate channels, here and in the guide and lists</label>
            </div>
          </div>
        </div>

        <div class="card shadow-sm channel-scan">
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
                {{ scanRecords ? 'Makes a short test recording of each id to find the ones that work at your place, then picks the best of each channel.'
                  : 'Opens each channel for a few seconds to check it arrives and see its picture (1080i, 720p…).' }}
                About {{ minutes }} minutes; it waits while the box is busy.
              </p>
              <div class="d-flex flex-wrap gap-2">
                <button type="button" class="btn btn-primary" @click="startScan()" :disabled="!!ui.busy['channels:scan']">
                  <span v-if="ui.busy['channels:scan']" class="spinner-border spinner-border-sm me-1" aria-hidden="true"></span>
                  <i v-else class="bi bi-broadcast me-1" aria-hidden="true"></i>{{ best.scan ? 'Scan again' : 'Scan channels' }}
                </button>
                <button v-if="leftToTest" type="button" class="btn btn-outline-primary test-rest" @click="testTheRest()"
                        :disabled="!!ui.busy['channels:scan']">{{ testWords }}</button>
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
            <h2 class="h6 mb-0 flex-grow-1">{{ state.showAllChannels ? 'All channels' : 'One of each channel' }}</h2>
            <span class="badge rounded-pill text-bg-secondary">{{ shown.length }}</span>
          </div>
          <div v-if="!state.showAllChannels && shown.length" class="card-body py-2 border-bottom small text-body-secondary" id="howChosen">
            Where the box lists a channel more than once, one is shown, picked
            {{ best.scan ? 'using the results of your channel scan.' : "from the box's list. Run a channel scan to pick ones that work." }}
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
                <template v-if="programOn(channel)">
                  <div class="small text-truncate programme-title" :title="programOn(channel).title">{{ programOn(channel).title }}
                    <span class="text-body-secondary">· {{ programDetail(programOn(channel)) }}</span></div>
                  <div class="progress mt-1" style="height: 3px;" role="presentation">
                    <div class="progress-bar" :style="{width: programProgress(programOn(channel)) + '%'}"></div></div>
                </template>
                <div v-if="picture(channel) || source(channel)" class="d-flex flex-wrap gap-1 mt-1 channel-labels">
                  <span v-if="picture(channel)" class="badge text-bg-secondary channel-picture" :title="pictureTitle(channel)">{{ picture(channel) }}</span>
                  <span v-if="source(channel)" :class="['badge', 'channel-source', source(channel) === 'IPTV' ? 'text-bg-info' : 'text-bg-success']"
                        :title="source(channel) === 'IPTV' ? 'Streamed over the internet' : 'Received by your aerial'">
                    <i :class="['bi', 'me-1', source(channel) === 'IPTV' ? 'bi-globe' : 'bi-broadcast-pin']" aria-hidden="true"></i>{{ source(channel) }}</span></div>
                <div v-if="stream(channel)" class="small text-body-secondary">{{ stream(channel) }}</div>
                <div v-if="reception(channel)" class="small text-body-secondary channel-reception" :title="receptionTitle(channel)">{{ reception(channel) }}</div>
              </div>
              <button v-if="channel.epg_id" type="button" class="btn btn-sm btn-link favourite"
                      :aria-pressed="favourites.has(String(channel.epg_id))" :aria-label="'favourite ' + channel.name"
                      :title="favourites.has(String(channel.epg_id)) ? 'Remove from favourites' : 'Add to favourites'"
                      @click="toggleFavourite(channel)">
                <i :class="['bi', favourites.has(String(channel.epg_id)) ? 'bi-star-fill text-warning' : 'bi-star']" aria-hidden="true"></i></button>
              <button v-if="playable(channel)" type="button" class="btn btn-sm btn-primary watch-channel" @click="watchChannel(channel)"
                      :aria-label="'watch ' + channel.name"
                      :title="canWatch ? 'Watch live' : 'Record what is on and watch it here, without changing the TV’s channel'"><i class="bi bi-play-fill" aria-hidden="true"></i></button>
            </div>
          </div>
        </div>

        <div v-if="best.not_working?.length" class="card shadow-sm mt-3">
          <div class="card-header bg-transparent d-flex align-items-center gap-2">
            <i class="bi bi-slash-circle" aria-hidden="true"></i>
            <h2 class="h6 mb-0 flex-grow-1">{{ hasRegions ? "Ids that don't work here" : 'Channels that did not answer' }}</h2>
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
