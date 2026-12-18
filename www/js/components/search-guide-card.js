import store from "../store.js";
import myProgramElement from "./program-card.js";
import myUtils from "../utils.js";

export default function searchGuideCard() {
    return {searchGuideElement, SEARCH_DELAY_MSEC, MIN_TYPED};
}

const { defineComponent } = Vue;

const utils = myUtils()
const state = store().state;
const programElement = myProgramElement().programElement

// Searching starts by itself this long after typing stops, once this many letters are typed (Enter searches at once)
const SEARCH_DELAY_MSEC = 500;
const MIN_TYPED = 3;

const searchGuideElement = defineComponent({
    setup() {
        return {'state': state, MIN_TYPED}
    },
    data() {
        return {
            searchQuery: '',
            searchedFor: '',
            foundPrograms: [],
            searching: false,
            failed: false,
            showFinished: false
        }
    },
    components: {
        'program-item': programElement
    },
    computed: {
        finishedCount() {
            const now = Date.now()
            return this.foundPrograms.filter((m) => m.program.end <= now).length
        },
        shown() {
            const now = Date.now()
            return this.showFinished ? this.foundPrograms : this.foundPrograms.filter((m) => m.program.end > now)
        },
        days() {
            const days = []
            const sorted = [...this.shown].sort((a, b) => a.program.start - b.program.start)
            for (const match of sorted) {
                const label = utils.dayLabel(match.program.start)
                if (days.length === 0 || days.at(-1).label !== label) {
                    days.push({label, matches: []})
                }
                days.at(-1).matches.push(match)
            }
            return days
        }
    },
    watch: {
        searchQuery(query) {
            clearTimeout(this.timer)
            if ((query || '').trim().length >= MIN_TYPED) {
                this.timer = setTimeout(() => this.findPrograms(), SEARCH_DELAY_MSEC)
            }
        }
    },
    methods: {
        findPrograms() {
            clearTimeout(this.timer)
            const query = (this.searchQuery || '').trim()
            if (!query || query === this.searchedFor && !this.failed) {
                return
            }
            const search = ++this.searches
            this.searching = true
            this.failed = false
            utils.request('find_program', {'name': query}).then(response => {
                if (!response.ok) {
                    throw new Error('Search failed: ' + response.status);
                }
                return response.json();
            })
            .then(response => {
                if (search === this.searches) {
                    this.foundPrograms = Array.isArray(response) ? response : [];
                    this.searchedFor = query
                }
            })
            .catch(err => {
                if (search === this.searches) {
                    this.foundPrograms = [];
                    this.searchedFor = query
                    this.failed = true
                }
                console.log(err);
            })
            .finally(() => {
                if (search === this.searches) {
                    this.searching = false;
                }
            })
        },
        clear() {
            clearTimeout(this.timer)
            this.searches++
            this.searchQuery = ''
            this.searchedFor = ''
            this.foundPrograms = []
            this.searching = false
            this.failed = false
            this.$refs.input?.focus()
        }
    },
    created() {
        this.searches = 0  // only the latest search's answer is shown
    },
    beforeUnmount() {
        clearTimeout(this.timer)
    },
    template: `
    <form class="mb-3" role="search" @submit.prevent="findPrograms()">
      <div class="input-group input-group-lg">
        <span class="input-group-text"><i class="bi bi-search" aria-hidden="true"></i></span>
        <input ref="input" v-model="searchQuery" type="text" class="form-control" id="searchPrograms"
               placeholder="Search the guide by programme name" aria-label="Programme name" autocomplete="off">
        <button v-if="searchQuery" type="button" class="btn btn-outline-secondary" @click="clear()" aria-label="Clear the search">
          <i class="bi bi-x-lg" aria-hidden="true"></i></button>
        <button type="submit" class="btn btn-primary" :disabled="searching || !searchQuery.trim()">
          <span v-if="searching" class="spinner-border spinner-border-sm" aria-hidden="true"></span>
          <span :class="{'visually-hidden': searching}">Search</span>
        </button>
      </div>
    </form>

    <div v-if="searching" class="text-body-secondary py-3" role="status">
      <span class="spinner-border spinner-border-sm me-2" aria-hidden="true"></span>Searching the guide…
    </div>
    <div v-else-if="failed" class="alert alert-warning" role="alert">The search did not work. Try again in a moment.</div>
    <div v-else-if="!searchedFor" class="text-center text-body-secondary py-5">
      <i class="bi bi-search fs-1 d-block mb-2" aria-hidden="true"></i>
      Type at least {{ MIN_TYPED }} letters of a programme's name to search the next week of the guide.
    </div>
    <div v-else-if="foundPrograms.length === 0" class="text-center text-body-secondary py-5">
      Nothing in the guide matches “{{ searchedFor }}”.
    </div>
    <template v-else>
      <div class="d-flex flex-wrap align-items-center gap-3 mb-2">
        <p class="small text-body-secondary mb-0 me-auto">{{ shown.length }} {{ shown.length === 1 ? 'programme' : 'programmes' }} match “{{ searchedFor }}”</p>
        <div v-if="finishedCount" class="form-check form-switch mb-0 small">
          <input v-model="showFinished" class="form-check-input" type="checkbox" role="switch" id="showFinished">
          <label class="form-check-label" for="showFinished">Show {{ finishedCount }} already finished</label>
        </div>
      </div>
      <div v-if="shown.length === 0" class="text-center text-body-secondary py-4">
        Everything that matches has already been on.
      </div>
      <section v-for="day in days" :key="day.label" class="mb-3">
        <h2 class="h6 text-uppercase text-body-secondary day-heading py-2 mb-0">{{ day.label }}</h2>
        <div class="list-group">
          <program-item v-for="result in day.matches" :key="result.program.program_id" :match="result"/>
        </div>
      </section>
    </template>
    `
})
