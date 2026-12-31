import myStore, {artworkChanged} from "../store.js";
import myUtils from "../utils.js";

const { defineComponent } = Vue;
const state = myStore().state
const utils = myUtils()

/**
 * For a title matched to the wrong show or movie: searches TMDB and keeps the one chosen (on EPG-Art-Enhancer), after
 * which the title's pictures and details are fetched again.
 */
export default function fixMatchLink() {
    return {fixMatchElement};
}

const fixMatchElement = defineComponent({
    props: {
        title: String
    },
    data() {
        return {open: false, query: '', results: [], message: '', busy: false}
    },
    computed: {
        key() {
            return String(this.title || '').trim()
        }
    },
    methods: {
        toggle() {
            this.open = !this.open
            if (this.open) {
                this.query = this.key
                this.search()
            }
        },
        async search() {
            this.results = []
            this.message = 'Searching…'
            this.busy = true
            try {
                const response = await utils.request('artwork_matches', {title: this.key, q: this.query})
                const found = response.ok ? (await response.json()).results : null
                this.results = found || []
                if (found) {
                    this.message = found.length ? '' : 'Nothing found. Try fewer words.'
                } else {
                    this.message = 'The search failed.'
                }
            } catch {
                this.message = 'The search failed.'
            }
            this.busy = false
        },
        async choose(action, reference = '') {
            this.busy = true
            try {
                const response = await utils.request('set_artwork_match', {title: this.key, action, reference})
                if (response.ok) {
                    this.open = false
                    artworkChanged(state, this.key)
                } else {
                    this.message = 'The match could not be saved.'
                }
            } catch {
                this.message = 'The match could not be saved.'
            }
            this.busy = false
        }
    },
    template: `
    <div class="fix-match mt-1" @click.stop @keydown.enter.stop>
      <button type="button" class="btn btn-link btn-sm border-0 p-0 text-decoration-none text-body-secondary fix-match-toggle"
              :aria-expanded="open" @click="toggle()"><i class="bi bi-pencil me-1" aria-hidden="true"></i>Wrong match?</button>
      <div v-if="open" class="fix-match-panel border rounded p-2 mt-1">
        <form class="input-group input-group-sm" @submit.prevent="search()">
          <input type="search" class="form-control" v-model="query" aria-label="Search TMDB">
          <button type="submit" class="btn btn-primary" :disabled="busy">Search</button>
        </form>
        <div v-if="message" class="text-body-secondary mt-2" role="status">{{ message }}</div>
        <ul v-if="results.length" class="list-unstyled mb-0 mt-2 fix-match-results">
          <li v-for="found in results" :key="found.tmdb" class="d-flex gap-2 mb-2">
            <img v-if="found.thumbnail" :src="found.thumbnail" alt="" loading="lazy" class="fix-match-thumbnail rounded">
            <span v-else class="fix-match-thumbnail"></span>
            <div class="flex-grow-1 min-w-0">
              <div><strong>{{ found.name }}</strong> <span class="text-body-secondary">{{ found.year ? '(' + found.year + ') · ' : '' }}{{ found.media === 'tv' ? 'Show' : 'Movie' }}</span></div>
              <div class="line-clamp-2 text-body-secondary">{{ found.overview }}</div>
            </div>
            <button type="button" class="btn btn-outline-primary btn-sm align-self-center fix-match-use" :disabled="busy"
                    :aria-label="'Use ' + found.name" @click="choose('set', found.tmdb)">Use</button>
          </li>
        </ul>
        <button type="button" class="btn btn-link btn-sm border-0 p-0 mt-1 fix-match-automatic" :disabled="busy"
                @click="choose('automatic')">Back to the automatic match</button>
      </div>
    </div>
    `
});
