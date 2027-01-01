// IPTV on the Setup page, Custom: the first step, where one who has an IPTV source already gives it. The relay reads it
// and keeps it; its address and login are not sent back.
import {flowStep} from './flow-step.js';
import {send} from './settings.js';

export default function playlistSource() {
    return {playlistSourceElement};
}

const playlistSourceElement = {
    components: {FlowStep: flowStep},
    // saved: what the relay says it has now, {playlist, guide, streams} with only the servers' names
    props: {relayUrl: String, usual: String, current: Number, done: Boolean, saved: Object},
    emits: ['saved'],
    data() {
        return {playlist: '', user: '', password: '', guide: '', streams: 2, relay_url: this.relayUrl || this.usual,
            busy: false, error: '', found: null};
    },
    methods: {
        async save() {
            this.busy = true;
            this.error = '';
            this.found = null;
            try {
                const {ok, answer} = await send('setup/iptv/playlist', {playlist: this.playlist, user: this.user,
                    password: this.password, guide: this.guide, streams: Number(this.streams), relay_url: this.relay_url});
                if (ok) {
                    this.found = answer;
                    this.password = '';
                    this.$emit('saved', answer);
                } else {
                    this.error = answer.error || 'The source could not be read';
                }
            } catch (err) {
                console.log(err);
                this.error = 'The server could not be reached';
            } finally {
                this.busy = false;
            }
        },
    },
    template: `
    <FlowStep :number="3" :label="1" title="Your IPTV source" :done="done" :current="current">
      <form id="playlistForm" @submit.prevent="save">
        <p class="small mb-2" v-if="saved?.playlist" id="savedSource">Now reading from <strong>{{ saved.playlist }}</strong>. Fill this in
          again only to change it.</p>
        <label class="form-label small mb-0" for="playlist">Playlist (M3U) address, or Xtream server</label>
        <input class="form-control form-control-sm mb-1" id="playlist" v-model="playlist" autocomplete="off" required>
        <div class="row g-2 mb-1">
          <div class="col"><input class="form-control form-control-sm" id="xtreamUser" v-model="user" placeholder="Xtream user, if any" autocomplete="off"></div>
          <div class="col"><input class="form-control form-control-sm" id="xtreamPassword" v-model="password" type="password" placeholder="Xtream password" autocomplete="off"></div>
        </div>
        <label class="form-label small mb-0" for="playlistGuide">Listings (XMLTV) address</label>
        <input class="form-control form-control-sm mb-1" id="playlistGuide" v-model="guide" autocomplete="off"
               :placeholder="user ? 'Left empty: those of the Xtream server' : 'http://guide.example.lan/guide.xml'">
        <div class="row g-2 mb-2">
          <div class="col-sm-4"><label class="form-label small mb-0" for="streams">Streams at once</label>
            <input class="form-control form-control-sm" id="streams" v-model="streams" type="number" min="1" max="8" required></div>
          <div class="col"><label class="form-label small mb-0" for="playlistRelay">Relay address</label>
            <input class="form-control form-control-sm" id="playlistRelay" v-model="relay_url" autocomplete="off" required></div>
        </div>
        <div class="form-text mt-0 mb-2">As many streams as your provider allows. More than one adds channels sooner.</div>
        <button type="submit" class="btn btn-primary btn-sm" id="savePlaylist" :disabled="busy">
          <span v-if="busy" class="spinner-border spinner-border-sm me-1" aria-hidden="true"></span>Read the channels</button>
        <div v-if="error" class="alert alert-danger py-2 mt-2 mb-0" role="alert">{{ error }}</div>
        <div v-if="found" class="small text-success mt-1" id="playlistFound">Found {{ found.channels }} channels, {{ found.listed }} with listings.</div>
        <div v-if="found?.listings_error" class="alert alert-warning py-2 mt-2 mb-0">The listings were not added: {{ found.listings_error }}</div>
      </form>
    </FlowStep>
    `
};
