// The Settings page: which box the app talks to, finding it on the network, and testing the connection.
export default function settings() {
    return {settingsElement};
}

const STEPS = [['reached', 'Box found'], ['login', 'Login accepted'], ['channels', 'Can see channels'],
    ['record', 'Can record']];

export async function send(path, body) {
    const options = body === undefined ? {cache: 'no-store'} :
        {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)};
    const response = await fetch(path, options);
    let answer = {};
    try {
        answer = await response.json();
    } catch (err) {
        console.log('The answer to ' + path + ' is not JSON: ' + err);
    }
    return {ok: response.ok, answer};
}

const settingsElement = {
    props: {boxType: String},  // the type chosen on the Setup page, which is then not asked again here
    emits: ['box-type'],
    data() {
        return {
            form: {type: 'fetch', address: '', port: 9981, username: '', password: '', activation_code: '', pin: '',
                fetch_address: '', fetch_port: 49152},
            saved: null,
            network: '',
            searched: '',
            found: null,
            others: [],
            test: null,
            busy: '',
            error: '',
            message: '',
            code: '',
            codeShown: false,
            connected: false,
        };
    },
    watch: {
        boxType(type) {
            if (type) {
                this.form.type = type;
            }
        },
        'form.type'() {
            this.found = null;  // those found were boxes of the other type
            this.others = [];
            this.test = null;
            this.error = '';
            this.message = '';
        },
    },
    computed: {
        steps() {
            // only the steps that were tried: a Fetch test has no permission to record to check
            return this.test ? STEPS.filter(([key]) => key in this.test.steps)
                .map(([key, label]) => ({key, label, done: !!this.test.steps[key]})) : [];
        },
        passwordHint() {
            return this.saved?.has_password ? 'Saved: leave blank to keep it' : '';
        },
        /** Which of the form's address and port are those of the type of box chosen */
        addressKey() {
            return this.form.type === 'fetch' ? 'fetch_address' : 'address';
        },
        portKey() {
            return this.form.type === 'fetch' ? 'fetch_port' : 'port';
        },
        chosen() {
            return this.form[this.addressKey];
        },
        addressHint() {
            if (this.form.type !== 'fetch') {
                return '';
            }
            return this.saved?.fetch_seen ? 'As Fetch says: ' + this.saved.fetch_seen : 'As Fetch says';
        },
        summary() {
            if (!this.test?.ok) {
                return '';
            }
            const {version, name, channels, listings} = this.test;
            if (this.form.type === 'fetch') {
                return (name ? name + ' · ' : '') + channels + ' channels';
            }
            return 'Tvheadend ' + version + ' · ' + channels + ' channels · ' + listings + ' guide listings';
        },
        /** Pairing is with the box saved, so not while another is being typed */
        canPair() {
            return this.form.type === 'phoenix' && !!this.saved?.address && this.form.address === this.saved.address;
        },
        fetchHint() {
            return this.saved?.has_fetch_login ? 'Set: leave blank to keep it' : '';
        },
    },
    methods: {
        async load() {
            const {ok, answer} = await send('settings');
            if (!ok) {
                this.error = answer.error || 'The settings could not be read';
                return;
            }
            this.saved = answer;
            for (const name of ['type', 'address', 'port', 'username', 'fetch_address', 'fetch_port']) {
                this.form[name] = answer[name];
            }
            this.form.type = this.boxType || this.form.type;
        },
        /** Runs one request at a time, showing what is happening and why it failed */
        async run(label, work) {
            if (this.busy) {
                return;
            }
            this.busy = label;
            this.error = '';
            this.message = '';
            this.connected = false;
            try {
                await work();
            } catch (err) {
                console.log(err);
                this.error = 'The server could not be reached';
            } finally {
                this.busy = '';
            }
        },
        find() {
            return this.run('find', async () => {
                this.found = null;
                this.others = [];
                const {ok, answer} = await send('settings/find',
                    {network: this.network.trim(), type: this.form.type});
                if (!ok) {
                    this.error = answer.error || 'The search failed';
                    return;
                }
                this.found = answer.found;
                this.searched = answer.network;
                this.others = answer.others || [];
                if (answer.found.length === 1) {
                    this.choose(answer.found[0]);  // nothing to choose between
                }
            });
        },
        /** Changes to the other type of box, and to the one found of it */
        async useOther(server) {
            this.form.type = this.form.type === 'fetch' ? 'phoenix' : 'fetch';
            this.$emit('box-type', this.form.type);  // the Setup page's own choice follows
            await Vue.nextTick();  // the change of type clears what was found
            this.found = [server];
            this.choose(server);
        },
        choose(server) {
            this.form[this.addressKey] = server.address;
            this.form[this.portKey] = server.port;
            this.test = null;
        },
        /** What the server is sent: the address and port are those of the type of box chosen */
        settings() {
            if (this.form.type !== 'fetch') {
                return this.form;
            }
            return {...this.form, address: this.form.fetch_address.trim(), port: this.form.fetch_port};
        },
        runTest() {
            return this.run('test', async () => {
                this.test = null;
                const {ok, answer} = await send('settings/test', this.settings());
                if (ok) {
                    this.test = answer;
                } else {
                    this.error = answer.error || 'The test failed';
                }
            });
        },
        showCode() {
            return this.run('code', async () => {
                const {ok, answer} = await send('settings/pair/start', {});
                this.codeShown = ok;
                if (!ok) {
                    this.error = answer.error || 'The box did not show a code';
                }
            });
        },
        pair() {
            return this.run('pair', async () => {
                const {ok, answer} = await send('settings/pair', {code: this.code.trim()});
                if (!ok) {
                    this.error = answer.error || 'The box was not paired';
                    return;
                }
                this.code = '';
                this.codeShown = false;
                this.saved.paired = true;
                this.message = 'Paired.' + (answer.version ? ' The box runs Phoenix ' + answer.version + '.' : '');
            });
        },
        save() {
            return this.run('save', async () => {
                const {ok, answer} = await send('settings', this.settings());
                this.test = answer.test || null;
                if (!ok) {
                    this.error = answer.error || 'The settings were not saved';
                    return;
                }
                this.saved = answer;
                this.form.password = this.form.pin = this.form.activation_code = '';
                this.message = 'Saved. The app is now using this box.';
                this.connected = true;
                globalThis.dispatchEvent(new Event('box-saved'));
            });
        },
    },
    mounted() {
        return this.load();
    },
    template: `
    <form class="card card-body shadow-sm" @submit.prevent="save">
      <!-- the box and where it is, beside how to get into it, where there is room for two columns -->
      <div class="row g-4">
      <div class="col-lg-6">
      <fieldset v-if="!boxType" class="mb-3">
        <legend class="form-label fs-6">Box type</legend>
        <div class="form-check form-check-inline">
          <input class="form-check-input" type="radio" id="typeFetch" value="fetch" v-model="form.type">
          <label class="form-check-label" for="typeFetch">Fetch</label>
        </div>
        <div class="form-check form-check-inline">
          <input class="form-check-input" type="radio" id="typePhoenix" value="phoenix" v-model="form.type">
          <label class="form-check-label" for="typePhoenix">Phoenix (Tvheadend)</label>
        </div>
      </fieldset>

      <div class="mb-3">
        <button type="button" class="btn btn-outline-primary" @click="find" :disabled="!!busy">
          <span v-if="busy === 'find'" class="spinner-border spinner-border-sm me-1" aria-hidden="true"></span>
          <i v-else class="bi bi-search me-1" aria-hidden="true"></i>Find my box</button>
        <div v-if="found" class="mt-2" role="status">
          <div v-if="found.length" class="list-group">
            <button type="button" class="list-group-item list-group-item-action found" v-for="server in found"
                    :key="server.address" :class="{active: server.address === chosen}" @click="choose(server)">
              <strong>{{ server.address }}</strong> · {{ form.type === 'fetch' ? server.name : server.name + ' server ' + server.version }}</button>
          </div>
          <div v-else-if="others.length" class="alert alert-info py-2 mb-0" id="otherType">
            <p class="mb-2">{{ form.type === 'fetch' ? 'No Fetch box was found, but a Phoenix box was. A box that has moved to Phoenix is set up as Phoenix.' :
              'No Phoenix box was found, but a Fetch box was.' }}</p>
            <button type="button" class="btn btn-sm btn-primary me-2 use-other" v-for="server in others" :key="server.address"
                    @click="useOther(server)">Use {{ server.address }} as {{ form.type === 'fetch' ? 'Phoenix' : 'Fetch' }}</button>
          </div>
          <div v-else-if="searched" class="small text-body-secondary">No box found on {{ searched }}. Check that it is on,
            or type its address, or another network to search.</div>
          <div v-else class="small text-body-secondary" id="whichNetwork">Your home network is not known here. Type it below:
            the start of this computer's address, then 0/24, such as 192.168.1.0/24.</div>
          <div class="input-group input-group-sm mt-2">
            <span class="input-group-text">Network</span>
            <input class="form-control" id="network" v-model="network" placeholder="192.168.1.0/24" autocomplete="off">
            <button type="button" class="btn btn-outline-secondary" @click="find" :disabled="!!busy">Search</button>
          </div>
        </div>
      </div>
        <div class="row g-2 mb-3">
          <div class="col-8">
            <label class="form-label" for="address">Address</label>
            <input class="form-control" id="address" v-model="form[addressKey]" :required="form.type !== 'fetch'"
                   :placeholder="addressHint" autocomplete="off">
          </div>
          <div class="col-4">
            <label class="form-label" for="port">Port</label>
            <input class="form-control" id="port" type="number" min="1" max="65535" v-model="form[portKey]" required>
          </div>
        </div>

      </div>
      <div class="col-lg-6">
      <template v-if="form.type === 'fetch'">
        <label class="form-label" for="code">Activation code</label>
        <input class="form-control mb-3" id="code" v-model="form.activation_code" :placeholder="fetchHint" autocomplete="off">
        <label class="form-label" for="pin">PIN</label>
        <input class="form-control mb-3" id="pin" type="password" v-model="form.pin" :placeholder="fetchHint" autocomplete="off">
        <div class="form-text mb-3"><p class="mb-1" id="whereCode">The activation code is on the box, under Settings › Device Info ›
          Options, and in the message you got when you ordered it. The PIN is the box's own.</p>
          Leave the address blank to use the one Fetch's service gives. One given here is used instead to play recordings.</div>
      </template>

      <template v-else>
        <label class="form-label" for="username">Tvheadend username</label>
        <input class="form-control mb-3" id="username" v-model="form.username" required autocomplete="off">
        <label class="form-label" for="password">Tvheadend password</label>
        <input class="form-control mb-3" id="password" type="password" v-model="form.password" :placeholder="passwordHint"
               autocomplete="new-password">
        <div class="form-text mb-3" id="whichLogin">The login made when Phoenix was installed: the username is usually
          <code>admin</code>, with the password chosen then.</div>
        <div v-if="canPair" class="pairing mb-3">
          <div class="form-label">Remote control and Phoenix version{{ saved.paired ? ' · paired' : '' }}</div>
          <button type="button" class="btn btn-outline-secondary btn-sm" id="showCode" @click="showCode" :disabled="!!busy">
            <span v-if="busy === 'code'" class="spinner-border spinner-border-sm me-1" aria-hidden="true"></span>{{ saved.paired ? 'Pair again' : 'Show a code on the TV' }}</button>
          <div v-if="codeShown" class="input-group input-group-sm mt-2">
            <label class="input-group-text" for="pairCode">Code on the TV</label>
            <input class="form-control" id="pairCode" v-model="code" inputmode="numeric" maxlength="6" autocomplete="off"
                   @keydown.enter.prevent="pair">
            <button type="button" class="btn btn-outline-primary" id="pair" @click="pair" :disabled="!!busy">Pair</button>
          </div>
          <div class="form-text">Pair with the box's own web page once, for the box card to have the remote control, what is on
            the TV, each tuner, how well channels are received and the Phoenix version installed. Needs Phoenix build 62 or later.</div>
        </div>
      </template>

      </div>
      </div>

      <ul v-if="test" class="list-unstyled mb-3" role="status">
        <li v-for="step in steps" :key="step.key" :class="step.done ? 'text-success' : 'text-danger'">
          <i :class="['bi', 'me-2', step.done ? 'bi-check-circle-fill' : 'bi-x-circle-fill']" aria-hidden="true"></i>
          {{ step.label }}: {{ step.done ? 'yes' : 'no' }}</li>
        <li v-if="summary" class="small text-body-secondary mt-1">{{ summary }}</li>
        <li v-if="test.message" class="small mt-1">{{ test.message }}</li>
      </ul>
      <div v-if="error" class="alert alert-danger py-2" role="alert">{{ error }}</div>
      <div v-if="message" class="alert alert-success py-2" role="status">{{ message }}
        <a v-if="connected" href="index.html" class="alert-link" id="openApp">Open the TV guide and recordings</a></div>

      <div class="d-flex gap-2">
        <button type="button" class="btn btn-outline-secondary" id="test" @click="runTest"
                :disabled="!!busy">
          <span v-if="busy === 'test'" class="spinner-border spinner-border-sm me-1" aria-hidden="true"></span>Test connection</button>
        <button type="submit" class="btn btn-primary" :disabled="!!busy">
          <span v-if="busy === 'save'" class="spinner-border spinner-border-sm me-1" aria-hidden="true"></span>Save</button>
      </div>
    </form>
    `
};
