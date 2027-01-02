import myUtils from "../utils.js";
import myStore from "../store.js";
import myWatch from "../watch.js";
import myStreamLink from "./stream-link.js";
import myPlayerRecord from "./player-record.js";

const utils = myUtils();

const { defineComponent } = Vue;

export default function playerWindow() {
    return {playerElement};
}

const state = myStore().state;
const watch = myWatch();

// A live recording may not have data yet when the player first asks for it
const MAX_RETRIES = 5;
const RETRY_MSEC = 3000;
const SKIP_SEC = 30;
const SAVE_EVERY_SEC = 10;  // how often the position is saved while playing
const MAX_RESUMES = 3;  // of a damaged recording, each a little further on
const RESUME_SKIP_SEC = 5;
const MAX_RECONNECTS = 20;  // after a dropped connection, RETRY_MSEC apart: long enough for the server to restart
const RECOVERED_SEC = 10;  // played this long again, a later failure is a new one
const EARLY_END_SEC = 60;  // a stream that ends further than this from the recording's end was cut off
const DECODE_ERROR = 3;  // MediaError.code for video that is damaged; anything else is the connection
const AD_END_SEC = 2;  // nothing worth skipping is left of a break
const SPEEDS = [1, 2, 4, 8];  // fast forward, where there is no seek bar
const BEHIND_SEC = 5;  // closer than this to the broadcast counts as live
// The player is a window drawn on the page: it can be moved, resized, maximised to fill the tab, and
// made full screen. It works the same in every browser, and nothing can block it.
const MIN_WIDTH = 320;
const MIN_HEIGHT = 240;
const DEFAULT_WIDTH = 640;
const MARGIN = 16;
const BARS_MSEC = 3000;  // how long the title bar and controls stay over a full screen picture
const DRAG_END_MSEC = 250;  // by when the browser has said that a drag of the seek bar changed it
const CONTROLS_HEIGHT = 110;   // title bar, seek bar and padding, added to a 16:9 picture
const NARROW = 576;            // on a screen narrower than this (a phone) the player fills it
const GEOMETRY_KEY = 'fetchtvweb.player';
const STYLE_ID = 'player-window-style';
const STYLE = `
.player-window { position: fixed; z-index: 1045; display: flex; flex-direction: column; overflow: hidden;
  background: var(--bs-body-bg); color: var(--bs-body-color); border: 1px solid var(--bs-border-color);
  border-radius: .5rem; }
.player-window.player-maximised { inset: 0 !important; width: auto !important; height: auto !important; border-radius: 0; }
.player-window:fullscreen { inset: 0; width: 100% !important; height: 100% !important; border-radius: 0; }
.player-window.player-fullscreen { border: 0; outline: 0; background: #000; }
.player-fullscreen .player-header, .player-fullscreen .player-bottom { position: absolute; left: 0; right: 0; z-index: 3;
  background: rgba(0, 0, 0, .7); transition: opacity .2s; }
.player-window.player-fullscreen .player-header { top: 0; border-bottom: 0; }
.player-fullscreen .player-bottom { bottom: 0; }
.player-window.player-fullscreen .player-skip-ad { bottom: 6rem; transition: opacity .2s; }
.player-bars-hidden .player-header, .player-bars-hidden .player-bottom, .player-bars-hidden .player-skip-ad { opacity: 0;
  pointer-events: none; }
.player-window.player-bars-hidden, .player-window.player-bars-hidden video { cursor: none; }
.player-window .player-header { cursor: move; user-select: none; touch-action: none;
  border-bottom: 1px solid var(--bs-border-color); }
.player-window.player-maximised .player-header, .player-window:fullscreen .player-header { cursor: default; }
.player-window .player-header .btn { line-height: 1; padding: .25rem .4rem; }
.player-window .player-screen { position: relative; display: flex; flex-direction: column; flex: 1 1 auto; min-height: 0; }
.player-window video { flex: 1 1 auto; min-height: 0; width: 100%; background: #000; object-fit: contain; }
.player-window .player-loading { position: absolute; inset: 0; display: flex; flex-direction: column; align-items: center;
  justify-content: center; gap: .5rem; padding: 1rem; text-align: center; color: #fff; pointer-events: none; }
.player-window .player-grip { position: absolute; right: 0; bottom: 0; width: 18px; height: 18px; cursor: nwse-resize;
  touch-action: none; background: linear-gradient(135deg, transparent 50%, var(--bs-secondary-color) 50%, transparent 60%,
  transparent 70%, var(--bs-secondary-color) 70%, transparent 80%); }
.player-window.player-maximised .player-grip, .player-window:fullscreen .player-grip { display: none; }
.player-window video { cursor: pointer; }
.player-window .player-resume { position: absolute; inset: 0; z-index: 2; display: flex; flex-wrap: wrap;
  align-content: center; justify-content: center; gap: .5rem; padding: 1rem; }
.player-window .player-skip-ad { position: absolute; right: 1rem; bottom: 1rem; z-index: 2; }
.player-window .player-controls .btn { line-height: 1; }
.player-window .player-volume { width: 5rem; }
@container player (max-width: 480px) { .player-window .player-volume, .player-window .player-behind-words { display: none; }
  .player-window .player-controls { gap: .25rem !important; } }
.player-window { container: player / inline-size; }
.own-player-panel { position: fixed; z-index: 1045; right: 1rem; bottom: 1rem; width: min(24rem, calc(100vw - 2rem)); }
`;

