// The Setup page: a summary of what is set up, and a page for each area with its choice and the forms to change it.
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
// the areas in the menu. choice: what is chosen there
const AREAS = [
    {id: 'box', title: 'Your box', icon: 'bi-hdd-network', choice: 'box'},
    {id: 'pictures', title: 'Artwork', icon: 'bi-image', choice: 'pictures'},
    {id: 'guide', title: 'TV guide', icon: 'bi-calendar3', choice: 'epg'},
    {id: 'iptv', title: 'IPTV channels', icon: 'bi-broadcast', choice: 'iptv'},
    {id: 'channels', title: 'Channel check', icon: 'bi-check2-square'},
];
const SUMMARY = 'summary';

// what the user has and wants: {name, label, options: [value, words]}, and whether only a Phoenix box can change it
const HAVE = [
    {name: 'box', label: 'Box', options: [['phoenix', 'Phoenix'], ['fetch', 'Fetch']]},
    {name: 'pictures', label: 'Artwork', options: [['normal', 'Standard'], ['enhanced', 'Enhanced']]},
    {name: 'epg', label: 'TV guide', phoenix: true, options: [['standard', 'Standard'], ['setup', 'Enhanced'], ['own', 'Custom']],
        about: {standard: 'The guide your box has already: there is nothing to set up.',
            setup: "A guide for your area, with pictures, in place of your box's own.",
            own: 'A guide of your own, from an address you give.'}},
    {name: 'iptv', label: 'IPTV', phoenix: true,
        options: [['none', 'None'], ['build', 'Dispatcharr'], ['existing', 'Custom']],
        about: {none: "FetchTVWeb won't manage internet channels. Any already on your box stay there; those it added "
                + 'can be taken off with Remove IPTV channels.',
            build: 'Internet channels gathered in Dispatcharr, from a playlist or a free source.',
            existing: 'Internet channels from your own playlist or Xtream login, without Dispatcharr.'}},
];

export default function setup() {
    return {setupElement};
}

