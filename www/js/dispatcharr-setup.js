// Dispatcharr on the Setup page: its login, then a source of channels with their listings.
import {send} from './settings.js';

const POLL_MS = 2000;
const OWN = 'own';

export default function dispatcharrSetup() {
    return {dispatcharrSetupElement};
}

const dispatcharrSetupElement = {
    props: {address: String},
    emits: ['changed'],
    data() {
        return {url: this.address || `http://${globalThis.location.hostname}:9191`, user: 'admin', password: '',
            info: null, source: '', area: '', playlist: '', guide: '', xtreamUser: '', xtreamPassword: '', agree: false,
            busy: false, error: '', OWN};
    },
    watch: {
        address(address) {  // another one, saved below: say how that one stands
            if (address && address !== this.url) {
                this.url = address;
                return this.load();
            }
            return null;
        },
    },
    computed: {
        job() {
            return this.info?.job;
        },
        entry() {
            return this.info?.sources?.find((entry) => entry.id === this.source);
        },
        ready() {
            const chosen = this.source === OWN ? this.playlist.trim() : this.entry && this.area;
            return !!chosen && this.agree && !this.busy && !this.job?.running;
        },
    },
    methods: {
        async ask(path, body) {
            this.busy = true;
            this.error = '';
            try {
                const {ok, answer} = await send(path, body);
                if (ok) {
                    return answer;
                }
                this.error = answer.error || 'That did not work';
            } catch (err) {
                console.log(err);
                this.error = 'The server could not be reached';
            } finally {
                this.busy = false;
            }
            return null;
        },
        async load() {
            const info = await this.ask('setup/dispatcharr');
            if (info) {
                this.show(info);
            } else if (this.job?.running) {
                this.timer = setTimeout(() => this.load(), POLL_MS);
            }
        },
        show(info) {
            const ran = this.job?.running;
            this.info = info;
            clearTimeout(this.timer);
            if (info.job.running) {
                this.timer = setTimeout(() => this.load(), POLL_MS);
            } else if (ran) {
                this.$emit('changed');
            }
        },
        async logIn() {
            const answer = await this.ask('setup/dispatcharr/login',
                {address: this.url, user: this.user, password: this.password});
            if (answer) {
                this.password = '';
                this.$emit('changed');
                await this.load();
            }
        },
        async start(path, body) {
            const job = await this.ask(path, body);
            if (job) {
                this.show({...this.info, job});
            }
        },
        addSource() {
            const chosen = this.source === OWN ?
                {playlist: this.playlist, guide: this.guide, user: this.xtreamUser, password: this.xtreamPassword} :
                {source: this.source, area: this.area};
            return this.start('setup/dispatcharr/source', {...chosen, agree: this.agree});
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
      <h3 class="h6">Dispatcharr</h3>
      <div v-if="error" class="alert alert-danger py-2" role="alert">{{ error }}</div>
      <form v-if="!info?.connected" @submit.prevent="logIn" id="dispatcharrLogin">
        <p class="small mb-2">{{ info?.has_login ? 'Log in to your Dispatcharr.' : 'Give its address and choose its admin login.' }}
          FetchTVWeb keeps its API key, not the password.</p>
        <input class="form-control form-control-sm mb-1" id="dpAddress" v-model="url" aria-label="Dispatcharr address">
        <div class="row g-1 mb-1">
          <div class="col"><input class="form-control form-control-sm" id="dpUser" v-model="user" aria-label="Username" autocomplete="off"></div>
          <div class="col"><input class="form-control form-control-sm" id="dpPassword" v-model="password" type="password"
               aria-label="Password" placeholder="Password" autocomplete="new-password"></div>
        </div>
        <button type="submit" class="btn btn-primary btn-sm" :disabled="busy || !password">Connect</button>
      </form>
      <template v-else>
        <p class="small text-success mb-2" id="dpConnected">Connected.</p>
        <label class="form-label small" for="dpSource">Add channels from</label>
        <select class="form-select form-select-sm mb-1" id="dpSource" v-model="source">
          <option value="">Nothing more: my Dispatcharr has its channels</option>
          <option v-for="item in info.sources" :key="item.id" :value="item.id">{{ item.name }}</option>
          <option :value="OWN">My own playlist or Xtream login</option>
        </select>
        <template v-if="entry">
          <select class="form-select form-select-sm mb-1" id="dpArea" v-model="area" aria-label="Nearest city">
            <option value="">Nearest city</option>
            <option v-for="name in entry.areas" :key="name">{{ name }}</option>
          </select>
          <p class="small text-body-secondary mb-1">Unofficial: run by {{ entry.by }}, not by the broadcasters. Channels can stop
            working. Last checked {{ entry.checked }}.</p>
        </template>
        <template v-if="source === OWN">
          <input class="form-control form-control-sm mb-1" id="dpPlaylist" v-model="playlist" placeholder="Playlist (M3U) or Xtream server address">
          <input class="form-control form-control-sm mb-1" id="dpGuide" v-model="guide" placeholder="Listings (XMLTV) address, if you have one">
          <div class="row g-1 mb-1">
            <div class="col"><input class="form-control form-control-sm" v-model="xtreamUser" placeholder="Xtream user, if any" autocomplete="off"></div>
            <div class="col"><input class="form-control form-control-sm" v-model="xtreamPassword" type="password" placeholder="Xtream password" autocomplete="off"></div>
          </div>
        </template>
        <template v-if="source">
          <div class="form-check mb-1"><input class="form-check-input" type="checkbox" id="dpAgree" v-model="agree">
            <label class="form-check-label small" for="dpAgree">I have checked that I may use these channels</label></div>
          <button type="button" class="btn btn-outline-primary btn-sm" id="dpRead" :disabled="!ready" @click="addSource">Read the channels</button>
        </template>
        <div v-if="job?.running" class="small mt-2" role="status"><span class="spinner-border spinner-border-sm me-1"></span>{{ job.doing }}</div>
        <div v-else-if="job?.error" class="alert alert-danger py-2 mt-2">{{ job.error }}</div>
        <div v-if="job?.found && !job.running" class="alert alert-info py-2 mt-2" id="dpFound">
          Found {{ job.found.streams }} channels and listings for {{ job.found.listings }}.
          <button v-if="job.made === null" type="button" class="btn btn-primary btn-sm ms-2" id="dpMake" :disabled="busy"
                  @click="start('setup/dispatcharr/channels', {})">Make the channels</button>
          <span v-else>{{ job.made }} channels made.</span>
        </div>
      </template>
    </div>
    `
};
