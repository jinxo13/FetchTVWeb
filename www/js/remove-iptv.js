// Takes the IPTV channels off the box again: says how many first, and removes them only when that is agreed to.
// The relay keeps one with a recording booked.
import {send} from './settings.js';

export default function removeIptv() {
    return {removeIptvElement};
}

const removeIptvElement = {
    emits: ['changed'],
    data() {
        return {found: null, busy: false, error: '', message: '', askLogin: false, user: '', password: ''};
    },
    methods: {
        async ask(preview) {
            this.busy = true;
            this.error = this.message = '';
            try {
                const {ok, answer} = await send('setup/iptv/remove',
                    {preview, ...this.askLogin && this.user ? {user: this.user, password: this.password} : {}});
                if (!ok) {
                    this.error = answer.error || 'That did not work';
                    this.askLogin ||= /login|admin/i.test(this.error);
                } else if (preview) {
                    this.found = answer;
                } else {
                    this.found = null;
                    this.message = `${answer.channels} removed from your box.`;
                    this.$emit('changed');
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
    <div class="mt-2" id="removeIptv">
      <div v-if="error" class="alert alert-danger py-2" role="alert">{{ error }}</div>
      <div v-if="askLogin" class="row g-2 mb-2">
        <div class="col"><input class="form-control form-control-sm" id="removeUser" v-model="user" placeholder="Tvheadend admin user" autocomplete="off"></div>
        <div class="col"><input class="form-control form-control-sm" v-model="password" type="password" placeholder="Password" autocomplete="off"></div>
      </div>
      <div v-if="message" class="alert alert-success py-2" role="status">{{ message }}</div>
      <div v-if="found" class="alert alert-warning py-2 mb-0" id="removeAsk">
        <p class="mb-2">{{ found.channels ? 'Remove ' + found.channels + ' IPTV channels from your box?' : 'There is none to remove.' }}
          <span v-if="found.kept">{{ found.kept }} with a recording booked will stay.</span>
          Recordings already made stay, and nothing in Dispatcharr is changed.</p>
        <button v-if="found.channels" type="button" class="btn btn-danger btn-sm me-2" id="removeYes" :disabled="busy" @click="ask(false)">
          <span v-if="busy" class="spinner-border spinner-border-sm me-1" aria-hidden="true"></span>Remove {{ found.channels }}</button>
        <button type="button" class="btn btn-outline-secondary btn-sm" id="removeNo" :disabled="busy" @click="found = null">Cancel</button>
      </div>
      <button v-else type="button" class="btn btn-outline-danger btn-sm" id="removeAll" :disabled="busy" @click="ask(true)">
        <span v-if="busy" class="spinner-border spinner-border-sm me-1" aria-hidden="true"></span>Remove IPTV channels</button>
    </div>
    `
};
