import myUtils from "../utils.js";

const { defineComponent } = Vue;
const utils = myUtils();

export default function streamLink() {
    return {streamLinkElement, LINK_FRESH_MSEC};
}

// The server signs a link for 12 hours; one older than this is fetched again before it is used
const LINK_FRESH_MSEC = 11 * 3600 * 1000;
const COPIED_MSEC = 2500;

/**
 * A link to a recording that a player of its own (VLC, say) can open without logging in: right-click it and copy
 * the link, or click it to copy. The link is signed by the server, so it is fetched when the pointer reaches the
 * button (before a right-click can show it), or given as `url`. Clicking never follows it: that would make the
 * browser download the whole recording.
 */
const streamLinkElement = defineComponent({
    props: {
        terminalId: String,
        recordingId: [String, Number],
        url: String,
        label: String
    },
    data() {
        return {fetched: '', fetchedAt: 0, copied: false, failed: false}
    },
    computed: {
        href() {
            return this.url || this.fetched || '#'
        },
        tip() {
            if (this.copied) {
                return 'Link copied: in VLC choose Media, Open Network Stream (Ctrl+N) and paste it'
            }
            if (this.failed) {
                return 'The link could not be made: the box may not have this recording yet'
            }
            return 'Link for your own player (works for 12 hours): right-click and copy it, or click to copy, ' +
                'then paste it in VLC with Media, Open Network Stream (Ctrl+N)'
        }
    },
    methods: {
        async load(request = utils.request) {
            if (this.url || (this.fetched && Date.now() - this.fetchedAt < LINK_FRESH_MSEC)) {
                return this.href
            }
            try {
                const response = await request('stream_info', {terminal_id: this.terminalId, recording_id: this.recordingId})
                const info = response.ok ? await response.json() : null
                this.failed = !info?.player_url
                if (info?.player_url) {
                    this.fetched = info.player_url
                    this.fetchedAt = Date.now()
                }
            } catch (err) {
                console.log('Could not get a link for the recording: ' + err)
                this.failed = true
            }
            return this.fetched
        },
        async copy() {
            const link = await this.load()
            if (!link) {
                return
            }
            try {
                await navigator.clipboard.writeText(link)
            } catch (err) {
                // the clipboard needs https (or localhost): show it to copy by hand instead
                console.log('Could not copy the link: ' + err)
                globalThis.prompt('Copy this link and open it in your player:', link)
                return
            }
            this.copied = true
            setTimeout(() => { this.copied = false }, COPIED_MSEC)
        }
    },
    template: `
      <a :href="href" class="stream-link" :title="tip" :aria-label="label ? null : 'Link for your own player'"
         @mouseenter="load()" @focus="load()" @touchstart.passive="load()" @click.prevent="copy()">
        <i class="bi" :class="copied ? 'bi-check-lg' : 'bi-link-45deg'" aria-hidden="true"></i><span v-if="label"> {{ copied ? 'Copied' : label }}</span>
        <span class="visually-hidden" role="status">{{ copied ? 'Link copied' : '' }}</span>
      </a>
    `
});
