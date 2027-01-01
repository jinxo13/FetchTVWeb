// IPTV on the Setup page: where Dispatcharr and the relay are, then adding its channels to Tvheadend, one to try first.
import {flowStep} from './flow-step.js';
import {send} from './settings.js';

const STEPS = 'https://github.com/jinxo13/FetchTVWeb/blob/main/docs/guide.md#5-add-iptv-channels';
const POLL_MS = 2000;
const SEARCHED = 30;  // more channels than this can be searched
const MANY = 150;  // of more than this, none are ticked to start with
const SHOWN = 300;  // the most listed at once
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

/** Asked for when the saved box login cannot see or add channels: in the step that needs it */
const adminLogin = {
    props: {user: String, password: String},
    emits: ['update:user', 'update:password'],
    template: `
    <div class="alert alert-info py-2" id="adminLogin">
        <p class="small mb-2">Your saved box login cannot see or add channels. Give an admin one, then try again. It is used
          for this only, and not saved.</p>
        <div class="row g-2">
          <div class="col"><input class="form-control form-control-sm" :value="user" @input="$emit('update:user', $event.target.value)"
              placeholder="Tvheadend admin user" aria-label="Tvheadend admin user" autocomplete="off"></div>
          <div class="col"><input class="form-control form-control-sm" :value="password" @input="$emit('update:password', $event.target.value)"
              type="password" placeholder="Password" aria-label="Password" autocomplete="off"></div>
        </div>
      </div>
    `
};

