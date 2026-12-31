import myStore, {artworkVersion} from "../store.js";
import myUtils from "../utils.js";

const { defineComponent } = Vue;
const state = myStore().state
const utils = myUtils()

export default function programmeBackdrop() {
    return {backdropElement};
}

// pictures the server did not have, so they are not asked for again while the page is open
const missing = new Set()
// news and sport get none (EPG-Art-Enhancer does not match their generic titles)
const SKIPPED_GENRES = ['news', 'sport']

/**
 * A picture to stand behind a programme or recording: the episode's own, when the server can tell which episode it
 * is, else the show's or movie's wide picture. Nothing is shown when there is neither, or while the server has no
 * EPG_ART_ENHANCER_URL. `shown` says whether there is one on the page.
 */
const backdropElement = defineComponent({
    props: {
        title: String,
        genre: String,
        // which episode: {season, episode, subtitle, description}, any of them
        episode: Object,
        // load at once rather than when scrolled into view (a picture that is hidden until it has loaded)
        eager: Boolean
    },
    emits: ['shown'],
    data() {
        return {missed: 0, loaded: false}
    },
    computed: {
        sources() {
            // `missing` is not reactive: reading the count of failures has this worked out again after one
            const missed = this.missed
            const title = String(this.title || '').trim()
            const genre = String(this.genre || '').trim().toLowerCase()
            if (missed < 0 || !state.artworkEnabled || !title || SKIPPED_GENRES.some((skipped) => genre.startsWith(skipped))) {
                return []
            }
            const asked = utils.episodeAsked(this.episode || {})
            const version = artworkVersion(state, title)
            const sources = asked
                ? ['artwork?' + new URLSearchParams({kind: 'still', title, ...asked, ...version})] : []
            sources.push('artwork?' + new URLSearchParams({kind: 'landscape', title, ...version}))
            return sources.filter((source) => !missing.has(source))
        },
        src() {
            return this.sources[0] || null
        },
        wanted() {
            return JSON.stringify([this.title, this.episode, state.artworkVersions[String(this.title || '').trim()]])
        }
    },
    watch: {
        wanted() {
            this.loaded = false
        },
        loaded(loaded) { this.$emit('shown', loaded) }
    },
    methods: {
        failed() {
            // the next one then moves into this place in `sources`
            missing.add(this.src)
            this.missed += 1
            this.loaded = false
        }
    },
    template: `
    <div v-if="src" :class="['programme-backdrop', {'is-loaded': loaded}]" aria-hidden="true">
      <img :key="src" :src="src" alt="" :loading="eager ? 'eager' : 'lazy'" decoding="async" @load="loaded = true" @error="failed()">
    </div>
    `
});
