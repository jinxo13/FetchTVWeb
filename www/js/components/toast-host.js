import myActions from "../actions.js";

const { defineComponent } = Vue;
const actions = myActions();

export default function toastHost() {
    return {toastElement};
}

const ICONS = {success: 'bi-check-circle-fill', danger: 'bi-exclamation-octagon-fill', warning: 'bi-exclamation-triangle-fill',
    info: 'bi-info-circle-fill'};

/** The messages that say how an action went, in the bottom right corner */
const toastElement = defineComponent({
    setup() {
        return {ui: actions.ui, dismiss: actions.dismiss, ICONS};
    },
    template: `
    <div class="toast-host" aria-live="polite" aria-atomic="false">
      <div v-for="t in ui.toasts" :key="t.id" :class="['toast', 'show', 'border-0', 'shadow', 'text-bg-' + t.kind]"
           :role="t.kind === 'danger' ? 'alert' : 'status'">
        <div class="d-flex align-items-start gap-2 p-2 ps-3">
          <i :class="['bi', ICONS[t.kind], 'mt-1']" aria-hidden="true"></i>
          <div class="flex-grow-1 py-1">{{ t.message }}</div>
          <button type="button" :class="['btn-close', 'm-1', ['warning', 'info'].includes(t.kind) ? '' : 'btn-close-white']"
                  aria-label="Dismiss" @click="dismiss(t.id)"></button>
        </div>
      </div>
    </div>
    `
});