const iptvSetupElement = {
    components: {FlowStep: flowStep, JobProgress: jobProgress, AdminLogin: adminLogin},
    // steps 5 to 8 of the IPTV path, which says which is to be done now
    props: {custom: Boolean, dispatcharrUrl: String, relayUrl: String, usual: String, current: Number, done: Object,
        confirmed: Boolean, noListings: Boolean, profile: String,
        login: Object},  // the admin login given, kept by the page while another area is looked at
    emits: ['changed', 'flags', 'confirm'],
    data() {
        return {dispatcharr_url: this.dispatcharrUrl || '',
            relay_url: this.relayUrl || this.usual,
            ready: false, saved: {}, filter: '', channels: null, chosen: {}, ending: 'IPTV', without: false,
            user: this.login?.user || '', password: this.login?.password || '', askLogin: !!this.login?.password, job: null, busy: '', error: '', trial: '', trouble: '', listed: false, SAID, STEPS};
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
        /** Another profile has other channels */
        profile() {
            this.channels = null;
            this.chosen = {};
            this.listed = false;
            return this.reached();
        },
        dispatcharrUrl(address) {  // given above, by logging in to Dispatcharr
            this.dispatcharr_url = address || this.dispatcharr_url;
        },
    },
    computed: {
        flags() {
            const {playlist, guide, streams} = this.saved;
            return {ready: this.ready, added: this.onBox.length, adding: !!this.job?.running, playlist, guide, streams};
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
        /** Those whose name or group has what was typed: a playlist can hold thousands */
        matching() {
            const wanted = this.filter.trim().toLowerCase();
            return (this.channels || []).filter((channel) => !wanted ||
                (channel.name + ' ' + (channel.group || '')).toLowerCase().includes(wanted));
        },
        shown() {
            return this.matching.slice(0, SHOWN);
        },
        toTry() {
            return this.matching.filter((channel) => channel.state === 'ready').slice(0, SHOWN);
        },
        long() {
            return (this.channels || []).length > SEARCHED;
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
        /** The source was changed: read it all again */
        refresh() {
            this.channels = null;
            this.chosen = {};
            this.trial = '';
            this.listed = false;
            return this.load(true);
        },
        tick(on) {
            for (const channel of this.matching.filter((found) => found.state === 'ready')) {
                this.chosen[channel.uuid] = on;
            }
        },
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
                // none given yet: the fields say what is wanted, and it is not a fault
                if (!this.user && /Tvheadend.*(login|admin)/i.test(this.error)) {
                    this.error = '';
                }
            } catch (err) {
                console.log(err);
                this.error = 'The server could not be reached';
            } finally {
                this.busy = '';
            }
            return null;
        },
        async load(asked) {
            if (!this.relayUrl && !asked) {
                return;
            }
            const found = await this.ask('load', 'setup/iptv');
            if (found) {
                this.saved = found.settings;
                this.ready = !!((this.custom ? found.settings.playlist : found.settings.source) && found.settings.relay);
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
            return {add_to_name: this.ending.trim() || 'none', without_guide: this.without || this.noListings,
                ...this.profile ? {profile: this.profile} : {},
                ...this.askLogin && this.user ? {user: this.user, password: this.password} : {}};
        },
        async list() {
            const found = await this.ask('list', 'setup/iptv/channels', this.options());
            if (found) {
                this.channels = found.channels;
                // those the aerial gives already are not ticked
                // and what the user has ticked or not stays so
                // of very many, none are ticked to start with: they are to be picked out
                const all = this.waiting.length <= MANY;
                this.chosen = Object.fromEntries(this.waiting.map(
                    (channel) => [channel.uuid, this.chosen[channel.uuid] ?? (all && !channel.on_box)]));
                await this.remember();
            }
        },
        /** With an admin login given for this only, the saved one cannot look at the box: what is there is noted with it,
         * so that the page still knows when it is opened again */
        async remember() {
            if (!this.askLogin || !this.user || !this.onBox.length) {
                return;
            }
            try {
                const {ok} = await send('setup/iptv/verify', {user: this.user, password: this.password});
                if (ok) {
                    this.$emit('changed');
                }
            } catch (err) {
                console.log(err);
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
            if (this.gone) {
                return null;
            }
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
            } else if (this.job?.running && !this.gone) {
                this.timer = setTimeout(() => this.poll(), POLL_MS);
            }
        },
    },
    mounted() {
        return this.load();
    },
    unmounted() {
        this.gone = true;  // an answer still on its way starts nothing
        clearTimeout(this.timer);
        if (this.askLogin && this.login) {
            Object.assign(this.login, {user: this.user, password: this.password});
        }
    },
    template: `
    <div>
      <FlowStep v-if="!custom" :number="5" title="Test the relay" :done="done[5]" :current="current">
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
      <FlowStep :number="6" :label="custom ? 3 : 6" title="Add one channel" :done="done[6]" :current="current">
        <AdminLogin v-if="askLogin && current !== 8" v-model:user="user" v-model:password="password" />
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
          <input v-if="long" class="form-control form-control-sm mb-1" id="findOne" v-model="filter" type="search"
                 placeholder="Search by name or group" aria-label="Search the channels">
          <label class="form-label small mb-0" for="tryChannel">Channel to try</label>
          <div class="input-group input-group-sm">
            <select class="form-select" id="tryChannel" v-model="trial">
              <option value="">{{ picked[0] ? picked[0].number + ' ' + picked[0].name : toTry.length ? 'Choose a channel' : 'None to add' }}</option>
              <option v-for="channel in toTry" :key="channel.uuid" :value="channel.uuid">{{ channel.number }} {{ channel.name }}</option>
            </select>
            <button type="button" class="btn btn-primary" id="addOne" :disabled="!!busy || job?.running || !next"
                    @click="add([next])">Add one to try</button>
          </div>
        </template>
      </FlowStep>
      <JobProgress v-if="current < 8" :job="job" :failed="failed" @stop="stop" />
      <FlowStep :number="7" :label="custom ? 4 : 7" title="Check it on the TV" :done="done[7]" :current="current">
        <p class="small mb-2">Play <strong>{{ onBox.length === 1 ? onBox[0].name : 'the channel you added' }}</strong> on the TV{{ noListings ? '.' : ', and look at its programme guide.' }}</p>
        <p v-if="!noListings" class="small text-body-secondary mb-2" id="pickupDelay">Your box picks up new listings every 12 hours, so programmes can take that long to show.</p>
        <button type="button" class="btn btn-success btn-sm me-2" id="playsYes" @click="$emit('confirm')">{{ noListings ? 'It plays' : 'It plays and shows programmes' }}</button>
        <button type="button" class="btn btn-outline-secondary btn-sm me-2" id="playsNo" @click="trouble = 'play'">It does not play</button>
        <button v-if="!noListings" type="button" class="btn btn-outline-secondary btn-sm" id="noProgrammes" @click="trouble = 'guide'">No programmes</button>
        <div v-if="trouble === 'play'" class="alert alert-warning py-2 mt-2 mb-0" id="trouble">Play the same channel
          {{ custom ? "in your provider's own player" : 'in Dispatcharr' }}. If it does not play there either, its source is at fault:
          add another channel in step {{ custom ? 3 : 6 }}. If it does, check {{ custom ? 'how many streams step 1 allows' : 'that step 5 still answers' }}.</div>
        <div v-else-if="trouble === 'guide'" class="alert alert-warning py-2 mt-2 mb-0" id="trouble">The guide is rebuilt after listings are
          added, which can take several minutes, and the box reads it later still. <em>TV Guide</em> above must say Done.</div>
      </FlowStep>
      <FlowStep :number="8" :label="custom ? 5 : 8" title="Add the rest" :done="done[8]" :current="current">
        <JobProgress v-if="current === 8" :job="job" :failed="failed" @stop="stop" />
        <template v-if="askLogin && current === 8">
          <AdminLogin v-model:user="user" v-model:password="password" />
          <button v-if="!channels" type="button" class="btn btn-outline-primary btn-sm mb-2" id="listRest" :disabled="!!busy"
                  @click="list">Show channels</button>
        </template>
        <!-- once they are being added, unticking would do nothing: the list waits until it has finished -->
        <template v-if="job?.running"></template>
        <template v-else-if="channels">
          <div v-if="long" class="d-flex gap-2 mb-1">
            <input class="form-control form-control-sm" id="findRest" v-model="filter" type="search" placeholder="Search by name or group"
                   aria-label="Search the channels">
            <button type="button" class="btn btn-outline-secondary btn-sm text-nowrap" id="tickShown" @click="tick(true)">Tick these</button>
            <button type="button" class="btn btn-outline-secondary btn-sm text-nowrap" id="untickShown" @click="tick(false)">Untick these</button>
          </div>
          <div v-if="matching.length > shown.length" class="form-text mt-0">Showing {{ shown.length }} of {{ matching.length }}: search to narrow them.</div>
          <div class="overflow-auto border rounded mb-2 p-2" style="max-height: 16rem;" id="channelList">
            <div v-for="channel in shown" :key="channel.uuid" class="form-check">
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
        <p v-else-if="!askLogin || current !== 8" class="small mb-0">Show the channels in step {{ custom ? 3 : 6 }} to choose from them.</p>
      </FlowStep>
      <JobProgress v-if="current > 8" :job="job" :failed="failed" @stop="stop" />
    </div>
    `
};
