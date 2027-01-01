import myStore from "../store.js";
import myActions from "../actions.js";
import myUtils from "../utils.js";

const { defineComponent } = Vue;

export default function modalChannels() {
    return {
        channelElement
    };
}

const actions = myActions();
const store = myStore();
const utils = myUtils();
// While the list is open, what is on is fetched again this often
const ON_NOW_MSEC = 60 * 1000;

const channelElement = defineComponent({
    props: {
        boxId: String,
        // only picks a channel (the 'choose' event), for a box that cannot be told to change channel
        pick: Boolean
    },
    emits: ['choose'],
    data() {
        return {
            box: store.getBox(this.boxId),
            kind: 'all',
            query: '',
            // what is on now, by guide channel id (from /on_now, fetched when the list opens)
            onNow: {},
            now: Date.now()
        }
    },
    setup() {
        return {ui: actions.ui}
    },
    computed: {
        elementId() {
            return 'channels' + this.box.ip_address.replaceAll('.', '_')
        },
        favourites() {
            return store.favourites()
        },
        favouritesOnly() {
            return store.state.favouritesOnly && this.favourites.size > 0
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
                // the best id of each channel only; radio, which the choice leaves out, with the Radio button
                .filter((c) => !choice || choice.chosen(c.id) || (this.kind === 'radio' && !choice.hidesChannel(c.id)))
                .filter((c) => kinds[this.kind](c))
                .filter((c) => !this.favouritesOnly || this.favourites.has(String(c.epg_id)))
                .filter((c) => !query || [c.name, c.description, String(c.number ?? ''), this.programOn(c)?.title]
                    .some((t) => (t || '').toLowerCase().includes(query)))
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
        setFavouritesOnly: store.setFavouritesOnly,
        /** The programme on a channel now, if the guide has it and it has not ended */
        programOn(channel) {
            const program = this.onNow[String(channel.epg_id)]
            return program && program.start <= this.now && this.now < program.end ? program : null
        },
        channelName(channel) {
            return channel.description || channel.name
        },
        programDetail(program) {
            return 'Until ' + utils.getTime(program.end)
        },
        programProgress(program) {
            return Math.round((this.now - program.start) / (program.end - program.start) * 100)
        },
        async loadOnNow() {
            this.now = Date.now()
            try {
                const response = await utils.request('on_now', {})
                if (response.ok) {
                    this.onNow = (await response.json()) || {}
                }
            } catch (err) {
                console.log('Could not get what is on now: ' + err)
            }
        },
        opened() {
            this.loadOnNow()
            clearInterval(this.timer)
            this.timer = setInterval(() => this.loadOnNow(), ON_NOW_MSEC)
        },
        closed() {
            clearInterval(this.timer)
        },
        filterChannel(filter) {
            this.kind = filter
        },
        busy(channelId) {
            return !!this.ui.busy['channel:' + this.boxId + ':' + channelId]
        },
        hide() {
            bootstrap.Modal.getInstance(document.getElementById(this.elementId))?.hide()
        },
        async changeChannel(channel) {
            if (this.pick) {
                this.$emit('choose', channel)
                this.hide()
                return
            }
            const ok = await actions.act('channel:' + this.boxId + ':' + channel.id, 'change_channel',
                {terminal_id: this.box.terminal_id, channel_id: channel.id},
                {success: 'Changed to ' + (channel.description || channel.name), failure: 'Could not change the channel'})
            if (ok) {
                this.hide()
            }
        }
    },
    mounted() {
        this.onShow = () => this.opened()
        this.onHidden = () => this.closed()
        this.$el.addEventListener?.('show.bs.modal', this.onShow)
        this.$el.addEventListener?.('hidden.bs.modal', this.onHidden)
    },
    beforeUnmount() {
        clearInterval(this.timer)
        this.$el.removeEventListener?.('show.bs.modal', this.onShow)
        this.$el.removeEventListener?.('hidden.bs.modal', this.onHidden)
    },
    template: `
    <div class="modal fade" :id="this.elementId" tabindex="-1" :aria-labelledby="elementId + 'Label'" aria-hidden="true">
      <div class="modal-dialog modal-dialog-scrollable">
        <div class="modal-content border shadow">
          <div class="modal-header">
            <h5 class="modal-title" :id="elementId + 'Label'">{{ pick ? 'Choose a channel' : 'Change channel' }}</h5>
            <button type="button" class="btn-close" data-bs-dismiss="modal" aria-label="Close"></button>
          </div>
          <div class="px-3 pt-3">
            <input v-model="query" type="search" class="form-control mb-2" placeholder="Channel, number or programme" aria-label="Find a channel">
            <div class="d-flex flex-wrap gap-2 mb-2" role="group" aria-label="Kind of channel">
              <button v-for="k in [['all', 'All'], ['tv', 'TV'], ['hd', 'HD'], ['radio', 'Radio']]" type="button"
                      @click="filterChannel(k[0])" :aria-pressed="kind === k[0]"
                      :class="['btn', 'btn-sm', 'rounded-pill', kind === k[0] ? 'btn-primary' : 'btn-outline-secondary']">{{ k[1] }}</button>
              <button v-if="favourites.size" type="button" :aria-pressed="favouritesOnly"
                      :class="['btn', 'btn-sm', 'rounded-pill', 'favourites-only', favouritesOnly ? 'btn-warning' : 'btn-outline-secondary']"
                      @click="setFavouritesOnly(!favouritesOnly)">
                <i class="bi bi-star-fill me-1" aria-hidden="true"></i>Favourites</button>
            </div>
            <div v-if="bestKnown" class="form-check form-switch small mb-2">
              <input class="form-check-input" type="checkbox" role="switch" :id="elementId + 'All'"
                     :checked="!showAll" @change="setShowAll(!$event.target.checked)">
              <label class="form-check-label" :for="elementId + 'All'">Hide duplicate channels</label>
            </div>
          </div>
          <div class="modal-body pt-0">
            <div class="list-group list-group-flush">
              <button v-for="item in filteredChannels" :key="item.id" type="button" @click="changeChannel(item)"
                      class="list-group-item list-group-item-action d-flex align-items-center gap-3" :disabled="busy(item.id)">
                <span class="text-body-secondary small" style="width: 2.5rem;">{{ item.number ?? '' }}</span>
                <img class="channel-logo channel-logo-md" :src="item.image_url" :alt="channelName(item)" :title="channelName(item)">
                <span class="flex-grow-1 min-w-0">
                  <template v-if="programOn(item)">
                    <span class="d-block fw-semibold text-truncate programme-title" :title="programOn(item).title">{{ programOn(item).title }}</span>
                    <span class="d-block small text-body-secondary">{{ programDetail(programOn(item)) }}</span>
                    <span class="progress mt-1" style="height: 3px;" role="presentation">
                      <span class="progress-bar" :style="{width: programProgress(programOn(item)) + '%'}"></span></span>
                  </template>
                  <span v-else class="d-block text-body-secondary text-truncate programme-title">{{ channelName(item) }}</span>
                </span>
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
