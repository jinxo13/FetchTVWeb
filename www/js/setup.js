// The Setup page: each part as it is now, what is wrong with it, and the forms to put it right.
import {copyFrom} from './utils.js';
import guideSource from './guide-source.js';
import iptvFlow from './iptv-flow.js';
import removeIptv from './remove-iptv.js';
import picturesKey from './pictures-key.js';
import settings, {send} from './settings.js';

const REFRESH_MS = 3000;  // while a scan runs or the guide is built
const STEPS = 'https://github.com/jinxo13/FetchTVWeb/blob/main/docs/guide.md';
const LOOK = {
    ok: {icon: 'bi-check-circle-fill text-success', word: 'Done'},
    todo: {icon: 'bi-circle text-secondary', word: 'To do'},
    problem: {icon: 'bi-exclamation-triangle-fill text-danger', word: 'Needs attention'},
    skipped: {icon: 'bi-dash-circle text-secondary', word: 'Skipped'},
};
const FORMS = new Set(['box', 'pictures', 'guide', 'iptv']);  // the steps with something to fill in here
const OPENED = new Set(['box', 'guide']);  // those opened by themselves when there is something to do

// what the user has and wants: {name, label, options: [value, words]}, and whether only a Phoenix box can change it
const HAVE = [
    {name: 'box', label: 'Box', options: [['phoenix', 'Phoenix'], ['fetch', 'Fetch']]},
    {name: 'pictures', label: 'Artwork', options: [['normal', 'Standard'], ['enhanced', 'Enhanced']]},
    {name: 'epg', label: 'TV guide', phoenix: true, options: [['standard', 'Standard'], ['setup', 'Enhanced'], ['own', 'Custom']]},
    {name: 'iptv', label: 'IPTV', phoenix: true,
        options: [['none', 'None'], ['build', 'Dispatcharr'], ['existing', 'Custom']]},
];

export default function setup() {
    return {setupElement};
}

function percent(progress) {
    return progress.total ? Math.round(100 * progress.done / progress.total) : 100;
}

