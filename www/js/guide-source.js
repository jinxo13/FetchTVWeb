// The Settings page's TV guide: which XMLTV guide EPG-Art-Enhancer adds pictures to. It asks for one when there is none.
import {send} from './settings.js';

export default function guideSource() {
    return {guideSourceElement};
}

const OTHER = 'other';

const guideSourceElement = {
    data() {
        return {source: null, picked: '', url: '', busy: false, error: '', message: '', OTHER};
    },
    computed: {
        shown() {
            return !!this.source?.available;
        },
        missing() {
            return !this.source.guide;
        },
        ready() {
            return !this.busy && !!(this.picked === OTHER ? this.url.trim() : this.picked);
        },
    },
    methods: {
        use(source) {
            this.source = source;
            // an address of the user's own is never sent back, so only its server is known
            const own = source.guide && !source.guides?.includes(source.guide);
            this.picked = own ? OTHER : source.guide || source.suggested || '';
            this.url = '';
        },
        async load() {
            const {ok, answer} = await send('settings/guide');
            if (ok) {
                this.use(answer);
            }
        },
        async change(choice) {
            this.busy = true;
            this.error = this.message = '';
            try {
                const {ok, answer} = await send('settings/guide', choice);
                if (ok) {
                    this.use(answer);
                    this.message = 'Saved. The guide is being rebuilt, which can take several minutes.';
                } else {
                    this.error = answer.error || 'The guide was not changed';
                }
            } catch (err) {
                console.log(err);
                this.error = 'The server could not be reached';
            } finally {
                this.busy = false;
            }
        },
        save() {
            return this.change(this.picked === OTHER ? {action: 'enter', url: this.url.trim()} :
                {action: 'select', guide: this.picked});
        },
    },
    async mounted() {
        try {
            await this.load();
        } catch (err) {
            console.log(err);  // the box's settings above say when the server cannot be reached
        }
    },
    template: `
    <section v-if="shown" class="mt-4">
      <h2 class="h5">Enhanced TV guide</h2>
      <form class="card card-body shadow-sm" @submit.prevent="save">
        <div v-if="missing" class="alert alert-warning py-2" id="noGuide">No guide is chosen yet. Choose one for your area
          to get a guide with pictures, for Phoenix or another player.<span v-if="source.suggested" id="guideSuggested">
          Your box's channels suggest {{ source.suggested }}.</span></div>
        <p v-else class="mb-3">In use: <strong>{{ source.guide }}</strong><span v-if="source.picked" id="guidePicked"> · picked from
          your box's channels. Change it if that is not your area.</span></p>
        <p class="form-text mt-0">This is the guide EPG-Art-Enhancer adds pictures to. The guide in this app comes from your box.</p>
        <div v-if="!source.can_change" class="alert alert-info py-2 mb-0" id="noAddress">To have a guide, first set
          <code>PUBLIC_URL</code> and <code>BIND_ADDRESS</code> in <code>.env</code> to this server's address, then restart.</div>
        <template v-else>
          <label class="form-label" for="guideName">Guide</label>
          <select class="form-select mb-3" id="guideName" v-model="picked">
            <option value="" disabled>Choose a guide</option>
            <option v-for="name in source.guides" :key="name" :value="name">{{ name }}</option>
            <option :value="OTHER">Another address…</option>
          </select>
          <template v-if="picked === OTHER">
            <label class="form-label" for="guideUrl">XMLTV address</label>
            <input class="form-control mb-3" id="guideUrl" type="url" v-model="url" autocomplete="off"
                   :placeholder="source.guide && !source.guides.includes(source.guide) ? 'Now from ' + source.guide : 'http://guide.example.lan/guide.xml'">
          </template>
          <div v-if="error" class="alert alert-danger py-2" role="alert">{{ error }}</div>
          <div v-if="message" class="alert alert-success py-2" role="status">{{ message }}</div>
          <div class="d-flex gap-2">
            <button type="submit" class="btn btn-primary" id="useGuide" :disabled="!ready">
              <span v-if="busy" class="spinner-border spinner-border-sm me-1" aria-hidden="true"></span>Use this guide</button>
            <button v-if="source.chosen && source.setting" type="button" class="btn btn-outline-secondary" id="guideSetting"
                    :disabled="busy" @click="change({action: 'setting'})">Back to {{ source.setting }} (.env)</button>
          </div>
        </template>
      </form>
    </section>
    `
};
