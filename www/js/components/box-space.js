import myUtils from "../utils.js";

export default function boxSpace() {
    return {spaceElement};
}

const { defineComponent } = Vue;

const utils = myUtils()
// a box gives its space in GB
const GB = 1024 ** 3

/** How full a box is: what is used and free, with a bar */
const spaceElement = defineComponent({
    props: {
        box: Object,
        showName: Boolean  // where there is more than one box
    },
    computed: {
        total() {
            return Number(this.box?.storage?.recordings_space) || 0
        },
        free() {
            return Number(this.box?.storage?.free_space) || 0
        },
        used() {
            return Math.max(0, this.total - this.free)
        },
        percent() {
            return this.total > 0 ? Math.round(this.used / this.total * 100) : 0
        },
        /** The figure shown: a little in use on a big drive must not read as none */
        percentText() {
            return !this.percent && this.used > 0 ? '<1' : String(this.percent)
        },
        usedLabel() {
            return utils.getFileSize(this.used * GB) + ' used (' + this.percentText + '%)'
        },
        freeLabel() {
            return utils.getFileSize(this.free * GB) + ' free of ' + utils.getFileSize(this.total * GB)
        },
        barClass() {
            if (this.percent >= 90) {
                return 'bg-danger'
            }
            return this.percent >= 75 ? 'bg-warning' : 'bg-primary'
        }
    },
    template: `
    <div class="box-space">
      <div class="d-flex flex-wrap justify-content-between column-gap-3 small text-body-secondary mb-1">
        <span><i class="bi bi-hdd me-1" aria-hidden="true"></i><template v-if="showName">{{ box.label }}: </template>{{ usedLabel }}</span>
        <span>{{ freeLabel }}</span>
      </div>
      <div class="progress" style="height: .5rem;" role="progressbar" :aria-valuenow="percent" aria-valuemin="0" aria-valuemax="100"
           :aria-label="showName ? 'Recording space used on ' + box.label : 'Recording space used'">
        <div :class="['progress-bar', barClass]" :style="{width: percent + '%'}"></div>
      </div>
    </div>
    `
})