/** 75 -> "1:15", 3725 -> "1:02:05" */
export function formatTime(seconds) {
    const total = Math.max(0, Math.floor(Number(seconds) || 0));
    const h = Math.floor(total / 3600), m = Math.floor(total / 60) % 60, s = total % 60;
    const pad = (n) => String(n).padStart(2, '0');
    return h ? h + ':' + pad(m) + ':' + pad(s) : m + ':' + pad(s);
}

/** Where the player first opens: bottom right, 16:9 */
export function defaultGeometry(viewWidth, viewHeight) {
    const w = Math.min(DEFAULT_WIDTH, viewWidth - 2 * MARGIN);
    const h = Math.round(w * 9 / 16) + CONTROLS_HEIGHT;
    return clampGeometry({x: viewWidth - w - MARGIN, y: viewHeight - h - MARGIN, w, h}, viewWidth, viewHeight);
}

/** Keeps the player on the screen and at least its smallest size */
export function clampGeometry(g, viewWidth, viewHeight) {
    const w = Math.round(Math.max(Math.min(g.w, viewWidth), Math.min(MIN_WIDTH, viewWidth)));
    const h = Math.round(Math.max(Math.min(g.h, viewHeight), Math.min(MIN_HEIGHT, viewHeight)));
    const x = Math.round(Math.max(0, Math.min(g.x, viewWidth - w)));
    const y = Math.round(Math.max(0, Math.min(g.y, viewHeight - h)));
    return {x, y, w, h};
}

function savedGeometry() {
    try {
        const saved = JSON.parse(globalThis.localStorage?.getItem(GEOMETRY_KEY) || 'null');
        return saved && ['x', 'y', 'w', 'h'].every((k) => Number.isFinite(saved[k])) ? saved : null;
    } catch (err) {
        console.log('Ignoring the saved player position: ' + err);
        return null;
    }
}

function fullscreenElement() {
    return document.fullscreenElement || document.webkitFullscreenElement || null;
}

function viewSize() {
    return [globalThis.innerWidth, globalThis.innerHeight];
}

