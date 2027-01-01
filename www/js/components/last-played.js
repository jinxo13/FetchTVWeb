// What was last played, as a row of cards to scroll through above the recordings: pressing one plays it, and it can be
// taken off the list.
import store from "../store.js";
import myUtils from "../utils.js";
import myActions from "../actions.js";
import myWatch from "../watch.js";
import myProgramPoster from "./program-poster.js";

const { defineComponent } = Vue;
const state = store().state
const utils = myUtils()
const actions = myActions()
const watch = myWatch()

export default function lastPlayed() {
    return {lastPlayedElement};
}

const lastPlayedElement = defineComponent({
    components: {'program-poster': myProgramPoster().posterElement},
    // recordings: those to show, the latest played first
    props: {recordings: Array},
    methods: {
        episode(r) {
            return utils.episodeLabel(r.season, r.episode, r.episode_title)
        },
        details(r) {
            return [utils.dayLabel(r.record_start) + ', ' + utils.getTime(r.record_start),
                utils.durationLabel(r.record_end - r.record_start), utils.getFileSize(r.size * 1024)].filter(Boolean).join(' · ')
        },
        entry(r) {
            return state.played.find((p) => p.terminal_id === r.terminal_id && p.recording_id === String(r.id))
        },
        watched(r) {
            const found = this.entry(r)
            const length = found?.duration || (r.record_end - r.record_start) / 1000  // times are in ms
            return found && length > 0 ? Math.min(100, Math.round(100 * found.position / length)) : 0
        },
        play(r) {
            watch.watchRecording(r)
        },
        /** Off the list only: it can still be carried on from where it was left */
        async remove(r) {
            const entry = this.entry(r)
            const ok = await actions.act('unlist:' + r.terminal_id + ':' + r.id, 'unlist_played',
                {terminal_id: r.terminal_id, recording_id: r.id}, {failure: 'Could not take it off the list'})
            if (ok && entry) {
                entry.hidden = true
            }
        },
        scroll(direction) {
            const row = this.$refs.row
            row.scrollBy?.({left: direction * row.clientWidth * 0.8, behavior: 'smooth'})
        }
    },
    template: `
    <section id="lastPlayed" class="mb-3" aria-labelledby="lastPlayedTitle">
      <div class="d-flex align-items-center gap-2 mb-1">
        <h2 class="h6 mb-0 me-auto" id="lastPlayedTitle">Last played</h2>
        <template v-if="recordings.length > 1">
          <button type="button" class="btn btn-sm btn-outline-secondary" @click="scroll(-1)" aria-label="Scroll back">
            <i class="bi bi-chevron-left" aria-hidden="true"></i></button>
          <button type="button" class="btn btn-sm btn-outline-secondary" @click="scroll(1)" aria-label="Scroll on">
            <i class="bi bi-chevron-right" aria-hidden="true"></i></button>
        </template>
      </div>
      <div class="carousel-row" ref="row">
        <div v-for="r in recordings" :key="r.terminal_id + ':' + r.id" class="card last-card">
          <div class="card-body d-flex gap-2 p-2">
            <program-poster :title="r.name" :picture="r.picture"
                            :episode="{season: r.season, episode: r.episode, subtitle: r.episode_title, description: r.description}"/>
            <div class="flex-grow-1 min-w-0">
              <button type="button" class="btn btn-link stretched-link p-0 fw-semibold text-body text-decoration-none text-start text-truncate d-block last-play"
                      @click="play(r)" :title="'Play ' + r.name">{{ r.name }}</button>
              <div v-if="episode(r)" class="small text-truncate">{{ episode(r) }}</div>
              <div class="small text-body-secondary text-truncate">{{ details(r) }}</div>
              <div class="progress my-1" style="height: 0.35rem;" role="progressbar" aria-label="How far watched"
                   :aria-valuenow="watched(r)" aria-valuemin="0" aria-valuemax="100">
                <div class="progress-bar" :style="{width: watched(r) + '%'}"></div>
              </div>
              <div v-if="r.description" class="small text-body-secondary line-clamp-2">{{ r.description }}</div>
            </div>
            <button type="button" class="btn-close flex-none last-remove" @click="remove(r)"
                    :aria-label="'Take ' + r.name + ' off Last played'" title="Take off this list"></button>
          </div>
        </div>
      </div>
    </section>
    `
})
