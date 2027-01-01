// One step of a numbered path: only the one to do now is open. A finished one can be opened again; a later one waits.
export const flowStep = {
    props: {number: Number, title: String, done: Boolean, current: Number,
        label: Number,  // the number shown, where a path leaves some out
        prefix: {type: String, default: 'iptv'}, last: {type: Number, default: 8}},  // which path this is, and how long
    data() {
        return {opened: false};
    },
    computed: {
        state() {
            if (this.number === this.current) {
                return 'current';
            }
            const passed = this.current > this.last || this.done && this.number < this.current;
            return passed ? 'done' : 'later';
        },
        shown() {
            const reopened = this.opened && this.number < this.current;  // one not yet reached cannot be
            return this.number === this.current || reopened;
        },
    },
    template: `
    <div class="flow-step border-top py-2 px-2" :class="{'bg-success-subtle': state === 'done'}"
         :id="prefix + '-step-' + number" :data-state="state">
      <button type="button" class="btn btn-link btn-sm p-0 text-start text-decoration-none link-body-emphasis d-flex gap-2"
              :disabled="state === 'later'" :aria-expanded="shown" @click="opened = !opened">
        <i :class="['bi', state === 'done' ? 'bi-check-circle-fill text-success' : state === 'current' ? 'bi-arrow-right-circle-fill text-primary' : 'bi-circle text-secondary']" aria-hidden="true"></i>
        <span :class="{'fw-semibold': state === 'current', 'text-body-secondary': state === 'later'}">{{ label || number }}. {{ title }}</span>
      </button>
      <div v-show="shown" class="ms-4 mt-2"><slot /></div>
    </div>
    `
};