const playerElement = defineComponent({
    components: {'stream-link': myStreamLink().streamLinkElement, 'player-record': myPlayerRecord().recordElement},
    setup() {
        return {'state': state}
    },
    data() {
        const saved = savedGeometry();
        const [vw, vh] = viewSize();
        return {
            castSupported: false,
            castAvailable: false,
            fullscreenSupported: false,
            retries: 0,
            resumes: 0,
            reconnects: 0,
            reconnect: null,  // the timer of the next try
            position: 0,      // seconds into the recording
            dragging: null,   // where the seek bar is being dragged to
            skipSec: SKIP_SEC,
            geometry: saved ? clampGeometry(saved, vw, vh) : defaultGeometry(vw, vh),
            maximised: saved ? !!saved.maximised : vw < NARROW,
            fullscreen: false,
            barsShown: false,  // the title bar and controls, over a full screen picture
            playing: false,
            waiting: false,  // there is a video to play and no picture yet, or it has stalled
            behind: 0,  // seconds a channel is being watched behind the broadcast
            liveSince: null,  // when the channel's picture began, by this computer's clock
            speed: 1,
            muted: false,
            volume: 1,
            hostname: globalThis.location.hostname
        }
    },
    computed: {
        /** The advertisement break being watched, as [start, end]; undefined outside one */
        adBreak() {
            return this.state.player.seek?.breaks?.find(([start, end]) =>
                this.position >= start && this.position < end - AD_END_SEC)
        },
        /** Full screen shows only the picture while it plays, until the mouse or a key is used */
        barsHidden() {
            return this.fullscreen && this.playing && !this.barsShown && this.dragging === null && !this.state.player.error
        },
        behindText() {
            return this.behind >= BEHIND_SEC ? formatTime(this.behind) : ''
        },
        /** The first button pauses; when paused, or fast forwarding, it plays */
        canPause() {
            return this.playing && this.speed === 1
        },
        /** Something to catch up with: a paused channel, or a recording still being made (which has no seek bar) */
        canSpeedUp() {
            const {src, seek, channel} = this.state.player
            return !!src && !seek && (!channel || !!this.behindText)
        },
        /** What to say over the picture while there is none to see; '' once it plays or has failed */
        loadingText() {
            const {src, status, error, channel} = this.state.player
            if (error || !(this.waiting || (!src && status))) {
                return ''
            }
            return status || (channel ? 'Starting the channel...' : 'Loading...')
        },
        castHint() {
            const local = ['localhost', '127.0.0.1', '[::1]'].includes(this.hostname)
            return local ? 'The cast device fetches the video itself, so this page must be opened with the server\'s network address, not localhost.' : 'Cast to a Chromecast or AirPlay device'
        },
        shownPosition() {
            return this.dragging ?? this.position
        },
        windowStyle() {
            const g = this.geometry
            return {left: g.x + 'px', top: g.y + 'px', width: g.w + 'px', height: g.h + 'px'}
        }
    },
    watch: {
        'state.player.seek.url'() {
            this.resumes = 0
            this.reconnects = 0
        },
        'state.player.open'(open) {
            if (open) {
                this.$nextTick(() => this.$refs.panel?.focus({preventScroll: true}))
            } else if (this.fullscreen) {
                this.toggleFullscreen()
            }
        },
        'state.player.src'(src) {
            const video = this.$refs.video
            this.retries = 0
            this.stopReconnecting()
            this.waiting = !!src
            this.liveSince = null
            this.behind = 0
            this.setSpeed(1)
            this.position = this.state.player.seek ? this.state.player.seek.offset : 0
            if (src) {
                video.src = src
                const result = video.play()
                if (result?.catch) { result.catch(() => {}) }  // autoplay may need a click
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
            if (this.state.player.channel) {
                // nothing is being recorded that could turn up later
                this.waiting = false
                this.state.player.status = ''
                const source = this.state.player.channelSource
                if (source === 'IPTV') {
                    this.state.player.error = 'The IPTV stream is unavailable. Try again or switch to an aerial channel.'
                } else if (source === 'Aerial') {
                    this.state.player.error = 'The aerial channel is unavailable. Check the shared tuners and reception, or try IPTV.'
                } else {
                    this.state.player.error = 'The channel did not start. Check its source and tuner availability.'
                }
                return
            }
            const seek = this.state.player.seek
            const started = seek && this.position > 0
            if (this.state.player.live && !started && this.retries < MAX_RETRIES) {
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
            if (seek && this.$refs.video?.error?.code === DECODE_ERROR ? this.resume() : this.carryOn()) {
                return
            }
            this.giveUp()
        },
        /** After a dropped connection, waits for the server and starts again where the picture had got to. What the
         * browser has buffered plays on meanwhile. */
        carryOn() {
            if (!this.state.player.seek) {
                return false
            }
            if (this.reconnect) {
                return true  // a try is on its way
            }
            if (this.reconnects >= MAX_RECONNECTS) {
                return false
            }
            this.reconnects++
            this.waiting = true
            const src = this.state.player.src
            this.reconnect = setTimeout(async () => {
                const up = await fetch('artwork_status', {cache: 'no-store'}).then((answer) => answer.ok, () => false)
                this.reconnect = null
                if (this.state.player.src !== src) {
                    return  // sought elsewhere, or closed, meanwhile
                }
                if (!up) {
                    this.carryOn() || this.giveUp()
                    return
                }
                this.seek(this.position)
                if (this.state.player.src === src) {  // the same place as it was started from: ask for it again
                    this.$refs.video.src = src
                    this.$refs.video.play()?.catch(() => {})
                }
            }, RETRY_MSEC)
            return true
        },
        stopReconnecting() {
            clearTimeout(this.reconnect)
            this.reconnect = null
        },
        giveUp() {
            this.waiting = false
            const at = this.state.player.seek ? ' It stopped at ' + formatTime(this.position) + '.' : ''
            const why = this.$refs.video?.error?.message
            this.state.player.error = 'The video could not be played.' + at + (why ? ' The browser said: ' + why : '')
        },
        /** A stream can end cleanly when what makes it stops: well short of the end, that is a dropped connection */
        onEnded() {
            const seek = this.state.player.seek
            if (seek && this.state.player.src && this.position < seek.duration - EARLY_END_SEC && !this.carryOn()) {
                this.giveUp()
            }
        },
        /** Carries on past a damaged part in a recording that can be seeked */
        resume() {
            if (!this.state.player.seek || this.resumes >= MAX_RESUMES) {
                return false
            }
            this.resumes++
            console.log('Playback failed at ' + formatTime(this.position) + ': ' + this.$refs.video?.error?.message)
            this.skip(this.resumes * RESUME_SKIP_SEC)
            return true
        },
        onTimeUpdate() {
            const seek = this.state.player.seek
            if (seek) {
                const played = this.$refs.video.currentTime
                this.position = Math.min(seek.duration, seek.offset + played)
                if (played >= RECOVERED_SEC) {
                    this.resumes = 0
                    this.reconnects = 0
                }
                if (played > 0 && this.state.player.recording) {
                    const last = this.state.player.watched
                    this.state.player.watched = this.position
                    if (last === null || Math.floor(last / SAVE_EVERY_SEC) !== Math.floor(this.position / SAVE_EVERY_SEC)) {
                        watch.savePosition()
                    }
                }
            }
        },
        seek(seconds) {
            this.dragging = null
            this.position = Number(seconds)
            watch.seekTo(seconds)
        },
        startAt(seconds) {
            this.position = seconds
            watch.startAt(seconds)
        },
        onPause() {
            this.playing = false
            watch.savePosition()
        },
        onPageHide() {
            watch.savePosition((path, params) => utils.request(path, params, {keepalive: true}))
        },
        skipAd() {
            if (this.adBreak) {
                this.seek(this.adBreak[1])
            }
        },
        /** Let go of where it was picked up, the seek bar does not say so: it then follows the picture again */
        startSeekDrag() {
            clearTimeout(this.dragTimer)
            const end = () => {
                globalThis.removeEventListener('pointerup', end)
                globalThis.removeEventListener('pointercancel', end)
                this.dragTimer = setTimeout(() => { this.dragging = null }, DRAG_END_MSEC)
            }
            globalThis.addEventListener('pointerup', end)
            globalThis.addEventListener('pointercancel', end)
        },
        skip(seconds) {
            this.seek(this.position + seconds)
        },
        formatTime,
        /** How far the picture has fallen behind: the time since it began, less the time of it played */
        measureBehind() {
            const video = this.$refs.video
            if (this.liveSince !== null && video) {
                this.behind = Math.max(0, Math.floor((Date.now() - this.liveSince) / 1000 - video.currentTime))
                if (this.speed > 1 && this.behind < BEHIND_SEC + this.speed) {
                    this.setSpeed(1)  // caught up, with a little in hand so that the picture does not stall
                }
            }
        },
        setSpeed(speed) {
            this.speed = speed
            this.$refs.video.playbackRate = speed
        },
        /** The next speed up, and from the fastest back to normal */
        fastForward() {
            const speed = SPEEDS[(SPEEDS.indexOf(this.speed) + 1) % SPEEDS.length]
            if (this.$refs.video.paused) {
                this.togglePlay()
            }
            this.setSpeed(speed)
        },
        /** The picture has stalled: the video is not coming fast enough for this speed */
        onWaiting() {
            this.waiting = !!this.state.player.src
            if (this.speed > 1) {
                this.setSpeed(SPEEDS[SPEEDS.indexOf(this.speed) - 1])
            }
        },
        /** Starts the channel again, at what is being broadcast now */
        goLive() {
            const video = this.$refs.video
            this.liveSince = null
            this.behind = 0
            this.setSpeed(1)
            this.waiting = true
            this.state.player.error = ''
            video.src = this.state.player.src
            const result = video.play()
            if (result?.catch) { result.catch(() => {}) }
        },
        onPlaying() {
            this.waiting = false
            if (this.state.player.channel && this.liveSince === null) {
                this.liveSince = Date.now() - this.$refs.video.currentTime * 1000
            }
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
        close() {
            watch.closePlayer()
        },
        /** The player's own controls: the browser's would show a second progress bar that counts from the last seek */
        togglePlay() {
            const video = this.$refs.video
            const fast = this.speed > 1
            this.setSpeed(1)  // Play ends a fast forward, as on a TV box
            if (fast && !video.paused) {
                return
            }
            if (video.paused) {
                const result = video.play()
                if (result?.catch) { result.catch(() => {}) }
            } else {
                video.pause()
            }
        },
        toggleMute() {
            this.$refs.video.muted = !this.$refs.video.muted
        },
        setVolume(value) {
            const video = this.$refs.video
            video.volume = Math.max(0, Math.min(1, Number(value)))
            video.muted = video.volume === 0
        },
        onVolumeChange() {
            this.muted = this.$refs.video.muted
            this.volume = this.$refs.video.volume
        },
        toggleMaximised() {
            this.maximised = !this.maximised
            this.saveGeometry()
        },
        /**
         * The whole player goes full screen, so that its own controls can be shown over the picture.
         * Safari on an iPhone can only show the video itself full screen, with Apple's controls.
         */
        toggleFullscreen() {
            const panel = this.$refs.panel
            const video = this.$refs.video
            let result
            if (fullscreenElement()) {
                result = (document.exitFullscreen || document.webkitExitFullscreen).call(document)
            } else if (panel.requestFullscreen) {
                result = panel.requestFullscreen()
            } else if (panel.webkitRequestFullscreen) {
                result = panel.webkitRequestFullscreen()
            } else if (video.webkitEnterFullscreen) {
                video.webkitEnterFullscreen()
            }
            if (result?.catch) {
                result.catch((err) => { this.state.player.error = 'Full screen is not available: ' + err.message })
            }
        },
        onFullscreenChange() {
            this.fullscreen = !!fullscreenElement() && fullscreenElement() === this.$refs.panel
            clearTimeout(this.barsTimer)
            this.barsShown = false
        },
        showBars() {
            if (!this.fullscreen) {
                return
            }
            this.barsShown = true
            clearTimeout(this.barsTimer)
            this.barsTimer = setTimeout(() => { this.barsShown = false }, BARS_MSEC)
        },
        /** A tap on a full screen picture with its bars hidden only shows them; see onPictureClick */
        onPointerDown(event) {
            this.tapShowedBars = event.pointerType === 'touch' && this.barsHidden
            this.showBars()
        },
        onPictureClick() {
            if (!this.tapShowedBars) {
                this.togglePlay()
            }
        },
        /** Browsers also report a move when only the page under a still pointer changed: that shows nothing */
        onPointerMove(event) {
            const at = event.screenX + ',' + event.screenY
            if (at !== this.pointerAt) {
                this.pointerAt = at
                this.showBars()
            }
        },
        onKey(event) {
            this.showBars()
            const target = event.target
            const typing = target?.isContentEditable || ['INPUT', 'TEXTAREA', 'SELECT'].includes(target?.tagName)
            if (event.key === 'Escape' && !this.fullscreen) {
                this.close()
            } else if (event.key === ' ' && !typing && target?.tagName !== 'BUTTON') {
                event.preventDefault()
                this.togglePlay()
            } else if ((event.key === 'm' || event.key === 'M') && !typing && !event.ctrlKey && !event.metaKey &&
                       !event.altKey) {
                this.toggleMute()
            } else if ((event.key === 'f' || event.key === 'F') && !typing && !event.ctrlKey && !event.metaKey &&
                       !event.altKey && this.fullscreenSupported) {
                event.preventDefault()
                this.toggleFullscreen()
            } else if (['ArrowLeft', 'ArrowRight'].includes(event.key) && !typing &&
                       this.onArrow(event.key === 'ArrowRight')) {
                event.preventDefault()
            }
        },
        /** Skips in a recording; where there is no seek bar, fast forwards or goes back to normal speed */
        onArrow(right) {
            if (this.state.player.seek) {
                this.skip(right ? SKIP_SEC : -SKIP_SEC)
            } else if (right && this.canSpeedUp) {
                this.fastForward()
            } else if (!right && this.speed > 1) {
                this.setSpeed(1)
            } else {
                return false
            }
            return true
        },
        /** Dragging the title bar moves the player; dragging the corner resizes it */
        startMove(event) {
            if (event.target.closest('button') || this.maximised || this.fullscreen) {
                return
            }
            this.track(event, (dx, dy, g) => ({...g, x: g.x + dx, y: g.y + dy}))
        },
        startResize(event) {
            this.track(event, (dx, dy, g) => ({...g, w: g.w + dx, h: g.h + dy}))
        },
        track(event, change) {
            if (event.button !== undefined && event.button !== 0) {
                return
            }
            event.preventDefault()
            const handle = event.currentTarget
            const start = {px: event.clientX, py: event.clientY, geometry: {...this.geometry}}
            if (event.pointerId !== undefined) {
                handle.setPointerCapture?.(event.pointerId)  // keep following when the pointer leaves the handle
            }
            const move = (e) => {
                const [vw, vh] = viewSize()
                this.geometry = clampGeometry(change(e.clientX - start.px, e.clientY - start.py, start.geometry), vw, vh)
            }
            const end = () => {
                handle.removeEventListener('pointermove', move)
                handle.removeEventListener('pointerup', end)
                handle.removeEventListener('pointercancel', end)
                this.saveGeometry()
            }
            handle.addEventListener('pointermove', move)
            handle.addEventListener('pointerup', end)
            handle.addEventListener('pointercancel', end)
        },
        onViewResize() {
            const [vw, vh] = viewSize()
            this.geometry = clampGeometry(this.geometry, vw, vh)
        },
        saveGeometry() {
            try {
                globalThis.localStorage?.setItem(GEOMETRY_KEY, JSON.stringify({...this.geometry, maximised: this.maximised}))
            } catch (err) {
                console.log('Could not save the player position: ' + err)
            }
        }
    },
    beforeUnmount() {
        this.stopReconnecting()
        clearInterval(this.behindTimer)
        clearTimeout(this.barsTimer)
        clearTimeout(this.dragTimer)
    },
    mounted() {
        this.behindTimer = setInterval(() => this.measureBehind(), 1000)
        if (!document.getElementById(STYLE_ID)) {
            const style = document.createElement('style')
            style.id = STYLE_ID
            style.textContent = STYLE
            document.head.append(style)
        }
        const panel = this.$refs.panel
        const video = this.$refs.video
        this.fullscreenSupported = !!(panel.requestFullscreen || panel.webkitRequestFullscreen || video.webkitEnterFullscreen)
        this.castSupported = !!video.remote
        if (this.castSupported) {
            try {
                video.remote.watchAvailability((available) => { this.castAvailable = available })
                    .catch(() => { this.castAvailable = true })
            } catch (err) {
                console.log('Cannot tell whether a cast device is available: ' + err)
                this.castAvailable = true
            }
        }
        document.addEventListener('fullscreenchange', this.onFullscreenChange)
        globalThis.addEventListener('pagehide', this.onPageHide)
        document.addEventListener('webkitfullscreenchange', this.onFullscreenChange)
        globalThis.addEventListener('resize', this.onViewResize)
    },
    unmounted() {
        document.removeEventListener('fullscreenchange', this.onFullscreenChange)
        document.removeEventListener('webkitfullscreenchange', this.onFullscreenChange)
        globalThis.removeEventListener('resize', this.onViewResize)
        globalThis.removeEventListener('pagehide', this.onPageHide)
    },
    template: `
    <div v-if="state.player.open && state.player.external" class="own-player-panel card shadow-lg" role="dialog"
         aria-labelledby="ownPlayerTitle" @keydown.esc="close()">
      <div class="card-header d-flex align-items-center gap-2 py-2">
        <i class="bi bi-box-arrow-up-right" aria-hidden="true"></i>
        <span id="ownPlayerTitle" class="flex-grow-1 text-truncate fw-semibold">{{ state.player.title }}</span>
        <button type="button" class="btn-close" @click="close()" aria-label="Close" title="Close (Esc)"></button>
      </div>
      <div class="card-body py-2">
        <div class="small mb-1">Playing in your own player.
          <a v-if="state.player.playlist" :href="state.player.playlist">Open it again</a>
          <template v-if="state.player.link"> · <stream-link :url="state.player.link" label="Stream link"></stream-link></template></div>
        <div v-if="state.player.status" class="text-body-secondary small" role="status">{{ state.player.status }}</div>
        <div v-if="state.player.error" class="alert alert-danger py-1 px-2 mt-2 mb-0 small" role="alert">{{ state.player.error }}</div>
        <div v-if="state.player.cleanup" class="form-check mt-2 mb-0">
          <input class="form-check-input" type="checkbox" id="keepOwnRecording" v-model="state.player.keep">
          <label class="form-check-label small" for="keepOwnRecording">Keep this recording</label>
        </div>
      </div>
    </div>
    <div v-show="state.player.open && !state.player.external" ref="panel" class="player-window shadow-lg" data-bs-theme="dark"
         :class="{'player-maximised': maximised, 'player-fullscreen': fullscreen, 'player-bars-hidden': barsHidden}"
         :style="windowStyle" role="dialog" aria-labelledby="playerTitle" tabindex="-1" @keydown="onKey" @pointermove="onPointerMove" @pointerdown="onPointerDown">
      <div class="player-header d-flex align-items-center gap-1 ps-2 pe-1 py-1"
           @pointerdown="startMove" @dblclick="toggleMaximised">
        <span id="playerTitle" class="flex-grow-1 text-truncate fw-semibold">{{ state.player.title }}</span>
        <button v-if="castSupported" type="button" class="btn btn-sm btn-link text-reset" @click="cast()"
                :disabled="!castAvailable" :title="castHint" aria-label="Cast"><i class="bi bi-cast"></i></button>
        <button type="button" class="btn btn-sm btn-link text-reset" @click="toggleMaximised()"
                :aria-label="maximised ? 'Restore' : 'Maximise'" :title="maximised ? 'Restore' : 'Maximise'">
          <i class="bi" :class="maximised ? 'bi-window-stack' : 'bi-window-fullscreen'"></i></button>
        <button v-if="fullscreenSupported" type="button" class="btn btn-sm btn-link text-reset" @click="toggleFullscreen()"
                :aria-label="fullscreen ? 'Leave full screen' : 'Full screen'"
                :title="(fullscreen ? 'Leave full screen' : 'Full screen') + ' (F)'">
          <i class="bi" :class="fullscreen ? 'bi-fullscreen-exit' : 'bi-fullscreen'"></i></button>
        <button type="button" class="btn btn-sm btn-link text-reset" @click="close()" aria-label="Close" title="Close (Esc)">
          <i class="bi bi-x-lg"></i></button>
      </div>
      <div class="player-screen">
        <video ref="video" autoplay playsinline disablepictureinpicture
               @click="onPictureClick()" @dblclick="fullscreenSupported && toggleFullscreen()"
               @play="playing = true" @pause="onPause" @emptied="playing = false" @volumechange="onVolumeChange"
               @waiting="onWaiting" @canplay="waiting = false" @error="onError" @ended="onEnded" @playing="onPlaying" @timeupdate="onTimeUpdate"></video>
        <button v-if="adBreak" type="button" class="btn btn-light player-skip-ad" @click="skipAd()">Skip ad
          <i class="bi bi-skip-forward-fill" aria-hidden="true"></i></button>
        <div v-if="state.player.resume" class="player-resume" role="group" aria-label="Where to play from">
          <button type="button" class="btn btn-light player-resume-on" @click="startAt(state.player.resume)">
            <i class="bi bi-play-fill" aria-hidden="true"></i> Resume from {{ formatTime(state.player.resume) }}</button>
          <button type="button" class="btn btn-outline-light player-from-start" @click="startAt(0)">Start from the beginning</button>
        </div>
        <div v-if="loadingText" class="player-loading" role="status">
          <span class="spinner-border" aria-hidden="true"></span>
          <span class="small">{{ loadingText }}</span>
        </div>
      </div>
      <div class="player-bottom">
        <div class="player-controls d-flex align-items-center gap-2 px-2 pt-2">
          <button type="button" class="btn btn-sm btn-light" @click="togglePlay()" :aria-label="canPause ? 'Pause' : 'Play'"
                  :title="(canPause ? 'Pause' : 'Play') + ' (Space)'">
            <i class="bi" :class="canPause ? 'bi-pause-fill' : 'bi-play-fill'"></i></button>
          <button v-if="canSpeedUp" type="button" class="btn btn-sm text-nowrap player-speed" @click="fastForward()"
                  :class="speed > 1 ? 'btn-light' : 'btn-outline-light'" title="Fast forward: 2, 4 or 8 times the speed (right arrow)"
                  :aria-label="speed > 1 ? 'Fast forward, now ' + speed + ' times the speed' : 'Fast forward'">
            <i class="bi bi-fast-forward-fill" aria-hidden="true"></i><span v-if="speed > 1" class="ms-1">{{ speed }}&times;</span></button>
          <template v-if="state.player.seek">
            <button type="button" class="btn btn-sm btn-outline-light text-nowrap" @click="skip(-skipSec)"
                    :aria-label="'Back ' + skipSec + ' seconds'" :title="'Back ' + skipSec + ' seconds (left arrow)'">&minus;{{ skipSec }} s</button>
            <input type="range" class="form-range flex-grow-1" min="0" :max="state.player.seek.duration" step="1"
                   :value="shownPosition" aria-label="Position in the recording" @pointerdown="startSeekDrag()"
                   @input="dragging = Number($event.target.value)" @change="seek($event.target.value)">
            <button type="button" class="btn btn-sm btn-outline-light text-nowrap" @click="skip(skipSec)"
                    :aria-label="'Forward ' + skipSec + ' seconds'" :title="'Forward ' + skipSec + ' seconds (right arrow)'">+{{ skipSec }} s</button>
            <span class="small text-body-secondary text-nowrap" aria-live="off">{{ formatTime(shownPosition) }} / {{ formatTime(state.player.seek.duration) }}</span>
          </template>
          <span v-else class="flex-grow-1"></span>
          <template v-if="state.player.channel && state.player.src">
            <span v-if="behindText" class="small text-warning text-nowrap player-behind" title="How far behind the broadcast this is">{{ behindText }}<span class="player-behind-words"> behind live</span></span>
            <button v-if="behindText" type="button" class="btn btn-sm btn-outline-light text-nowrap player-go-live" @click="goLive()"
                    title="Skip to what is being broadcast now">Go live<i class="bi bi-skip-end-fill ms-1" aria-hidden="true"></i></button>
            <span v-else class="badge text-bg-danger player-live">Live</span>
          </template>
          <player-record v-if="state.player.open && state.player.channelId" :channel-id="state.player.channelId"></player-record>
          <button type="button" class="btn btn-sm btn-link text-reset" @click="toggleMute()"
                  :aria-label="muted ? 'Unmute' : 'Mute'" :title="(muted ? 'Unmute' : 'Mute') + ' (M)'">
            <i class="bi" :class="muted || volume === 0 ? 'bi-volume-mute-fill' : 'bi-volume-up-fill'"></i></button>
          <input type="range" class="form-range player-volume" min="0" max="1" step="0.05" :value="muted ? 0 : volume"
                 aria-label="Volume" @input="setVolume($event.target.value)">
        </div>
        <div class="px-2 pb-2">
          <div v-if="state.player.status && !loadingText" class="text-body-secondary small mt-2" role="status">{{ state.player.status }}</div>
          <div v-if="state.player.error" class="alert alert-danger py-1 px-2 mt-2 mb-0 small" role="alert">{{ state.player.error }}</div>
          <div v-if="state.player.cleanup" class="form-check mt-2 mb-0">
            <input class="form-check-input" type="checkbox" id="keepRecording" v-model="state.player.keep">
            <label class="form-check-label small" for="keepRecording">Keep this recording</label>
          </div>
        </div>
      </div>
      <div class="player-grip" @pointerdown="startResize" aria-hidden="true"></div>
    </div>
    `
});
