import myStore, {artworkVersion} from "../store.js";
import myUtils from "../utils.js";
import myFixMatch from "./fix-match-link.js";

const { defineComponent } = Vue;
const state = myStore().state
const utils = myUtils()

export default function programmeAbout() {
    return {aboutElement};
}

// news and sport get no details (EPG-Art-Enhancer does not match their generic titles)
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

// a sentence shorter than this ("Dr.") is too little to tell a repeat by
const REPEAT_LETTERS = 15

/** The sentences of `overview` that `synopsis` does not have, whatever the spacing, case and punctuation of either */
function withoutRepeats(overview, synopsis) {
    const letters = (text) => String(text || '').toLowerCase().replaceAll(/[^\p{L}\p{N}]/gu, '')
    const said = letters(synopsis)
    const text = String(overview || '').trim()
    if (letters(text) === said) {
        return ''
    }
    return text.split(/(?<=[.!?])\s+/).filter((sentence) => {
        const words = letters(sentence)
        return words.length < REPEAT_LETTERS || !said.includes(words)
    }).join(' ')
}

/** The leading players as a row of photos with their names and who they play */
const castList = {
    props: {people: Array},
    template: `
          <ul v-if="people.length" class="list-unstyled about-cast mt-2 mb-0" aria-label="Cast">
            <li v-for="person in people" :key="person.name + person.character">
              <component :is="person.id ? 'a' : 'div'" class="cast-link" :href="person.id ? 'cast_link?id=' + person.id : null"
                         :target="person.id ? '_blank' : null" rel="noopener" :title="person.id ? person.name + ' on IMDb' : null">
              <img v-if="person.photo" :src="person.photo" alt="" loading="lazy" decoding="async">
              <i v-else class="bi bi-person-fill cast-no-photo" aria-hidden="true"></i>
              <div class="cast-name">{{ person.name }}</div>
              <div class="text-body-secondary">{{ person.character }}</div>
              </component>
            </li>
          </ul>
    `
};

/**
 * What TMDB says about a programme's show or movie, from EPG-Art-Enhancer (through /artwork_details): its score, genres,
 * years, seasons, network and overview. Nothing is shown while there are none. The guide's description, which may be
 * given as the content, stands before the overview and is shown whatever TMDB has.
 */
const aboutElement = defineComponent({
    components: {'fix-match': myFixMatch().fixMatchElement, 'cast-list': castList},
    props: {
        title: String,
        genre: String,
        // the guide's own synopsis: what it says already is left out of TMDB's overview
        synopsis: String,
        // the episode, for a link to its own page: {season, episode, subtitle, description}
        episode: Object,
        // for a card with its own column under the picture: the score, genres and link are given to the card
        // (the 'details' event) to show there, and the rest waits under "About the show"
        side: Boolean,
        // beside the guide's synopsis, the overview waits for a button, except a series': that is about the whole show
        fold: Boolean
    },
    data() {
        return {details: null, expanded: false, unfolded: false, shownFor: ''}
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
            return withoutRepeats(this.details?.overview, this.synopsis)
        },
        asked() {
            return utils.episodeAsked(this.episode || {})
        },
        // what a change of asks for other details
        wantedKey() {
            return JSON.stringify([this.key, this.asked, artworkVersion(state, this.key)])
        },
        // the leading players, when the server gives them: their names, who they play and their photos
        cast() {
            return this.details?.cast || []
        },
        about() {
            return this.side && this.details && (this.facts || this.overview || this.cast.length)
        },
        folds() {
            return this.fold && !!this.synopsis && this.details?.media !== 'tv'
        }
    },
    watch: {
        wantedKey: {handler() { this.load() }, immediate: true},
        details(details) { this.$emit('details', details) },
        'state.artworkEnabled'() { this.load() }
    },
    setup() {
        return {state}
    },
    methods: {
        async load() {
            // after a change of match the same programme stays as it is until its new details are here
            const programme = JSON.stringify([this.key, this.asked])
            if (programme !== this.shownFor || !this.wanted) {
                this.details = null
                this.expanded = false
                this.unfolded = false
            }
            this.shownFor = programme
            if (!this.wanted) {
                return
            }
            const asked = this.wantedKey
            try {
                const response = await utils.request('artwork_details',
                    {title: this.key, ...this.asked, ...artworkVersion(state, this.key)})
                const details = response.ok ? await response.json() : null
                if (asked === this.wantedKey) {
                    this.details = details && typeof details === 'object' ? details : null
                }
            } catch (err) {
                console.log('No details for ' + this.key + ': ' + err)
            }
        }
    },
    emits: ['details'],
    template: `
    <div v-if="side" class="programme-about small">
      <template v-if="about">
        <button type="button" class="btn btn-link btn-sm border-0 p-0 text-decoration-none about-more" :aria-expanded="unfolded"
                @click="unfolded = !unfolded">About the {{ details.media === 'movie' ? 'movie' : 'show' }}<i
                :class="['bi', 'ms-1', unfolded ? 'bi-chevron-up' : 'bi-chevron-down']" aria-hidden="true"></i></button>
        <div v-if="unfolded" class="mt-1">
          <fix-match :title="key"/>
          <div v-if="facts" class="text-body-secondary">{{ facts }}</div>
          <p v-if="overview" class="mb-0 mt-1">{{ overview }}</p>
          <cast-list :people="cast"/>
        </div>
      </template>
    </div>
    <div v-else-if="details || $slots.default" class="programme-about small">
      <div v-if="details" class="d-flex flex-wrap align-items-center gap-1 mb-1">
        <a v-if="rating" :href="details.link" target="_blank" rel="noopener" class="badge text-bg-warning text-decoration-none"
           :title="'TMDB user score, from ' + details.votes + ' votes'"><i class="bi bi-star-fill me-1" aria-hidden="true"></i>{{ rating }}</a>
        <span v-for="genre in (details.genres || []).slice(0, 4)" class="badge rounded-pill text-bg-secondary">{{ genre }}</span>
        <a :href="details.link" target="_blank" rel="noopener" class="text-decoration-none text-nowrap" title="More on TMDB"
           aria-label="More on TMDB">TMDB<i class="bi bi-box-arrow-up-right ms-1" aria-hidden="true"></i></a>
      </div>
      <div v-if="details && facts" class="text-body-secondary">{{ facts }}</div>
      <slot></slot>
      <p v-if="overview && !folds" :class="['mb-0', 'mt-1', 'cursor-pointer', {'line-clamp-3': !expanded}]"
         @click="expanded = !expanded" :title="expanded ? '' : 'Show more'">{{ overview }}</p>
      <template v-if="details">
        <button type="button" class="btn btn-link btn-sm border-0 p-0 mt-1 text-decoration-none about-more" :aria-expanded="unfolded"
                @click="unfolded = !unfolded">More from TMDB<i
                :class="['bi', 'ms-1', unfolded ? 'bi-chevron-up' : 'bi-chevron-down']" aria-hidden="true"></i></button>
        <div v-if="unfolded" class="mt-1">
          <fix-match :title="key"/>
          <p v-if="overview && folds" class="mb-0">{{ overview }}</p>
          <cast-list :people="cast"/>
        </div>
      </template>
    </div>
    `
});
