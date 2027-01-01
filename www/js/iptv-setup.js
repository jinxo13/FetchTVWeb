// IPTV on the Setup page: where Dispatcharr and the relay are, then adding its channels to Tvheadend, one to try first.
import {flowStep} from './flow-step.js';
import {send} from './settings.js';

const STEPS = 'https://github.com/jinxo13/FetchTVWeb/blob/main/docs/guide.md#5-add-iptv-channels';
const POLL_MS = 2000;
const SAID = {added: 'already added', off: 'switched off in Tvheadend', direct: 'in Tvheadend without the relay',
    no_guide: 'no listings, or a shared name or number'};

const jobProgress = {
    props: {job: Object, failed: Array},
    emits: ['stop'],
    template: `
    <div v-if="job && job.total" class="my-2" id="job" role="status">
        <p v-if="job.running && job.total > 1" class="small mb-1" id="jobNote">Setup is complete. Adding takes a while, as each channel is tried, added and
          scanned, in about half a minute, up to four at a time. You can leave this page and come back to check on progress at any time.</p>
        <div class="progress mb-1"><div class="progress-bar" :style="{width: (100 * job.done / job.total) + '%'}"></div></div>
        <div class="small">{{ job.running ? 'Adding ' + job.current + ': ' : 'Finished: ' }}{{ job.done }} of {{ job.total }} done
          <button v-if="job.running" type="button" class="btn btn-link btn-sm" id="stopJob" @click="$emit('stop')" :disabled="job.stopping">
            {{ job.stopping ? 'Stopping once those started are done' : 'Stop' }}</button></div>
        <ul v-if="failed.length" class="small text-danger mb-0"><li v-for="result in failed" :key="result.uuid">{{ result.name }}: {{ result.message }}</li></ul>
      </div>
    `
};

export default function iptvSetup() {
    return {iptvSetupElement};
}

