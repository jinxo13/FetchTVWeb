import mySeriesItemElement from "./series-card.js";

const { defineComponent } = Vue;
const seriesItemElement = mySeriesItemElement().seriesItemElement

export default function seriesRecordingsCard() {
    return {seriesElement};
}

/** The series the box records every episode of */
const seriesElement = defineComponent({
    props: {
        series: Array
    },
    components: {
        'series-item': seriesItemElement
    },
    computed: {
        sortedSeries() {
            if (!this.series) {
                return []
            }
            return [...this.series].sort((a, b) => a.name.localeCompare(b.name))
        }
    },
    template: `
    <div class="card shadow-sm h-100">
      <div class="card-header bg-transparent d-flex align-items-center gap-2">
        <i class="bi bi-collection" aria-hidden="true"></i>
        <h2 class="h6 mb-0 flex-grow-1">Series recordings</h2>
        <span v-if="series" class="badge rounded-pill text-bg-secondary">{{ sortedSeries.length }}</span>
      </div>
      <div v-if="!series" class="card-body text-body-secondary" role="status">
        <span class="spinner-border spinner-border-sm me-2" aria-hidden="true"></span>Loading…
      </div>
      <div v-else-if="sortedSeries.length === 0" class="card-body text-body-secondary">
        No series are being recorded. Choose “Record series” on a programme to record every episode.
      </div>
      <div v-else class="list-group list-group-flush">
        <series-item v-for="item in sortedSeries" :key="item.id" :series="item"/>
      </div>
    </div>
    `
});
