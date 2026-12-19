import myStore from "../store.js";

const { defineComponent } = Vue;
const state = myStore().state

export default function programPoster() {
    return {posterElement};
}

// titles FetchTV-PVR had no picture for, so they are not asked for again while the page is open
const missing = new Set()
// news and sport get no picture (FetchTV-PVR would not match their generic titles)
const SKIPPED_GENRES = ['news', 'sport']

/**
 * A show's or movie's poster from FetchTV-PVR (through /artwork), shown when the server has FETCHTV_PVR_URL set.
 * It disappears when there is no picture. `large` is twice the size.
 */
const posterElement = defineComponent({
    props: {
        title: String,
        genre: String,
        // twice the size: a programme's own view, the guide's search results and what is on the TV
        large: Boolean
    },
    data() {
        return {failed: false}
    },
    computed: {
        key() {
            return String(this.title || '').trim()
        },
        shown() {
            const genre = String(this.genre || '').trim().toLowerCase()
            return state.artworkEnabled && !!this.key && !this.failed && !missing.has(this.key) &&
                !SKIPPED_GENRES.some((skipped) => genre.startsWith(skipped))
        },
        src() {
            return 'artwork?' + new URLSearchParams({kind: 'poster', title: this.key})
        }
    },
    watch: {
        key() {
            this.failed = false
        }
    },
    methods: {
        noPicture() {
            missing.add(this.key)
            this.failed = true
        }
    },
    template: `
    <img v-if="shown" :class="['program-poster', {'program-poster-lg': large}]" :src="src" alt="" loading="lazy" decoding="async" @error="noPicture()">
    `
});