const setupElement = {
    components: {BoxForm: settings().settingsElement, GuideForm: guideSource().guideSourceElement,
        PicturesKey: picturesKey().picturesKeyElement,
        IptvFlow: iptvFlow().iptvFlowElement,
        RemoveIptv: removeIptv().removeIptvElement},
    data() {
        return {status: null, open: {}, error: '', busy: false,
            copyLabel: 'Copy report', admin: {user: '', password: ''}, LOOK, STEPS};
    },
    computed: {
        choicesShown() {
            // the box is asked first. What only Phoenix can change is still shown to a Fetch owner, but locked
            const box = this.status.have.box;
            return HAVE.filter((item) => item.name === 'box' || box)
                .map((item) => ({...item, ...this.barred(item, box)}));
        },
        working() {
            return !!this.status?.steps.some((step) => step.checks.some((check) => check.progress));
        },
    },
    methods: {
        percent,
        /** Which of a choice's buttons cannot be pressed, and why: {off: [values], why} */
        barred(item, box) {
            if (item.phoenix && box === 'fetch') {
                return {off: item.options.map(([value]) => value), why: 'Needs a Phoenix box', unseen: true};  // the greyed buttons show it
            }
            if (item.name === 'iptv' && this.status.have.epg === 'standard') {  // the box's own guide has no IPTV channels
                return {off: ['build', 'existing'], why: 'IPTV needs an Enhanced or Custom TV guide'};
            }
            return {off: [], why: ''};
        },
        /** Where ./setup.sh put a part, at this page's own host when the server does not say */
        address(part) {
            const found = this.status.defaults || {};
            const usual = part === 'relay' ? 5007 : 9191;
            return `http://${found.host || globalThis.location.hostname}:${found[part + '_port'] || usual}`;
        },
        /** The IPTV path says each thing in its own step: closed, only what is next is said */
        shownChecks(step) {
            if (step.id !== 'iptv' || this.status.have.iptv === 'none') {
                return step.checks;
            }
            const next = step.checks.find((check) => check.progress) || step.checks.find((check) => check.state !== 'ok');
            if (this.open.iptv) {
                return [];
            }
            const main = next || step.checks.find((check) => 'count' in check) || step.checks[0];
            return [main, ...step.checks.filter((check) => check.note && check !== main)];
        },
        /** Channels on their way onto the box: said beside the step, which is otherwise only green */
        adding(step) {
            return step.checks.some((check) => check.detail === 'adding');
        },
        word(step) {
            return this.adding(step) ? 'Adding channels' : LOOK[step.state].word;
        },
        async copyCommand(event) {
            const button = event.currentTarget;
            const copied = await copyFrom(button.previousElementSibling);
            button.textContent = copied ? 'Copied' : 'Selected: press Ctrl+C';
        },
        /** How far the two guide steps are; null where there is only the one form to show */
        guideStage(step) {
            const {box, epg} = this.status.have;
            if (box !== 'phoenix' || epg === 'standard') {
                return null;
            }
            return {built: step.checks.some((check) => check.built), shown: step.state === 'ok'};
        },
        hasForm(step) {
            // IPTV that is already there has nothing to give here: its listings go with the guide. The box's own
            // guide has no source to choose: only the command that gives it back.
            return FORMS.has(step.id) && (step.id !== 'iptv' || this.status.have.iptv !== 'none')
                && (step.id !== 'guide' || this.status.have.epg !== 'standard')
                && (step.id !== 'pictures' || this.status.have.pictures !== 'normal');  // no key to give for the standard ones
        },
        show(status) {
            this.status = status;
            this.error = '';
            for (const step of status.steps) {
                // open what is needed, once: after that it stays as the user left it
                if (!(step.id in this.open) && FORMS.has(step.id)) {
                    this.open[step.id] = OPENED.has(step.id) && !['ok', 'skipped'].includes(step.state);
                }
            }
        },
        async load() {
            clearTimeout(this.timer);
            if (this.busy) {
                this.stale = true;  // something changed since the one being made was asked for
                return;
            }
            this.busy = true;
            try {
                const {ok, answer} = await send('setup/status');
                if (ok) {
                    this.show(answer);
                } else {
                    this.error = answer.error || 'The setup could not be checked';
                }
            } catch (err) {
                console.log(err);
                this.error = 'The server could not be reached';
            } finally {
                this.busy = false;
            }
            if (this.stale) {
                this.stale = false;
                await this.load();
                return;
            }
            this.watchWork();
        },
        /** Asks again while something is going on */
        watchWork() {
            clearTimeout(this.timer);
            if (this.working && !this.gone) {
                this.timer = setTimeout(this.load, REFRESH_MS);
            }
        },
        /** One look at the box with an admin login, which is not kept */
        async verify() {
            try {
                const {ok, answer} = await send('setup/iptv/verify', this.admin);
                this.admin.password = '';
                if (ok) {
                    this.show(answer);
                } else {
                    this.error = answer.error || 'The box could not be checked';
                }
            } catch (err) {
                console.log(err);
                this.error = 'The server could not be reached';
            }
        },
        async choose(choices) {
            try {
                const {ok, answer} = await send('setup/choices', choices);
                if (ok) {
                    this.show(answer);
                    this.stale = this.busy;  // a check still running knows nothing of this choice
                    this.watchWork();
                } else {
                    this.error = answer.error || 'That was not saved';
                }
            } catch (err) {
                console.log(err);
                this.error = 'The server could not be reached';
            }
        },
        skip(step) {
            const others = this.status.skipped.filter((id) => id !== step.id);
            this.open[step.id] = false;
            return this.choose({skipped: step.state === 'skipped' ? others : [...others, step.id]});
        },
        async copyReport() {
            await this.$nextTick();
            this.copyLabel = await copyFrom(this.$refs.report) ? 'Copied' : 'Selected: press Ctrl+C (⌘C on a Mac)';
        },
    },
    mounted() {
        globalThis.addEventListener('box-saved', this.load);
        globalThis.addEventListener('guide-saved', this.load);
        return this.load();
    },
    unmounted() {
        this.gone = true;
        clearTimeout(this.timer);
        globalThis.removeEventListener('box-saved', this.load);
        globalThis.removeEventListener('guide-saved', this.load);
    },
    template: `
    <div>
      <p class="text-body-secondary">Each part is checked as it is now. Only your box is needed: the rest is optional.</p>
      <div v-if="error" class="alert alert-danger py-2" role="alert">{{ error }}</div>
      <div v-if="!status && !error" role="status"><span class="spinner-border spinner-border-sm me-2" aria-hidden="true"></span>Checking…</div>
      <div v-if="status" class="row g-4">
        <aside class="col-lg-4">
          <!-- stays in view beside a long step, on a screen wide enough for two columns -->
          <div class="sticky-lg-top overflow-auto" style="top: 1rem; max-height: calc(100vh - 2rem);">
            <section class="card shadow-sm mb-3" id="have">
              <div class="card-body">
                <h2 class="h5">Choose your preferred configuration</h2>
                <div v-for="item in choicesShown" :key="item.name" class="d-flex flex-wrap align-items-center gap-2 mb-2">
                  <span class="text-body-secondary" style="width: 5.5rem;" :id="'have-' + item.name">{{ item.label }}</span>
                  <div class="btn-group btn-group-sm" role="group" :aria-labelledby="'have-' + item.name"
                       :aria-describedby="item.why ? 'needs-' + item.name : null">
                    <button v-for="[value, words] in item.options" :key="value" type="button" :id="item.name + '-' + value"
                            :class="['btn', status.have[item.name] === value ? 'btn-primary' : item.off.includes(value) ? 'btn-outline-secondary' : 'btn-outline-primary']"
                            :aria-pressed="status.have[item.name] === value" :disabled="item.off.includes(value)"
                            @click="choose({[item.name]: value})">{{ words }}</button>
                  </div>
                  <small v-if="item.why" :class="item.unseen ? 'visually-hidden' : 'text-body-secondary'" :id="'needs-' + item.name">{{ item.why }}</small>
                </div>
              </div>
            </section>
            <nav class="list-group shadow-sm mb-3" id="overview" aria-label="Steps">
              <a v-for="(step, number) in status.steps" :key="step.id" :href="'#step-' + step.id" @click="hasForm(step) && (open[step.id] = true)"
                 class="list-group-item list-group-item-action d-flex align-items-center gap-2"
                 :class="{'list-group-item-success': step.state === 'ok'}">
                <i :class="['bi', LOOK[step.state].icon]" aria-hidden="true"></i>
                <span>{{ number + 1 }}. {{ step.title }}</span>
                <small class="text-body-secondary ms-auto" :class="{'visually-hidden': step.state === 'ok' && !adding(step)}">
                  <span v-if="adding(step)" class="spinner-border spinner-border-sm me-1" aria-hidden="true"></span>{{ word(step) }}</small>
              </a>
            </nav>
            <div class="d-flex gap-2">
              <button type="button" class="btn btn-outline-secondary" id="again" @click="load" :disabled="busy">
                <span v-if="busy" class="spinner-border spinner-border-sm me-1" aria-hidden="true"></span>Check again</button>
              <button type="button" class="btn btn-outline-secondary" id="copyReport" @click="copyReport">{{ copyLabel }}</button>
            </div>
            <div class="form-text">The report lists versions and results only: no addresses, names or keys.</div>
            <textarea class="form-control form-control-sm font-monospace mt-2" ref="report" rows="9" readonly
                      aria-label="Report" :value="status.report"></textarea>
          </div>
        </aside>
        <div class="col-lg-8">
          <section v-for="(step, number) in status.steps" :key="step.id" :id="'step-' + step.id" class="card shadow-sm mb-3"
                   :class="{'bg-success-subtle border-success-subtle': step.state === 'ok'}">
            <div class="card-body">
              <h2 class="h5 d-flex align-items-center gap-2">
                <i :class="['bi', LOOK[step.state].icon]" aria-hidden="true"></i>
                <span>{{ number + 1 }}. {{ step.title }}</span>
                <small class="text-body-secondary fw-normal fs-6 ms-auto" :class="{'visually-hidden': step.state === 'ok' && !adding(step)}">
                  <span v-if="adding(step)" class="spinner-border spinner-border-sm me-1" aria-hidden="true"></span>{{ word(step) }}{{ step.optional && step.state === 'todo' ? ' · optional' : '' }}</small>
              </h2>
              <div v-for="(check, index) in shownChecks(step)" :key="index" class="mb-2">
                <p class="mb-1" :class="{'text-danger': check.state === 'problem'}">{{ check.message }}</p>
                <div v-if="check.progress" class="progress" role="progressbar" :aria-label="step.title" aria-valuemin="0"
                     aria-valuemax="100" :aria-valuenow="check.progress.total ? percent(check.progress) : null">
                  <div class="progress-bar" :class="{'progress-bar-striped progress-bar-animated': !check.progress.total}"
                       :style="{width: percent(check.progress) + '%'}">{{ check.progress.total ? percent(check.progress) + '%' : '' }}</div>
                </div>
                <div v-if="check.command" class="mt-2">
                  <textarea class="form-control form-control-sm font-monospace" id="restoreCommand" rows="5" readonly
                            aria-label="Command" :value="check.command" @focus="$event.target.select()"></textarea>
                  <button type="button" class="btn btn-sm btn-outline-secondary mt-2" id="copyRestore" @click="copyCommand">Copy</button>
                </div>
                <form v-if="check.confirm === 'verify'" class="row g-2 mt-1" id="verifyForm" @submit.prevent="verify">
                  <div class="col-sm-4"><input class="form-control form-control-sm" id="verifyUser" v-model="admin.user" required
                       placeholder="Tvheadend admin user" aria-label="Tvheadend admin user" autocomplete="off"></div>
                  <div class="col-sm-4"><input class="form-control form-control-sm" id="verifyPassword" v-model="admin.password" required
                       type="password" placeholder="Password" aria-label="Password" autocomplete="off"></div>
                  <div class="col-auto"><button type="submit" class="btn btn-sm btn-outline-primary">Check once</button></div>
                  <div class="form-text mt-0">Used for this only, and not saved.</div>
                </form>
                <button v-else-if="check.confirm" type="button" class="btn btn-sm btn-success mt-2"
                        :id="check.confirm === 'guide_seen' ? 'guideSeen' : 'guideRestored'"
                        @click="choose({[check.confirm]: true})">{{ check.confirm === 'guide_seen' ? 'My TV shows it' : 'I have run it' }}</button>
                <p v-if="check.fix" class="small mb-0">Run this on the computer with FetchTVWeb: <code>{{ check.fix }}</code></p>
              </div>
              <RemoveIptv v-if="step.id === 'iptv' && status.iptv?.on_box && !adding(step)" class="mb-2" @changed="load" />
              <p v-if="step.id === 'channels'" class="mb-0"><a href="index.html#channels">Open FetchTVWeb's Channels page</a></p>
              <div v-if="open[step.id] && hasForm(step)" class="my-3">
                <BoxForm v-if="step.id === 'box'" :box-type="status.have.box" @box-type="choose({box: $event})" />
                <PicturesKey v-else-if="step.id === 'pictures'" />
                <GuideForm v-else-if="step.id === 'guide'" :key="status.have.epg" :own-guide="status.have.epg === 'own'" hide-pictures
                            :dispatcharr-url="status.have.iptv === 'build' ? '' : status.dispatcharr_url"
                            :hide-iptv="status.have.iptv !== 'none'" :stage="guideStage(step)" />
                <IptvFlow v-else-if="step.id === 'iptv'" :key="status.have.iptv" :custom="status.have.iptv === 'existing'" :status="status" :usual-dispatcharr="address('dispatcharr')"
                          :usual-relay="address('relay')" @changed="load" />
              </div>
              <!-- below the open form, so Close is where the reading ends -->
              <div class="d-flex gap-2" v-if="hasForm(step) || step.optional">
                <button v-if="hasForm(step)" type="button" class="btn btn-sm btn-outline-primary toggle"
                        :aria-expanded="!!open[step.id]" @click="open[step.id] = !open[step.id]">{{ open[step.id] ? 'Close' : step.state === 'ok' ? 'Change' : 'Set up' }}</button>
                <button v-if="step.optional && step.state !== 'ok'" type="button" class="btn btn-sm btn-link skip"
                        @click="skip(step)">{{ step.state === 'skipped' ? 'Do not skip' : 'Skip' }}</button>
              </div>
            </div>
          </section>
        </div>
      </div>
    </div>
    `
};
