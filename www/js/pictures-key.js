// The TMDB key that pictures need, given here and kept by EPG-Art-Enhancer. One too old to take it is set up on the
// server, as before.
import {send} from './settings.js';

const KEYS = 'https://www.themoviedb.org/settings/api';
const SAMPLE = 'artwork?' + new URLSearchParams({kind: 'poster', title: 'Bluey'});

export default function picturesKey() {
    return {picturesKeyElement};
}

const picturesKeyElement = {
    data() {
        return {info: null, key: '', busy: false, error: '', saved: false, sample: false, KEYS, SAMPLE};
    },
    methods: {
        async load() {
            try {
                const {ok, answer} = await send('settings/guide');
                if (ok) {
                    this.info = answer;
                }
            } catch (err) {
                console.log(err);
                this.error = 'The server could not be reached';
            }
        },
        async save() {
            if (this.busy || !this.key.trim()) {
                return;
            }
            this.busy = true;
            this.saved = false;
            this.error = '';
            try {
                const {ok, answer} = await send('settings/pictures', {key: this.key.trim()});
                if (ok) {
                    this.key = '';
                    this.saved = this.sample = true;
                    globalThis.dispatchEvent(new Event('guide-saved'));
                } else {
                    this.error = answer.error || 'The key was not saved';
                }
            } catch (err) {
                console.log(err);
                this.error = 'The server could not be reached';
            } finally {
                this.busy = false;
            }
        },
    },
    mounted() {
        return this.load();
    },
    template: `
    <div>
      <div v-if="error" class="alert alert-danger py-2" role="alert">{{ error }}</div>
      <div v-if="info && info.can_set_key">
        <label class="form-label" for="tmdbKey">TMDB key</label>
        <div class="input-group mb-1">
          <input class="form-control" id="tmdbKey" type="password" v-model="key" autocomplete="off"
                 :placeholder="info.pictures ? 'Saved: enter another to change it' : ''" @keydown.enter.prevent="save">
          <button type="button" class="btn btn-primary" id="saveKey" @click="save" :disabled="busy || !key.trim()">
            <span v-if="busy" class="spinner-border spinner-border-sm me-1" aria-hidden="true"></span>Save key</button>
        </div>
        <div class="form-text">A free key from <a :href="KEYS" target="_blank" rel="noopener">TMDB's API settings</a>: either the
          API Key or the API Read Access Token. It is tried before it is saved.</div>
        <div v-if="saved" class="alert alert-success py-2 mt-2 mb-0" role="status">TMDB accepts the key. Artwork fills in over
          the next while.
          <img v-if="sample" :src="SAMPLE" alt="A sample poster" class="d-block mt-2 rounded" width="92" @error="sample = false"></div>
      </div>
      <p v-else-if="info" class="mb-0" id="keyOnServer">To give a <a :href="KEYS" target="_blank" rel="noopener">TMDB API key</a>,
        run <code>./setup.sh</code> on the server, or put it in <code>.env</code> as <code>TMDB_API_KEY</code> and run
        <code>./restart.sh</code>. To give it here instead, EPG-Art-Enhancer must be new enough to take it.</p>
    </div>
    `
};
