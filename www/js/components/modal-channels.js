import myStore from "../store.js";
import myActions from "../actions.js";

const { defineComponent } = Vue;

export default()=>({
    channelElement
})

const actions = myActions();
const store = myStore();

const channelElement = defineComponent({
    props: {
        boxId: String
    },
    data() {
        return {
            box: store.getBox(this.boxId),
            kind: 'all',
            query: ''
        }
    },
    setup() {
        return {ui: actions.ui}
    },
    computed: {
        elementId() {
            return 'channels' + this.box.ip_address.replace(/\./g ,'_')
        },
        filteredChannels() {
            const query = this.query.trim().toLowerCase()
            const kinds = {
                all: () => true,
                tv: (c) => c.channel_type === 'Television',
                hd: (c) => c.high_definition,
                radio: (c) => c.channel_type === 'Radio'
            }
            const choice = this.choice
            const number = (c) => Number(c.number ?? Infinity)
            return Object.values(this.box.channels || {})
                .filter((c) => !choice?.hidesChannel(c.id))
                .filter((c) => kinds[this.kind](c))
                .filter((c) => !query || [c.name, c.description, String(c.number ?? '')].some((t) => (t || '').toLowerCase().includes(query)))
                .sort((a, b) => (number(a) - number(b)) || a.name.localeCompare(b.name))
        },
        bestKnown() {
            return !!store.state.bestChannels?.channels?.length
        },
        showAll() {
            return store.state.showAllChannels
        },
        choice() {
            return store.channelChoice()
        }
    },
    methods: {
        setShowAll: store.setShowAllChannels,
        filterChannel(filter) {
            this.kind = filter
        },
        busy(channelId) {
            return !!this.ui.busy['channel:' + this.boxId + ':' + channelId]
        },
        async changeChannel(channel) {
            const ok = await actions.act('channel:' + this.boxId + ':' + channel.id, 'change_channel',
                {terminal_id: this.box.terminal_id, channel_id: channel.id},
                {success: 'Changed to ' + (channel.description || channel.name), failure: 'Could not change the channel'})
            if (ok) {
                bootstrap.Modal.getInstance(document.getElementById(this.elementId))?.hide()
            }
        }
    },
    template: `
    <div class="modal fade" :id="this.elementId" tabindex="-1" :aria-labelledby="elementId + 'Label'" aria-hidden="true">
      <div class="modal-dialog modal-dialog-scrollable">
        <div class="modal-content border-0 shadow">
          <div class="modal-header">
            <h5 class="modal-title" :id="elementId + 'Label'">Change channel</h5>
            <button type="button" class="btn-close" data-bs-dismiss="modal" aria-label="Close"></button>
          </div>
          <div class="px-3 pt-3">
            <input v-model="query" type="search" class="form-control mb-2" placeholder="Channel name or number" aria-label="Find a channel">
            <div class="d-flex flex-wrap gap-2 mb-2" role="group" aria-label="Kind of channel">
              <button v-for="k in [['all', 'All'], ['tv', 'TV'], ['hd', 'HD'], ['radio', 'Radio']]" type="button"
                      @click="filterChannel(k[0])" :aria-pressed="kind === k[0]"
                      :class="['btn', 'btn-sm', 'rounded-pill', kind === k[0] ? 'btn-primary' : 'btn-outline-secondary']">{{ k[1] }}</button>
            </div>
            <div v-if="bestKnown" class="form-check form-switch small mb-2">
              <input class="form-check-input" type="checkbox" role="switch" :id="elementId + 'All'"
                     :checked="showAll" @change="setShowAll($event.target.checked)">
              <label class="form-check-label" :for="elementId + 'All'">Every channel id</label>
            </div>
          </div>
          <div class="modal-body pt-0">
            <div class="list-group list-group-flush">
              <button v-for="item in filteredChannels" :key="item.id" type="button" @click="changeChannel(item)"
                      class="list-group-item list-group-item-action d-flex align-items-center gap-3" :disabled="busy(item.id)">
                <span class="text-body-secondary small" style="width: 2.5rem;">{{ item.number ?? '' }}</span>
                <img class="channel-logo channel-logo-md" :src="item.image_url" alt="">
                <span class="flex-grow-1">{{ item.description || item.name }}</span>
                <span v-if="busy(item.id)" class="spinner-border spinner-border-sm" aria-hidden="true"></span>
              </button>
              <div v-if="filteredChannels.length === 0" class="text-body-secondary py-3">No channels match.</div>
            </div>
          </div>
        </div>
      </div>
    </div>
    `
});
