import myUtils from "../utils.js";
import myStore from "../store.js";
import myProgramCard from "./program-card.js";

const { defineComponent } = Vue;
const utils = myUtils();
const state = myStore().state;

export default function programRecordCard() {
    return {programRecordElement, showModal};
}

/** Opens the programme dialog on a programme: {program, program_ids, epg_channels} */
function showModal(match) {
    state.selectedProgram = match;
    utils.sleep(50).then(() => {
        bootstrap.Modal.getOrCreateInstance(document.getElementById("guideModal")).show()
    })
}

/**
 * The programme dialog, opened from the TV guide: the programme's title, and the same programme card as a search
 * result (see program-card.js) with its details open. It closes when watching starts.
 */
const programRecordElement = defineComponent({
    components: {'program-item': myProgramCard().programElement},
    setup() {
        return {state}
    },
    computed: {
        match() {
            return state.selectedProgram?.program ? state.selectedProgram : null
        }
    },
    methods: {
        close() {
            bootstrap.Modal.getInstance(document.getElementById('guideModal'))?.hide()
        }
    },
    template: `
    <div v-if="match" class="modal fade" id="guideModal" tabindex="-1" aria-labelledby="guideModalLabel" aria-hidden="true">
      <div class="modal-dialog modal-dialog-centered modal-dialog-scrollable modal-lg">
        <div class="modal-content border-0 shadow">
          <div class="modal-header">
            <h5 class="modal-title min-w-0 text-truncate" id="guideModalLabel">{{ match.program.title }}</h5>
            <button type="button" class="btn-close" data-bs-dismiss="modal" aria-label="Close"></button>
          </div>
          <div class="modal-body">
            <program-item :key="match.program.program_id" :match="match" dialog @watching="close()"/>
          </div>
        </div>
      </div>
    </div>
    `
});
