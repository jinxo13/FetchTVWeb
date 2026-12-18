import store from "../store.js";

const { defineComponent } = Vue;

let state = store().state;

export default()=>({
    showModalOk,
    showModalYesNo,
    confirmAction,
    helpItems,
    promptElement
})

function showModalOk(title, text) {
    showModal(title, text, [{'label': 'Ok', 'primary': false}])
}

function showModalYesNo(title, text, yesAction) {
    showModal(title, text, [
        {'label': 'Yes', 'primary': true},
        {'label': 'No', 'primary': false}
        ],
        function(btn){
        if (btn === 'Yes' && yesAction) {
           return yesAction();
        }
    })
}

/**
 * Asks before doing something that cannot be undone. The buttons name the choice ("Delete recording" / "Keep it")
 * rather than Yes and No. Resolves to whether the user confirmed.
 */
function confirmAction({title, text, confirm, dismiss = 'Keep it', danger = true}) {
    return new Promise((resolve) => {
        let answered = false
        const answer = (yes) => {
            if (!answered) {
                answered = true
                resolve(yes)
            }
        }
        showModal(title, text, [
            {'label': confirm, 'primary': true, 'danger': danger},
            {'label': dismiss, 'primary': false}
        ], (label) => answer(label === confirm))
        // Closing the dialog any other way (Escape, clicking outside) is a no
        document.getElementById('promptModal')?.addEventListener('hidden.bs.modal', () => answer(false), {once: true})
    })
}

function showModal(title, text, buttons, action) {
  state.prompt.title = title;
  state.prompt.text = text;
  state.prompt.buttons = buttons;
  state.prompt.action = action;
  bootstrap.Modal.getOrCreateInstance(document.getElementById("promptModal")).show();
}

const helpItems = {
    'watch': `
    Steps to watch:
    <ol>
      <li>Install VLC</li>
      <li>Install the "Open in VLC" browser addon</li>
      <li>In a recording's <i class="bi bi-three-dots" aria-hidden="true"></i> menu, right-click
        <i class="bi bi-tv" aria-hidden="true"></i> <b>Open in VLC</b> and choose the add-on's "Open in VLC"</li>
    </ol>
    `,
    'watch-live': `
    Press the watch button on a box to record the current program and watch it as it is recorded.
    `
}

const promptElement = defineComponent({
    setup() {
        return {'state': state}
    },
    data() {
        return {
        }
    },
    methods: {
    },
    template: `
    <div style="z-index: 1070 !important;" class="modal fade" id="promptModal" tabindex="-1" aria-labelledby="promptModalLabel" aria-hidden="true">
      <div class="modal-dialog modal-dialog-centered">
        <div class="modal-content border-0 shadow">
          <div class="modal-header border-0 pb-0">
            <h5 class="modal-title" id="promptModalLabel">{{ state.prompt.title }}</h5>
          </div>
          <div class="modal-body" v-html="state.prompt.text">
          </div>
          <div class="modal-footer border-0 pt-0">
            <template v-for="btn in [...state.prompt.buttons].reverse()">
                <button @click="state.prompt.action && state.prompt.action(btn.label)" type="button"
                        :class="['btn', btn.danger ? 'btn-danger' : (btn.primary ? 'btn-primary' : 'btn-outline-secondary')]"
                        data-bs-dismiss="modal">{{ btn.label }}</button>
            </template>
          </div>
        </div>
      </div>
    </div>
    `
});