const iptvSetupElement = {
    components: {FlowStep: flowStep, JobProgress: jobProgress},
    // steps 5 to 8 of the IPTV path, which says which is to be done now
    props: {dispatcharrUrl: String, relayUrl: String, usual: String, current: Number, done: Object, confirmed: Boolean},
    emits: ['changed', 'flags', 'confirm'],
    data() {
        return {dispatcharr_url: this.dispatcharrUrl || '',
            relay_url: this.relayUrl || this.usual,
            ready: false, channels: null, chosen: {}, ending: 'IPTV', without: false, user: '', password: '',
            askLogin: false, job: null, busy: '', error: '', trial: '', trouble: '', listed: false, SAID, STEPS};
    },
    watch: {
        flags: {
            immediate: true,
            handler(flags) {
                this.$emit('flags', flags);
            },
        },
        /** The channels are read once, when the step that needs them is reached */
        current: {
            immediate: true,
            handler() {
                return this.reached();
            },
        },
        ready() {
            return this.reached();
        },
        dispatcharrUrl(address) {  // given above, by logging in to Dispatcharr
            this.dispatcharr_url = address || this.dispatcharr_url;
        },
    },
    computed: {
        flags() {
            return {ready: this.ready, added: this.onBox.length, adding: !!this.job?.running};
        },
        onBox() {
            return (this.channels || []).filter((channel) => channel.state === 'added');
        },
        waiting() {
            return (this.channels || []).filter((channel) => channel.state === 'ready');
        },
        picked() {
            return this.waiting.filter((channel) => this.chosen[channel.uuid]);
        },
        /** The one to try: as chosen, or the first that is ticked */
        next() {
            return this.waiting.find((channel) => channel.uuid === this.trial) || this.picked[0];
        },
        failed() {
            return (this.job?.results || []).filter((result) => result.state !== 'ok');
        },
    },
    methods: {
        /** The server's answer, or null once the reason is shown */
        async ask(what, path, body) {
            this.busy = what;
            this.error = '';
            try {
                const {ok, answer} = await send(path, body);
                if (ok) {
                    return answer;
                }
                this.error = answer.error || 'That did not work';
                this.askLogin ||= /login|admin/i.test(this.error);
            } catch (err) {
                console.log(err);
                this.error = 'The server could not be reached';
            } finally {
                this.busy = '';
            }
            return null;
        },
        async load() {
            if (!this.relayUrl) {
                return;
            }
            const found = await this.ask('load', 'setup/iptv');
            if (found) {
                this.ready = !!(found.settings.source && found.settings.relay);
                this.follow(found.job);
            }
        },
        async save() {
            const found = await this.ask('save', 'setup/iptv/settings',
                {dispatcharr_url: this.dispatcharr_url, relay_url: this.relay_url});
            this.channels = null;
            this.listed = false;
            this.ready = !!found;
            this.$emit('changed');
        },
        reached() {
            if (this.ready && this.current >= 6 && this.current <= 8 && !this.listed && !this.job?.running) {
                this.listed = true;
                return this.list();
            }
            return null;
        },
        options() {
            return {add_to_name: this.ending.trim() || 'none', without_guide: this.without,
                ...this.askLogin && this.user ? {user: this.user, password: this.password} : {}};
        },
        async list() {
            const found = await this.ask('list', 'setup/iptv/channels', this.options());
            if (found) {
                this.channels = found.channels;
                // those the aerial gives already are not ticked
                // and what the user has ticked or not stays so
                this.chosen = Object.fromEntries(this.waiting.map(
                    (channel) => [channel.uuid, this.chosen[channel.uuid] ?? !channel.on_box]));
            }
        },
        async add(channels) {
            const job = await this.ask('add', 'setup/iptv/jobs',
                {...this.options(), uuids: channels.map((channel) => channel.uuid)});
            if (job) {
                this.follow(job);
            }
        },
        async stop() {
            const job = await this.ask('stop', 'setup/iptv/stop', {});
            if (job) {
                this.follow(job);
            }
        },
        /** Shows the job, and keeps asking while it runs */
        follow(job) {
            const ran = this.job?.running;
            this.job = job;
            clearTimeout(this.timer);
            if (job.running) {
                this.timer = setTimeout(() => this.poll(), POLL_MS);
            } else if (ran) {
                this.$emit('changed');
                return this.channels && this.list();
            }
            return null;
        },
        async poll() {
            const found = await this.ask('poll', 'setup/iptv');
            if (found) {
                await this.follow(found.job);
            } else if (this.job?.running) {
                this.timer = setTimeout(() => this.poll(), POLL_MS);
            }
        },
    },
    mounted() {
        return this.load();
    },
    unmounted() {
        clearTimeout(this.timer);
    },
    template: `
    <div>
      <FlowStep :number="5" title="Test the relay" :done="done[5]" :current="current">
        <form id="relayForm" @submit.prevent="save">
          <label class="form-label small mb-0" for="dispatcharrUrl">Dispatcharr address</label>
          <input class="form-control form-control-sm mb-1" id="dispatcharrUrl" v-model="dispatcharr_url" autocomplete="off"
                 placeholder="http://192.168.1.10:9191">
          <label class="form-label small mb-0" for="relayUrl">Relay address</label>
          <input class="form-control form-control-sm mb-2" id="relayUrl" v-model="relay_url" autocomplete="off" placeholder="http://192.168.1.10:5007">
          <button type="submit" class="btn btn-primary btn-sm" id="saveIptv" :disabled="!!busy">Save and test</button>
          <a class="ms-2" :href="STEPS" target="_blank" rel="noopener">How to add IPTV channels</a>
        </form>
        <div v-if="ready" class="small text-success mt-1">The relay answers, and can read Dispatcharr.</div>
      </FlowStep>
      <div v-if="error" class="alert alert-danger py-2 mt-2" role="alert">{{ error }}</div>
      <div v-if="askLogin" class="row g-2 mb-2" id="adminLogin">
        <div class="col"><input class="form-control form-control-sm" v-model="user" placeholder="Tvheadend admin user" autocomplete="off"></div>
        <div class="col"><input class="form-control form-control-sm" v-model="password" type="password" placeholder="Password" autocomplete="off"></div>
        <div class="form-text">Used for this only, and not saved.</div>
      </div>
      <FlowStep :number="6" title="Add one channel" :done="done[6]" :current="current">
        <div class="row g-2 align-items-end mb-2">
          <div class="col-auto"><label class="form-label small mb-0" for="ending">Add to channel names</label>
            <input class="form-control form-control-sm" id="ending" v-model="ending"></div>
          <div class="col-auto form-check"><input class="form-check-input" type="checkbox" id="without" v-model="without">
            <label class="form-check-label small" for="without">Include channels with no listings</label></div>
          <div class="col-auto"><button type="button" class="btn btn-outline-primary btn-sm" id="listChannels" @click="list"
              :disabled="!!busy || !ready || job?.running">Show channels</button></div>
        </div>
        <div v-if="busy === 'list'" class="small mb-2" role="status"><span class="spinner-border spinner-border-sm me-1"></span>Reading the channels and their listings</div>
        <template v-if="channels">
          <label class="form-label small mb-0" for="tryChannel">Channel to try</label>
          <div class="input-group input-group-sm">
            <select class="form-select" id="tryChannel" v-model="trial">
              <option value="">{{ picked[0] ? picked[0].number + ' ' + picked[0].name : 'None to add' }}</option>
              <option v-for="channel in waiting" :key="channel.uuid" :value="channel.uuid">{{ channel.number }} {{ channel.name }}</option>
            </select>
            <button type="button" class="btn btn-primary" id="addOne" :disabled="!!busy || job?.running || !next"
                    @click="add([next])">Add one to try</button>
          </div>
        </template>
      </FlowStep>
      <JobProgress v-if="current < 8" :job="job" :failed="failed" @stop="stop" />
      <FlowStep :number="7" title="Check it on the TV" :done="done[7]" :current="current">
        <p class="small mb-2">Play <strong>{{ onBox.length === 1 ? onBox[0].name : 'the channel you added' }}</strong> on the TV, and look
          at its programme guide.</p>
        <button type="button" class="btn btn-success btn-sm me-2" id="playsYes" @click="$emit('confirm')">It plays and shows programmes</button>
        <button type="button" class="btn btn-outline-secondary btn-sm me-2" id="playsNo" @click="trouble = 'play'">It does not play</button>
        <button type="button" class="btn btn-outline-secondary btn-sm" id="noProgrammes" @click="trouble = 'guide'">No programmes</button>
        <div v-if="trouble === 'play'" class="alert alert-warning py-2 mt-2 mb-0" id="trouble">Play the same channel in Dispatcharr. If it
          does not play there either, its source is at fault: add another channel in step 6. If it does, check that step 5 still answers.</div>
        <div v-else-if="trouble === 'guide'" class="alert alert-warning py-2 mt-2 mb-0" id="trouble">The guide is rebuilt after listings are
          added, which can take several minutes, and the box reads it later still. <em>Guide on the TV</em> above must say Done.</div>
      </FlowStep>
      <FlowStep :number="8" title="Add the rest" :done="done[8]" :current="current">
        <JobProgress v-if="current === 8" :job="job" :failed="failed" @stop="stop" />
        <!-- once they are being added, unticking would do nothing: the list waits until it has finished -->
        <template v-if="job?.running"></template>
        <template v-else-if="channels">
          <div class="overflow-auto border rounded mb-2 p-2" style="max-height: 16rem;" id="channelList">
            <div v-for="channel in channels" :key="channel.uuid" class="form-check">
              <input class="form-check-input" type="checkbox" :id="'ch-' + channel.uuid" v-model="chosen[channel.uuid]"
                     :disabled="channel.state !== 'ready'">
              <label class="form-check-label" :for="'ch-' + channel.uuid">{{ channel.number }} {{ channel.name }}
                <span v-if="SAID[channel.state]" class="text-body-secondary small">({{ SAID[channel.state] }})</span>
                <span v-else-if="channel.on_box" class="text-body-secondary small">(your box has this one by aerial)</span></label>
            </div>
          </div>
          <button v-if="onBox.length" type="button" class="btn btn-primary btn-sm" id="addRest" :disabled="!!busy || job?.running || !picked.length"
                  @click="add(picked)">Add {{ picked.length }} channels</button>
        </template>
        <p v-else class="small mb-0">Show the channels in step 6 to choose from them.</p>
      </FlowStep>
      <JobProgress v-if="current > 8" :job="job" :failed="failed" @stop="stop" />
    </div>
    `
};
