import myStore from "../store.js";
import myUtils from "../utils.js";
import myWatch from "../watch.js";
import myChannelElement from "./modal-channels.js";
import myProgramPoster from "./program-poster.js";

const { defineComponent } = Vue;

export default function liveNow() {
    return {
        liveElement
    };
}

const store = myStore();
const utils = myUtils();
const watch = myWatch();
// The channel last picked on this computer
const STORAGE_KEY = 'fetchtvweb.live-channel';
const ON_NOW_MSEC = 60 * 1000;

function savedChannel() {
    try {
        return globalThis.localStorage?.getItem(STORAGE_KEY) || ''
    } catch (err) {
        console.log('Cannot read the channel last watched: ' + err)
        return ''
    }
}

/**
 * For a box whose own screen cannot be seen or changed from here (Phoenix): pick a channel, see what is on it and
 * watch it in the browser. The TV is left alone.
 */
const liveElement = defineComponent({
    props: {
        box: Object
    },
    components: {
        'modal-channels': myChannelElement().channelElement,
        'program-poster': myProgramPoster().posterElement
    },
    data() {
        return {channelId: savedChannel(), onNow: {}, now: Date.now()}
    },
    computed: {
        channel() {
            const channels = this.box?.channels || {}
            if (channels[this.channelId]) {
                return channels[this.channelId]
            }
            const choice = store.channelChoice()
            return Object.values(channels)
                .filter((c) => c.channel_type !== 'Radio' && (!choice || choice.chosen(c.id)))
                .sort((a, b) => Number(a.number) - Number(b.number))[0] || null
        },
        program() {
            const program = this.onNow[String(this.channel?.epg_id)]
            return program && program.start <= this.now && this.now < program.end ? program : null
        },
        times() {
            return this.program ? utils.getTime(this.program.start) + ' - ' + utils.getTime(this.program.end) : ''
        },
        episode() {
            const program = this.program
            return program ? utils.episodeLabel(program.series_no, program.episode_no, program.episode_title) : ''
        },
        modalId() {
            return 'channels' + this.box.ip_address.replaceAll('.', '_')
        }
    },
    methods: {
        async load() {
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
        pickChannel() {
            bootstrap.Modal.getOrCreateInstance(document.getElementById(this.modalId)).show()
        },
        choose(channel) {
            this.channelId = String(channel.id)
            try {
                globalThis.localStorage?.setItem(STORAGE_KEY, this.channelId)
            } catch (err) {
                console.log('Cannot save the channel: ' + err)
            }
            this.load()
        },
        watchLive() {
            return watch.watchChannel(this.channel.id, this.channel.name)
        }
    },
    mounted() {
        this.load()
        this.timer = setInterval(() => this.load(), ON_NOW_MSEC)
    },
    beforeUnmount() {
        clearInterval(this.timer)
    },
    template: `
    <div>
      <modal-channels :boxId="box.terminal_id" pick @choose="choose"/>
      <div v-if="channel" class="live-now d-flex align-items-start gap-3 p-2 mt-3 rounded-3 bg-body-tertiary">
        <program-poster :title="program?.title" :genre="program?.genre" :picture="program?.picture" large/>
        <div class="flex-grow-1 min-w-0 align-self-stretch d-flex flex-column">
          <span class="small text-body-secondary text-uppercase">On now · {{ channel.name }}</span>
          <div class="h5 fw-semibold mb-0 mt-1 line-clamp-2">{{ program?.title || 'No listing' }}</div>
          <div v-if="episode" class="small text-truncate">{{ episode }}</div>
          <div class="small text-body-secondary">{{ times }}</div>
          <p v-if="program?.synopsis" class="small text-body-secondary mb-0 mt-2 line-clamp-3">{{ program.synopsis }}</p>
          <div class="d-flex flex-wrap align-items-center gap-2 mt-auto pt-2">
            <img v-if="channel.image_url" class="channel-logo channel-logo-md" :src="channel.image_url" :alt="channel.name" :title="channel.name">
            <button type="button" class="btn btn-sm btn-primary text-nowrap live-watch" @click="watchLive()">
              <i class="bi bi-broadcast me-1" aria-hidden="true"></i>Watch live</button>
            <button type="button" class="btn btn-sm btn-outline-secondary text-nowrap live-pick" @click="pickChannel()">
              <i class="bi bi-list-ol me-1" aria-hidden="true"></i>Choose channel</button>
          </div>
        </div>
      </div>
    </div>
    `
})
