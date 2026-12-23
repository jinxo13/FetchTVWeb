import myStore from "../store.js";
import myUtils from "../utils.js";

const { defineComponent } = Vue;
const state = myStore().state
const utils = myUtils()

export default function programmeAbout() {
    return {aboutElement};
}

// news and sport get no details (FetchTV-PVR does not match their generic titles)
const SKIPPED_GENRES = ['news', 'sport']
const ENDED = new Set(['Ended', 'Canceled'])

/** The years a show ran ("2018–2021", "2018" or, still running, "2018–"), or a movie's year; '' when not known */
function yearsLabel(details) {
    const first = String(details.first_aired || '').slice(0, 4)
    if (details.media !== 'tv' || !first) {
        return first
    }
    if (!ENDED.has(details.status)) {
        return first + '–'
    }
    const last = String(details.last_aired || '').slice(0, 4)
    return last && last !== first ? first + '–' + last : first
}

/**
 * What TMDB says about a programme's show or movie, from FetchTV-PVR (through /artwork_details): its score, genres,
 * years, seasons, network and overview. Nothing is shown while there are none.
 */
const aboutElement = defineComponent({
    props: {
        title: String,
        genre: String,
        // the guide's own synopsis: TMDB's overview is left out when it says the same
        synopsis: String
    },
    data() {
        return {details: null, expanded: false}
    },
    computed: {
        key() {
            return String(this.title || '').trim()
        },
        wanted() {
            const genre = String(this.genre || '').trim().toLowerCase()
            return state.artworkEnabled && !!this.key && !SKIPPED_GENRES.some((skipped) => genre.startsWith(skipped))
        },
        rating() {
            return typeof this.details?.rating === 'number' ? this.details.rating.toFixed(1) : ''
        },
        facts() {
            const d = this.details
            const parts = []
            const years = yearsLabel(d)
            if (years) {
                parts.push(years)
            }
            if (d.seasons) {
                parts.push(d.seasons + (d.seasons === 1 ? ' season' : ' seasons'))
            }
            if (d.episodes) {
                parts.push(d.episodes + (d.episodes === 1 ? ' episode' : ' episodes'))
            }
            if (d.media === 'movie' && d.runtime) {
                parts.push(utils.durationLabel(d.runtime * 60000))
            }
            parts.push(...(d.networks || []).slice(0, 2))
            return parts.join(' · ')
        },
        overview() {
            const text = String(this.details?.overview || '').trim()
            return text && text !== String(this.synopsis || '').trim() ? text : ''
        }
    },
    watch: {
        key: {handler() { this.load() }, immediate: true},
        'state.artworkEnabled'() { this.load() }
    },
    setup() {
        return {state}
    },
    methods: {
        async load() {
            this.details = null
            this.expanded = false
            if (!this.wanted) {
                return
            }
            const asked = this.key
            try {
                const response = await utils.request('artwork_details', {title: asked})
                const details = response.ok ? await response.json() : null
                if (asked === this.key && details && typeof details === 'object') {
                    this.details = details
                }
            } catch (err) {
                console.log('No details for ' + asked + ': ' + err)
            }
        }
    },
    template: `
    <div v-if="details" class="programme-about small">
      <div class="d-flex flex-wrap align-items-center gap-1 mb-1">
        <a v-if="rating" :href="details.link" target="_blank" rel="noopener" class="badge text-bg-warning text-decoration-none"
           :title="'TMDB user score, from ' + details.votes + ' votes'"><i class="bi bi-star-fill me-1" aria-hidden="true"></i>{{ rating }}</a>
        <span v-for="genre in (details.genres || []).slice(0, 4)" class="badge rounded-pill text-bg-secondary">{{ genre }}</span>
        <a :href="details.link" target="_blank" rel="noopener" class="text-decoration-none text-nowrap" title="More on TMDB"
           aria-label="More on TMDB">TMDB<i class="bi bi-box-arrow-up-right ms-1" aria-hidden="true"></i></a>
      </div>
      <div v-if="facts" class="text-body-secondary">{{ facts }}</div>
      <p v-if="overview" :class="['mb-0', 'mt-1', 'cursor-pointer', {'line-clamp-3': !expanded}]"
         @click="expanded = !expanded" :title="expanded ? '' : 'Show more'">{{ overview }}</p>
    </div>
    `
});
