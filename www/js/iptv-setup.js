// IPTV on the Setup page: where Dispatcharr and the relay are, then adding its channels to Tvheadend, one to try first.
import {send} from './settings.js';

const STEPS = 'https://github.com/jinxo13/FetchTVWeb/blob/main/docs/guide.md#5-add-iptv-channels';
const POLL_MS = 2000;
const SAID = {added: 'already added', off: 'switched off in Tvheadend', direct: 'in Tvheadend without the relay',
    no_guide: 'no listings, or a shared name or number'};

export default function iptvSetup() {
    return {iptvSetupElement};
}

const iptvSetupElement = {
    props: {dispatcharrUrl: String, relayUrl: String},
    emits: ['changed'],
    data() {
        return {dispatcharr_url: this.dispatcharrUrl || '',
            relay_url: this.relayUrl || `http://${globalThis.location.hostname}:5007`,
            ready: false, channels: null, chosen: {}, ending: 'IPTV', without: false, user: '', password: '',
            askLogin: false, job: null, busy: '', error: '', SAID, STEPS};
    },
    watch: {
        dispatcharrUrl(address) {  // given above, by logging in to Dispatcharr
            this.dispatcharr_url = address || this.dispatcharr_url;
        },
    },
    computed: {
        waiting() {
            return (this.channels || []).filter((channel) => channel.state === 'ready');
        },
        picked() {
            return this.waiting.filter((channel) => this.chosen[channel.uuid]);
        },
        /** One channel is tried before the rest are offered */
        tried() {
            return (this.channels || []).some((channel) => channel.state === 'added');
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
            this.ready = !!found;
            this.channels = null;
            this.$emit('changed');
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
      <form id="relayForm" @submit.prevent="save">
        <label class="form-label" for="dispatcharrUrl">Dispatcharr address</label>
        <input class="form-control mb-2" id="dispatcharrUrl" v-model="dispatcharr_url" autocomplete="off"
               placeholder="http://192.168.1.10:9191">
        <label class="form-label" for="relayUrl">Relay address</label>
        <input class="form-control mb-2" id="relayUrl" v-model="relay_url" autocomplete="off" placeholder="http://192.168.1.10:5007">
        <button type="submit" class="btn btn-primary btn-sm" id="saveIptv" :disabled="!!busy">Save and test</button>
        <a class="ms-2" :href="STEPS" target="_blank" rel="noopener">How to add IPTV channels</a>
      </form>
      <div v-if="error" class="alert alert-danger py-2 mt-2 mb-0" role="alert">{{ error }}</div>
      <div v-if="askLogin" class="row g-2 mt-1" id="adminLogin">
        <div class="col"><input class="form-control form-control-sm" v-model="user" placeholder="Tvheadend admin user" autocomplete="off"></div>
        <div class="col"><input class="form-control form-control-sm" v-model="password" type="password" placeholder="Password" autocomplete="off"></div>
        <div class="form-text">Used for this only, and not saved.</div>
      </div>
      <template v-if="ready">
        <hr>
        <div class="row g-2 align-items-end">
          <div class="col-auto"><label class="form-label small mb-0" for="ending">Add to channel names</label>
            <input class="form-control form-control-sm" id="ending" v-model="ending"></div>
          <div class="col-auto form-check"><input class="form-check-input" type="checkbox" id="without" v-model="without">
            <label class="form-check-label small" for="without">Include channels with no listings</label></div>
          <div class="col-auto"><button type="button" class="btn btn-outline-primary btn-sm" id="listChannels" @click="list"
              :disabled="!!busy || job?.running">Show channels</button></div>
        </div>
        <div v-if="busy === 'list'" class="small mt-2" role="status"><span class="spinner-border spinner-border-sm me-1"></span>Reading the channels and their listings</div>
        <div v-if="job && job.total" class="mt-3" id="job" role="status">
          <div class="progress mb-1"><div class="progress-bar" :style="{width: (100 * job.done / job.total) + '%'}"></div></div>
          <div class="small">{{ job.running ? 'Adding ' + job.current + ': ' : 'Finished: ' }}{{ job.done }} of {{ job.total }} done
            <button v-if="job.running" type="button" class="btn btn-link btn-sm" id="stopJob" @click="stop" :disabled="job.stopping">
              {{ job.stopping ? 'Stopping after this one' : 'Stop' }}</button></div>
          <ul v-if="failed.length" class="small text-danger mb-0"><li v-for="result in failed" :key="result.uuid">{{ result.name }}: {{ result.message }}</li></ul>
        </div>
        <template v-if="channels">
          <div class="overflow-auto border rounded my-2 p-2" style="max-height: 16rem;" id="channelList">
            <div v-for="channel in channels" :key="channel.uuid" class="form-check">
              <input class="form-check-input" type="checkbox" :id="'ch-' + channel.uuid" v-model="chosen[channel.uuid]"
                     :disabled="channel.state !== 'ready'">
              <label class="form-check-label" :for="'ch-' + channel.uuid">{{ channel.number }} {{ channel.name }}
                <span v-if="SAID[channel.state]" class="text-body-secondary small">({{ SAID[channel.state] }})</span>
                <span v-else-if="channel.on_box" class="text-body-secondary small">(your box has this one by aerial)</span></label>
            </div>
          </div>
          <button v-if="!tried" type="button" class="btn btn-primary btn-sm" id="addOne" :disabled="!!busy || job?.running || !picked.length"
                  @click="add(picked.slice(0, 1))">Add one to try</button>
          <button v-else type="button" class="btn btn-primary btn-sm" id="addRest" :disabled="!!busy || job?.running || !picked.length"
                  @click="add(picked)">Add {{ picked.length }} channels</button>
          <div v-if="!tried" class="form-text">Play it on the TV, then add the rest.</div>
        </template>
      </template>
    </div>
    `
};
