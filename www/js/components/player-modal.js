import myStore from "../store.js";
import myWatch from "../watch.js";

const { defineComponent } = Vue;

export default()=>({
    playerElement
})

const state = myStore().state;
const watch = myWatch();

// A live recording may not have data yet when the player first asks for it
const MAX_RETRIES = 5;
const RETRY_MSEC = 3000;

const playerElement = defineComponent({
    setup() {
        return {'state': state}
    },
    data() {
        return {
            castSupported: false,
            castAvailable: false,
            retries: 0,
            hostname: window.location.hostname
        }
    },
    computed: {
        castHint() {
            const local = ['localhost', '127.0.0.1', '[::1]'].includes(this.hostname)
            return local ? 'The cast device fetches the video itself, so this page must be opened with the server\'s network address, not localhost.' : 'Cast to a Chromecast or AirPlay device'
        }
    },
    watch: {
        'state.player.src'(src) {
            const video = this.$refs.video
            this.retries = 0
            if (src) {
                video.src = src
                const result = video.play()
                if (result && result.catch) { result.catch(() => {}) }  // autoplay may need a click
            } else {
                video.removeAttribute('src')
                video.load()
            }
        }
    },
    methods: {
        onError() {
            if (!this.state.player.src) {
                return
            }
            if (this.state.player.live && this.retries < MAX_RETRIES) {
                this.retries++
                this.state.player.status = 'Waiting for the recording to start (' + this.retries + ')...'
                setTimeout(() => {
                    const video = this.$refs.video
                    if (this.state.player.src && video) {
                        video.src = this.state.player.src
                        video.play().catch(() => {})
                    }
                }, RETRY_MSEC)
                return
            }
            this.state.player.error = 'The video could not be played. The server log has the details.'
        },
        onPlaying() {
            this.state.player.error = ''
            if (this.state.player.live) {
                this.state.player.status = ''
            }
        },
        cast() {
            this.$refs.video.remote.prompt().catch((err) => {
                // Dismissing the device picker is not an error
                if (err && err.name !== 'NotAllowedError' && err.name !== 'AbortError') {
                    this.state.player.error = 'Casting failed: ' + err.message
                }
            })
        },
        closed() {
            watch.closePlayer()
        }
    },
    mounted() {
        const video = this.$refs.video
        this.castSupported = !!video.remote
        if (this.castSupported) {
            try {
                video.remote.watchAvailability((available) => { this.castAvailable = available })
                    .catch(() => { this.castAvailable = true })
            } catch (err) {
                this.castAvailable = true
            }
        }
        document.getElementById('playerModal').addEventListener('hidden.bs.modal', this.closed)
    },
    template: `
    <div class="modal fade" id="playerModal" tabindex="-1" aria-labelledby="playerModalLabel" aria-hidden="true" style="z-index: 1060 !important;">
      <div class="modal-dialog modal-lg modal-dialog-centered">
        <div class="modal-content">
          <div class="modal-header">
            <h5 class="modal-title" id="playerModalLabel">{{ state.player.title }}</h5>
            <button type="button" class="btn-close" data-bs-dismiss="modal" aria-label="Close"></button>
          </div>
          <div class="modal-body">
            <video ref="video" class="w-100 bg-black" controls autoplay playsinline
                   @error="onError" @playing="onPlaying"></video>
            <div v-if="state.player.status" class="text-muted small mt-2" role="status">{{ state.player.status }}</div>
            <div v-if="state.player.error" class="alert alert-danger mt-2 mb-0" role="alert">{{ state.player.error }}</div>
          </div>
          <div class="modal-footer">
            <div v-if="state.player.cleanup" class="form-check me-auto">
              <input class="form-check-input" type="checkbox" id="keepRecording" v-model="state.player.keep">
              <label class="form-check-label" for="keepRecording">Keep this recording</label>
            </div>
            <button v-if="castSupported" @click="cast()" type="button" class="btn btn-outline-secondary" :disabled="!castAvailable" :title="castHint">
              <svg class="bi" width="20" height="20" fill="currentColor"><use xlink:href="./img/bootstrap-icons-1.8.3/bootstrap-icons.svg#cast"/></svg> Cast
            </button>
            <button type="button" class="btn btn-secondary" data-bs-dismiss="modal">Close</button>
          </div>
        </div>
      </div>
    </div>
    `
});
