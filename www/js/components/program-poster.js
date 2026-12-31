import myStore, {artworkVersion} from "../store.js";
import myUtils from "../utils.js";

const { defineComponent } = Vue;
const state = myStore().state
const utils = myUtils()

export default function programPoster() {
    return {posterElement};
}

// titles EPG-Art-Enhancer had no picture for, so they are not asked for again while the page is open
const missing = new Set()
// news and sport get no picture (EPG-Art-Enhancer would not match their generic titles)
const SKIPPED_GENRES = ['news', 'sport']

/**
 * A programme's picture. With an `episode`, the picture from that episode comes first, when the server can tell which
 * it is (/artwork?kind=still). Otherwise, `picture` is the guide's own (a Phoenix box has one for listings and recordings), shown in
 * a frame of its shape: wide stills as well as posters. Without one, or when it fails to load, the show's or movie's
 * poster from EPG-Art-Enhancer (through /artwork), shown when the server has EPG_ART_ENHANCER_URL set. It disappears when
 * there is neither. `large` is twice the size.
 */
const posterElement = defineComponent({
    props: {
        title: String,
        genre: String,
        picture: String,
        // which episode: {season, episode, subtitle, description}, any of them
        episode: Object,
        // twice the size: a programme's own view, the guide's search results and what is on the TV
        large: Boolean
    },
    data() {
        return {failed: false, pictureFailed: false, stillFailed: '', wide: false}
    },
    computed: {
        key() {
            return String(this.title || '').trim()
        },
        // the episode's own picture, or null when there is none to ask for
        still() {
            const asked = utils.episodeAsked(this.episode || {})
            if (!state.artworkEnabled || !this.key || !asked) {
                return null
            }
            const still = 'artwork?' + new URLSearchParams(
                {kind: 'still', title: this.key, ...asked, ...artworkVersion(state, this.key)})
            return missing.has(still) || this.stillFailed === still ? null : still
        },
        poster() {
            return 'artwork?' + new URLSearchParams(
                {kind: 'poster', title: this.key, ...artworkVersion(state, this.key)})
        },
        fromGuide() {
            return !!this.picture && !this.pictureFailed && !state.artworkVersions[this.key]
        },
        shown() {
            if (this.still || this.fromGuide) {
                return true
            }
            const genre = String(this.genre || '').trim().toLowerCase()
            return state.artworkEnabled && !!this.key && !this.failed && !missing.has(this.poster) &&
                !SKIPPED_GENRES.some((skipped) => genre.startsWith(skipped))
        },
        src() {
            if (this.still) {
                return this.still
            }
            if (this.fromGuide) {
                return this.picture
            }
            return this.poster
        }
    },
    watch: {
        poster() {
            this.failed = false
        },
        picture() {
            this.pictureFailed = false
        },
        src() {
            this.wide = false
        }
    },
    methods: {
        loaded(event) {
            this.wide = event.target.naturalWidth > event.target.naturalHeight
        },
        noPicture() {
            if (this.still) {
                missing.add(this.still)
                this.stillFailed = this.still
                return
            }
            if (this.fromGuide) {
                this.pictureFailed = true
                return
            }
            missing.add(this.poster)
            this.failed = true
        }
    },
    template: `
    <img v-if="shown" :class="['program-poster', {'program-poster-lg': large, 'program-poster-wide': wide}]" :src="src" alt="" loading="lazy" decoding="async" @load="loaded" @error="noPicture()">
    `
});