/** The area in the page's address, so that reloading stays on it */
function areaAsked() {
    const asked = (globalThis.location?.hash || '').slice(1);
    return AREAS.some((area) => area.id === asked) ? asked : SUMMARY;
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
        return {status: null, area: areaAsked(), error: '', busy: false,
            copyLabel: 'Copy report', admin: {user: '', password: ''}, LOOK, STEPS};
    },
    computed: {
        /** The areas to show: until the box's type is known only the box is asked about */
        areas() {
            const box = this.status.have.box;
            return AREAS.map((area) => ({...area, step: this.status.steps.find((step) => step.id === area.id),
                item: HAVE.find((item) => item.name === area.choice)}))
                .filter((area) => area.id === 'box' || (area.id === 'channels' ? area.step : box))
                .map((area) => ({...area, item: area.item && {...area.item, ...this.barred(area.item, box)},
                    // the box's own guide has nothing to set up, and is there all the same
                    state: area.step?.state || (area.id === 'guide' && this.status.have.epg === 'standard' ? 'ok' : '')}));
        },
        current() {
            return this.areas.find((area) => area.id === this.area);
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
        /** What is said of a step in the summary: for IPTV only what is next, as its path says the rest */
        shortChecks(step) {
            if (step.id !== 'iptv' || this.status.have.iptv === 'none') {
                return step.checks;
            }
            const next = step.checks.find((check) => check.progress) || step.checks.find((check) => check.state !== 'ok');
            const main = next || step.checks.find((check) => 'count' in check) || step.checks[0];
            return [main, ...step.checks.filter((check) => check.note && check !== main)];
        },
        /** On its own page: the IPTV path shows how far it is, so only what it does not say is said above it */
        shownChecks(step) {
            if (step.id !== 'iptv' || !this.hasForm(step)) {
                return step.checks;
            }
            return step.checks.filter((check) => check.confirm || check.note || check.state === 'problem');
        },
        /** The channel check has nothing to set up or change: it is only looked at */
        buttonWords(area) {
            if (area.id === 'channels') {
                return 'Open';
            }
            return area.step && area.step.state !== 'ok' ? 'Set up' : 'Change';
        },
        /** What the option chosen in an area means; said in place of that where it cannot be chosen */
        about(area) {
            return area.item?.why || area.item?.about?.[this.status.have[area.item.name]] || '';
        },
        /** The words of what is chosen in an area */
        chosen(area) {
            return area.item?.options.find(([value]) => value === this.status.have[area.item.name])?.[1] || '';
        },
        go(area) {
            this.area = area;
            const address = area === SUMMARY ? globalThis.location.pathname + globalThis.location.search : '#' + area;
            globalThis.history?.replaceState(null, '', address);
        },
        follow() {
            this.area = areaAsked();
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
            if (this.area !== SUMMARY && !this.current) {  // the choice took the area away
                this.go(SUMMARY);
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
        globalThis.addEventListener('hashchange', this.follow);
        return this.load();
    },
    unmounted() {
        this.gone = true;
        clearTimeout(this.timer);
        globalThis.removeEventListener('box-saved', this.load);
        globalThis.removeEventListener('guide-saved', this.load);
        globalThis.removeEventListener('hashchange', this.follow);
    },
    template: `
    <div>
      <p class="text-body-secondary">Each part is checked as it is now. Only your box is needed: the rest is optional.</p>
      <div v-if="error" class="alert alert-danger py-2" role="alert">{{ error }}</div>
      <div v-if="!status && !error" role="status"><span class="spinner-border spinner-border-sm me-2" aria-hidden="true"></span>Checking…</div>
      <div v-if="status" class="row g-4">
        <aside class="col-lg-3">
          <div class="sticky-lg-top" style="top: 1rem;">
          <nav class="list-group shadow-sm mb-2" id="menu" aria-label="Settings">
            <a href="#summary" id="menu-summary" class="list-group-item list-group-item-action d-flex align-items-center gap-2"
               :class="{active: area === 'summary'}" :aria-current="area === 'summary' ? 'page' : null" @click.prevent="go('summary')">
              <i class="bi bi-house" aria-hidden="true"></i><span>Summary</span></a>
            <a v-for="each in areas" :key="each.id" :href="'#' + each.id" :id="'menu-' + each.id"
               class="list-group-item list-group-item-action d-flex align-items-center gap-2"
               :class="{active: area === each.id}" :aria-current="area === each.id ? 'page' : null" @click.prevent="go(each.id)">
              <i :class="['bi', each.icon]" aria-hidden="true"></i><span>{{ each.title }}</span>
              <span v-if="each.state" class="ms-auto">
                <span v-if="each.step && adding(each.step)" class="spinner-border spinner-border-sm" aria-hidden="true"></span>
                <i v-else :class="['bi', LOOK[each.state].icon, {'text-white': area === each.id}]" aria-hidden="true"></i>
                <span class="visually-hidden">{{ each.step ? word(each.step) : LOOK[each.state].word }}</span></span>
            </a>
          </nav>
          <button type="button" class="btn btn-sm btn-outline-secondary" id="again" @click="load" :disabled="busy">
            <span v-if="busy" class="spinner-border spinner-border-sm me-1" aria-hidden="true"></span>Check again</button>
          </div>
        </aside>

        <div class="col-lg-9" v-if="!current">
          <section class="card shadow-sm mb-3" id="summary">
            <div class="list-group list-group-flush">
              <div v-for="each in areas" :key="each.id" :id="'summary-' + each.id" class="list-group-item py-3">
                <div class="d-flex align-items-start gap-2">
                  <i :class="['bi', each.state ? LOOK[each.state].icon : 'bi-dash-circle text-secondary']" aria-hidden="true"></i>
                  <div class="flex-grow-1 min-w-0">
                    <h2 class="h6 mb-1">{{ each.title }}
                      <span v-if="chosen(each)" class="fw-normal text-body-secondary">· {{ chosen(each) }}</span>
                      <span v-if="each.step" class="fw-normal text-body-secondary" :class="{'visually-hidden': each.step.state === 'ok' && !adding(each.step)}">
                        · <span v-if="adding(each.step)" class="spinner-border spinner-border-sm me-1" aria-hidden="true"></span>{{ word(each.step) }}</span></h2>
                    <template v-if="each.step">
                      <div v-for="(check, index) in shortChecks(each.step)" :key="index">
                        <p class="small mb-1" :class="{'text-danger': check.state === 'problem'}">{{ check.message }}</p>
                        <div v-if="check.progress" class="progress mb-1" role="progressbar" :aria-label="each.title">
                          <div class="progress-bar" :class="{'progress-bar-striped progress-bar-animated': !check.progress.total}"
                               :style="{width: percent(check.progress) + '%'}"></div>
                        </div>
                      </div>
                    </template>
                    <p v-else class="small mb-0">{{ about(each) }}</p>
                  </div>
                  <button type="button" class="btn btn-sm open"
                          :class="each.step && ['todo', 'problem'].includes(each.step.state) ? 'btn-primary' : 'btn-outline-primary'"
                          :aria-label="'Open ' + each.title" @click="go(each.id)">{{ buttonWords(each) }}</button>
                </div>
              </div>
            </div>
          </section>
          <div class="d-flex gap-2">
            <button type="button" class="btn btn-outline-secondary" id="copyReport" @click="copyReport">{{ copyLabel }}</button>
          </div>
          <div class="form-text">The report lists versions and results only: no addresses, names or keys.</div>
          <textarea class="form-control form-control-sm font-monospace mt-2" ref="report" rows="9" readonly
                    aria-label="Report" :value="status.report"></textarea>
        </div>

        <div class="col-lg-9" v-else>
          <section :key="current.id" :id="'step-' + current.id" class="card shadow-sm mb-3">
            <div class="card-body">
              <h2 class="h5 d-flex align-items-center gap-2">
                <i v-if="current.state" :class="['bi', LOOK[current.state].icon]" aria-hidden="true"></i>
                <span>{{ current.step ? current.step.title : current.title }}</span>
                <small v-if="current.step" class="text-body-secondary fw-normal fs-6 ms-auto">
                  <span v-if="adding(current.step)" class="spinner-border spinner-border-sm me-1" aria-hidden="true"></span>{{ word(current.step) }}{{ current.step.optional && current.step.state === 'todo' ? ' · optional' : '' }}</small>
              </h2>
              <div v-if="current.item" class="d-flex flex-wrap align-items-center gap-2 border-bottom pb-3 mb-3" id="have">
                <span class="text-body-secondary" :id="'have-' + current.item.name">{{ current.item.label }}</span>
                <div class="btn-group btn-group-sm" role="group" :aria-labelledby="'have-' + current.item.name"
                     :aria-describedby="current.item.why ? 'needs-' + current.item.name : null">
                  <button v-for="[value, words] in current.item.options" :key="value" type="button" :id="current.item.name + '-' + value"
                          :class="['btn', status.have[current.item.name] === value ? 'btn-primary' : current.item.off.includes(value) ? 'btn-outline-secondary' : 'btn-outline-primary']"
                          :aria-pressed="status.have[current.item.name] === value" :disabled="current.item.off.includes(value)"
                          @click="choose({[current.item.name]: value})">{{ words }}</button>
                </div>
                <small v-if="current.item.why" :class="current.item.unseen ? 'visually-hidden' : 'text-body-secondary'" :id="'needs-' + current.item.name">{{ current.item.why }}</small>
              </div>
              <p v-if="current.item?.about" class="mb-2 about">{{ about(current) }}</p>
              <template v-if="current.step">
                <div v-for="(check, index) in shownChecks(current.step)" :key="index" class="mb-2">
                  <p class="mb-1" :class="{'text-danger': check.state === 'problem'}">{{ check.message }}</p>
                  <div v-if="check.progress" class="progress" role="progressbar" :aria-label="current.title" aria-valuemin="0"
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
                <RemoveIptv v-if="current.id === 'iptv' && status.iptv?.on_box && !adding(current.step)" class="mb-2" @changed="load" />
                <p v-if="current.id === 'channels'" class="mb-0"><a href="index.html#channels">Open FetchTVWeb's Channels page</a></p>
                <div v-if="hasForm(current.step)" class="my-3">
                  <BoxForm v-if="current.id === 'box'" :box-type="status.have.box" @box-type="choose({box: $event})" />
                  <PicturesKey v-else-if="current.id === 'pictures'" />
                  <GuideForm v-else-if="current.id === 'guide'" :key="status.have.epg" :own-guide="status.have.epg === 'own'" hide-pictures
                              :dispatcharr-url="status.have.iptv === 'build' ? '' : status.dispatcharr_url"
                              :hide-iptv="status.have.iptv !== 'none'" :stage="guideStage(current.step)" />
                  <IptvFlow v-else-if="current.id === 'iptv'" :key="status.have.iptv" :custom="status.have.iptv === 'existing'" :status="status"
                            :usual-dispatcharr="address('dispatcharr')" :usual-relay="address('relay')" :login="admin" @changed="load" />
                </div>
                <button v-if="current.step.optional && current.step.state !== 'ok'" type="button" class="btn btn-sm btn-link skip ps-0"
                        @click="skip(current.step)">{{ current.step.state === 'skipped' ? 'Do not skip' : 'Skip' }}</button>
              </template>
            </div>
          </section>
        </div>
      </div>
    </div>
    `
};
