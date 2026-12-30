// The Settings page: which box the app talks to, finding it on the network, and testing the connection.
export default function settings() {
    return {settingsElement};
}

const STEPS = [['reached', 'Box found'], ['login', 'Login accepted'], ['channels', 'Can see channels'],
    ['record', 'Can record']];

async function send(path, body) {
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
    data() {
        return {
            form: {type: 'fetch', address: '', port: 9981, username: '', password: '', activation_code: '', pin: ''},
            saved: null,
            network: '',
            searched: '',
            found: null,
            test: null,
            busy: '',
            error: '',
            message: '',
        };
    },
    computed: {
        steps() {
            return this.test ? STEPS.map(([key, label]) => ({key, label, done: !!this.test.steps[key]})) : [];
        },
        passwordHint() {
            return this.saved?.has_password ? 'Saved: leave blank to keep it' : '';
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
            for (const name of ['type', 'address', 'port', 'username']) {
                this.form[name] = answer[name];
            }
        },
        /** Runs one request at a time, showing what is happening and why it failed */
        async run(label, work) {
            if (this.busy) {
                return;
            }
            this.busy = label;
            this.error = '';
            this.message = '';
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
                const {ok, answer} = await send('settings/find', {network: this.network.trim()});
                if (!ok) {
                    this.error = answer.error || 'The search failed';
                    return;
                }
                this.found = answer.found;
                this.searched = answer.network;
                if (answer.found.length === 1) {
                    this.choose(answer.found[0]);  // nothing to choose between
                }
            });
        },
        choose(server) {
            this.form.address = server.address;
            this.form.port = server.port;
            this.test = null;
        },
        runTest() {
            return this.run('test', async () => {
                this.test = null;
                const {ok, answer} = await send('settings/test', this.form);
                if (ok) {
                    this.test = answer;
                } else {
                    this.error = answer.error || 'The test failed';
                }
            });
        },
        save() {
            return this.run('save', async () => {
                const {ok, answer} = await send('settings', this.form);
                this.test = answer.test || null;
                if (!ok) {
                    this.error = answer.error || 'The settings were not saved';
                    return;
                }
                this.saved = answer;
                this.form.password = this.form.pin = this.form.activation_code = '';
                this.message = 'Saved. The app is now using this box.';
            });
        },
    },
    mounted() {
        return this.load();
    },
    template: `
    <form class="card card-body shadow-sm" @submit.prevent="save">
      <fieldset class="mb-3">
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

      <template v-if="form.type === 'fetch'">
        <label class="form-label" for="code">Activation code</label>
        <input class="form-control mb-3" id="code" v-model="form.activation_code" :placeholder="fetchHint" autocomplete="off">
        <label class="form-label" for="pin">PIN</label>
        <input class="form-control mb-3" id="pin" type="password" v-model="form.pin" :placeholder="fetchHint" autocomplete="off">
      </template>

      <template v-else>
        <div class="mb-3">
          <button type="button" class="btn btn-outline-primary" @click="find" :disabled="!!busy">
            <span v-if="busy === 'find'" class="spinner-border spinner-border-sm me-1" aria-hidden="true"></span>
            <i v-else class="bi bi-search me-1" aria-hidden="true"></i>Find my box</button>
          <div v-if="found" class="mt-2" role="status">
            <div v-if="found.length" class="list-group">
              <button type="button" class="list-group-item list-group-item-action found" v-for="server in found"
                      :key="server.address" :class="{active: server.address === form.address}" @click="choose(server)">
                <strong>{{ server.address }}</strong> · {{ server.name }} server {{ server.version }}</button>
            </div>
            <div v-else class="small text-body-secondary">No box found{{ searched ? ' on ' + searched : '' }}.
              Type its address, or the network to search.</div>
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
            <input class="form-control" id="address" v-model="form.address" required autocomplete="off">
          </div>
          <div class="col-4">
            <label class="form-label" for="port">Port</label>
            <input class="form-control" id="port" type="number" min="1" max="65535" v-model="form.port" required>
          </div>
        </div>
        <label class="form-label" for="username">Tvheadend username</label>
        <input class="form-control mb-3" id="username" v-model="form.username" required autocomplete="off">
        <label class="form-label" for="password">Tvheadend password</label>
        <input class="form-control mb-3" id="password" type="password" v-model="form.password" :placeholder="passwordHint"
               autocomplete="new-password">
      </template>

      <ul v-if="test" class="list-unstyled mb-3" role="status">
        <li v-for="step in steps" :key="step.key" :class="step.done ? 'text-success' : 'text-danger'">
          <i :class="['bi', 'me-2', step.done ? 'bi-check-circle-fill' : 'bi-x-circle-fill']" aria-hidden="true"></i>
          {{ step.label }}: {{ step.done ? 'yes' : 'no' }}</li>
        <li v-if="test.ok" class="small text-body-secondary mt-1">Tvheadend {{ test.version }} · {{ test.channels }} channels ·
          {{ test.listings }} guide listings</li>
        <li v-if="test.message" class="small mt-1">{{ test.message }}</li>
      </ul>
      <div v-if="error" class="alert alert-danger py-2" role="alert">{{ error }}</div>
      <div v-if="message" class="alert alert-success py-2" role="status">{{ message }}</div>

      <div class="d-flex gap-2">
        <button v-if="form.type === 'phoenix'" type="button" class="btn btn-outline-secondary" id="test" @click="runTest"
                :disabled="!!busy">
          <span v-if="busy === 'test'" class="spinner-border spinner-border-sm me-1" aria-hidden="true"></span>Test connection</button>
        <button type="submit" class="btn btn-primary" :disabled="!!busy">
          <span v-if="busy === 'save'" class="spinner-border spinner-border-sm me-1" aria-hidden="true"></span>Save</button>
      </div>
    </form>
    `
};
