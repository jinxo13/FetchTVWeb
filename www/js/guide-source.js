// The Settings page's pictures and enhanced TV guide, both from EPG-Art-Enhancer: what is missing for pictures, and which
// XMLTV guide it builds on. Only a Phoenix box or another player uses that guide, so others need not choose one.
import {flowStep} from './flow-step.js';
import picturesKey from './pictures-key.js';
import {send} from './settings.js';
import {copyFrom} from './utils.js';

const STEPS = 'https://github.com/jinxo13/FetchTVWeb/blob/main/docs/guide.md';

export default function guideSource() {
    return {guideSourceElement};
}

const OTHER = 'other';

const guideSourceElement = {
    components: {FlowStep: flowStep, PicturesKey: picturesKey().picturesKeyElement},
    // pictures are a step of their own on the Setup page
    props: {hidePictures: Boolean, ownGuide: Boolean, dispatcharrUrl: String,
        hideIptv: Boolean,  // the IPTV path adds their listings itself
        // for a Phoenix box on the Setup page, the two steps and how far they are: {built, shown}
        stage: Object},
    data() {
        return {source: null, picked: '', url: '', iptvUrl: '', busy: false, error: '', message: '', OTHER, STEPS, copyLabel: 'Copy'};
    },
    computed: {
        shown() {
            return !!this.source?.available;
        },
        /** Open when it matters: for a Phoenix box, or once there is a guide */
        open() {
            return !!(this.source.for_phoenix || this.source.guide);
        },
        /** The Setup page shows this only for a Phoenix box, which may not be connected yet */
        forPhoenix() {
            return !!this.source?.for_phoenix || this.hidePictures;
        },
        missing() {
            return !this.source.guide;
        },
        /** The server of the address of their own, if one is in use: an area's guide is not theirs */
        ownAddress() {
            const guide = this.source.guide;
            return guide && !this.source.guides?.includes(guide) ? guide : '';
        },
        ready() {
            return !this.busy && !!(this.picked === OTHER ? this.url.trim() : this.picked);
        },
    },
    methods: {
        /** What makes a part of the form a numbered step; without a stage it is a plain part */
        step(number, title) {
            if (!this.stage) {
                return {};
            }
            const {built, shown} = this.stage;
            const current = !built && 1 || !shown && 2 || 3;
            return {prefix: 'guide', last: 2, number, title, done: number === 1 ? built : shown, current};
        },
        use(source) {
            this.source = source;
            // an address of the user's own is never sent back, so only its server is known
            const own = source.guide && !source.guides?.includes(source.guide);
            // one who brings a guide of their own is asked for its address
            this.picked = own || this.ownGuide ? OTHER : source.guide || source.suggested || '';
            this.url = '';
            // the listings of the Dispatcharr set up here are a press away
            if (!source.iptv && this.dispatcharrUrl) {
                this.iptvUrl = this.dispatcharrUrl + '/output/epg?tvg_id_source=tvg_id';
            }
        },
        async load() {
            try {
                const {ok, answer} = await send('settings/guide');
                if (ok) {
                    this.use(answer);
                }
            } catch (err) {
                console.log(err);  // the box's settings above say when the server cannot be reached
            }
        },
        async change(choice) {
            this.busy = true;
            this.error = this.message = '';
            try {
                const {ok, answer} = await send('settings/guide', choice);
                if (ok) {
                    this.iptvUrl = '';
                    this.use(answer);
                    this.message = 'Saved. The guide is being rebuilt, which can take several minutes.';
                    globalThis.dispatchEvent(new Event('guide-saved'));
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
        async copy() {
            this.copyLabel = await copyFrom(this.$refs.command) ? 'Copied' : 'Selected: press Ctrl+C (⌘C on a Mac)';
        },
        addIptv() {
            return this.iptvUrl.trim() ? this.change({action: 'iptv', url: this.iptvUrl.trim()}) : null;
        },
        save() {
            return this.change(this.picked === OTHER ? {action: 'enter', url: this.url.trim()} :
                {action: 'select', guide: this.picked});
        },
    },
    async mounted() {
        globalThis.addEventListener('box-saved', this.load);  // the other kind of box may need other things
        await this.load();
    },
    unmounted() {
        globalThis.removeEventListener('box-saved', this.load);
    },
    template: `
    <section v-if="shown">
      <template v-if="source.pictures === false && !hidePictures">
        <h2 class="h5">Artwork and show details</h2>
        <div class="card card-body shadow-sm mb-4" id="noPictures"><p class="mb-2">Posters, ratings and cast are off until a
          free TMDB key is given.</p><PicturesKey /></div>
      </template>
      <!-- Setup's step is the heading there, and closes it: nothing to fold away -->
      <component :is="hidePictures ? 'div' : 'details'" :open="!hidePictures && open">
      <summary class="h5" v-if="!hidePictures">Enhanced TV guide <small class="text-body-secondary fw-normal">{{ source.for_phoenix ? '' : '(optional)' }}</small></summary>
      <!-- on Setup the steps sit in the step's own panel, as the IPTV ones do -->
      <form :class="{'card card-body shadow-sm': !hidePictures}" @submit.prevent="save">
        <component :is="stage ? 'FlowStep' : 'div'" v-bind="step(1, ownGuide ? 'Your guide' : 'Choose the guide for your area')">
        <p v-if="ownGuide" class="mb-3" id="ownGuide">{{ ownAddress ? 'Your guide comes from ' + ownAddress + '.' :
          'Give the address of your XMLTV guide.' }}</p>
        <template v-else>
        <div v-if="missing" :class="['alert', 'py-2', forPhoenix ? 'alert-warning' : 'alert-light']" id="noGuide">
          {{ forPhoenix ? 'No guide is chosen yet. Choose one for your area to get a guide with pictures on the TV.' :
          'You do not need this for a Fetch box. It makes a guide with pictures for Phoenix or another player.' }}<span v-if="source.suggested" id="guideSuggested">
          Your box's channels suggest {{ source.suggested }}.</span></div>
        <p v-else class="mb-3">In use: <strong>{{ source.guide }}</strong><span v-if="source.picked" id="guidePicked"> · picked from
          your box's channels. Change it if that is not your area.</span></p>
        <p class="form-text mt-0">This is the guide EPG-Art-Enhancer will use.</p>
        </template>
        <div v-if="!source.can_change" class="alert alert-info py-2 mb-0" id="noAddress">To have a guide, run
          <code>./setup.sh</code> again on this server and say yes to it. Or set <code>BIND_ADDRESS</code> in <code>.env</code>
          to this server's address, then run <code>./restart.sh</code>.</div>
        <template v-else>
          <template v-if="!ownGuide">
            <label class="form-label" for="guideName">Guide</label>
            <select class="form-select mb-3" id="guideName" v-model="picked">
              <option value="" disabled>Choose a guide</option>
              <option v-for="name in source.guides" :key="name" :value="name">{{ name }}</option>
              <option :value="OTHER">Another address…</option>
            </select>
          </template>
          <template v-if="picked === OTHER">
            <label class="form-label" for="guideUrl">XMLTV address</label>
            <input class="form-control mb-3" id="guideUrl" type="url" v-model="url" autocomplete="off"
                   :placeholder="ownAddress ? 'Now from ' + ownAddress : 'http://guide.example.lan/guide.xml'">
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
        <div v-if="source.for_phoenix && !missing" class="form-text mt-3" id="iptvListings">
          <template v-if="hideIptv"></template>
          <div v-else-if="'iptv' in source" id="iptv">
            <label class="form-label" for="iptvUrl">Listings of IPTV channels{{ source.iptv ? ', now from ' + source.iptv : '' }}</label>
            <div class="input-group input-group-sm mb-1">
              <input class="form-control" id="iptvUrl" type="url" v-model="iptvUrl" autocomplete="off" @keydown.enter.prevent="addIptv"
                     placeholder="http://192.168.1.10:9191/output/epg?tvg_id_source=tvg_id">
              <button type="button" class="btn btn-outline-primary" id="addIptv" @click="addIptv" :disabled="busy || !iptvUrl.trim()">Add</button>
              <button v-if="source.iptv" type="button" class="btn btn-outline-secondary" id="stopIptv" :disabled="busy"
                      @click="change({action: 'iptv-none'})">Stop</button>
            </div>
            <a :href="STEPS + '#5-add-iptv-channels'" target="_blank" rel="noopener">How to add IPTV channels</a>
          </div>
          <p v-else class="mb-0" id="iptv">IPTV channels? <a v-if="source.address" :href="source.address + '/guide'" target="_blank" rel="noopener">Add
            their listings</a><template v-else>Add their listings</template>, and
            <a :href="STEPS + '#5-add-iptv-channels'" target="_blank" rel="noopener">follow the steps</a>.</p>
        </div>
        </component>
        <component :is="stage ? 'FlowStep' : 'div'" v-bind="step(2, 'Show it on your TV')">
        <div v-if="source.for_phoenix && !missing" class="form-text mt-3" id="usePhoenix">
          <p class="mb-1" v-if="source.address" id="guideAddress">{{ ownGuide ? 'Address of the guide for your TV' : 'Address of the enhanced guide' }}: <a :href="source.address + '/guide.xml'" target="_blank"
            rel="noopener">{{ source.address }}/guide.xml</a></p>
          <div v-if="source.phoenix_command" class="mb-3" id="phoenixCommand">
            <label class="form-label mb-1" for="command">To show this guide on the TV, run this in a terminal on your computer. It asks for the
              password of Phoenix's <code>root</code> user, chosen when you set up Phoenix, and says <em>Guide saved</em>.</label>
            <textarea class="form-control form-control-sm font-monospace" id="command" ref="command" rows="6" readonly
                      :value="source.phoenix_command" @focus="$event.target.select()"></textarea>
            <button type="button" class="btn btn-sm btn-outline-secondary mt-2" id="copyCommand" @click="copy">
              <i :class="['bi', 'me-1', copyLabel === 'Copied' ? 'bi-check2' : 'bi-clipboard']" aria-hidden="true"></i>{{ copyLabel }}</button>
            <a class="ms-2" :href="STEPS + '#4-put-the-guide-on-the-tv'" target="_blank" rel="noopener">What it does</a>
          </div>
          <p v-else class="mb-1">Next, <a :href="STEPS + '#4-put-the-guide-on-the-tv'" target="_blank" rel="noopener">have your
            Phoenix box use this guide</a>.</p>
        </div>
        <p v-else-if="stage" class="form-text mb-0" id="boxFirst">Connect your box first, under Your box.</p>
        </component>
      </form>
      </component>
    </section>
    `
};
