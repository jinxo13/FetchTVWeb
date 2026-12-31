import myStore from "./store.js";
import myModalPrompt from "./components/modal-prompt.js";
import myActiveRecordingsElement from "./components/active-recordings-card.js";
import mySeriesRecordingsElement from "./components/series-recordings-card.js";
import myUtils from "./utils.js";
import myFetchBox from "./components/box-card.js";
import myFetchRecordings from "./components/recordings-card.js";
import myTvGuideElement from "./components/tvguide-grid.js";
import mySearchGuideElement from "./components/search-guide-card.js";
import myProgramRecord from "./components/program-record-card.js";
import myPlayer from "./components/player-window.js";
import myToastHost from "./components/toast-host.js";
import myChannels from "./components/channels-card.js";
import myOwnPlayerToggle from "./own-player-toggle.js";
import myMessageFeed from "./message-feed.js";
const messageFeed = myMessageFeed();

let utils = myUtils()
const boxElement = myFetchBox().boxElement
const recordingsElement = myFetchRecordings().recordingsElement
const activeRecordingsElement = myActiveRecordingsElement().recordingsElement;
const seriesRecordingsElement = mySeriesRecordingsElement().seriesElement;
const tvGuideElement = myTvGuideElement().guideElement;
const searchGuideElement = mySearchGuideElement().searchGuideElement;
const programRecordElement = myProgramRecord().programRecordElement;
const playerElement = myPlayer().playerElement;
const toastElement = myToastHost().toastElement;
const channelsElement = myChannels().channelsElement;

const { createApp } = Vue;
const SPACE_MSEC = 30000;

    const store = myStore();
    const state = store.state;
    const prompt = myModalPrompt();

    const feed = messageFeed.createFeed({
        request: utils.request,
        processMessage: (msg) => messageFeed.handleMessage(msg, {store, setData: set_data, reloadAll}),
        reload: reloadAll,
    });
    function startListener() {
      feed.poll();
      setInterval(feed.poll, 1000);
      setInterval(refreshSpace, SPACE_MSEC);
      document.addEventListener('visibilitychange', () => {
        if (document.visibilityState === 'visible') {
          feed.refresh();
          feed.poll();
        }
      });
    }

    // The space left changes as a box records, with no message to say so
    function refreshSpace() {
        if (document.visibilityState !== 'visible') {
            return;
        }
        utils.request('boxes', {})
        .then(response => response.ok ? response.json() : {})
        .then(store.setSpace)
        .catch(err => console.log(err));
    }

    // Everything the page shows, as when it opened
    function reloadAll() {
        set_data('boxes');
        set_data('channels');
        // the day the guide is showing, not always today
        set_data('epg', {'for_date': state.epgForDate});
    }

    function set_data(path, params={}) {
        utils.request(path, params)
        .then(response => {
            if (!response.ok) {
                // keep what is shown: a failed refresh (the server restarting, say) must not empty the page
                throw new Error(path + ' did not load: ' + response.status)
            }
            return response.json()
        })
        .then(response => {
            const box = store.getBox(params.box_id)
            switch (path) {
              case 'epg':
                store.state.epg = response
                set_data('epg_regions', {})
                break;
              case 'boxes':
                for (let key in response) {
                    store.setBox(key, response[key])
                    set_data('current_program', {'box_id': key})
                    set_data('dvb_channels', {'box_id': key})
                }
                set_data('active_recordings', {});
                set_data('series_recordings', {});
                set_data('recordings', {});
                break;
              case 'dvb_channels':
                box.channels = response;
                break;
              case 'current_program':
                box.current_program = response;
                break;
              case 'active_recordings':
                state.activeRecordings = response; break;
              case 'series_recordings':
                state.seriesRecordings = response; break;
              case 'recordings':
                state.recordings = response || [];
                state.recordingsLoaded = true;
                break;
              case 'channels':
                state.bestChannels = response || null; break;
              case 'epg_regions':
                state.epgRegions = response; break;
              case 'artwork_status':
                state.artworkEnabled = !!response?.enabled; break;
            }
        }
        )
        .catch(err => {
            console.log(err);
        })
    }

  const fetchTvApp = createApp({
    setup() {
        return {'state': state}
    },
    data() {
      return {
        // set once no box has appeared for a while: it may have been upgraded to Phoenix
        slow: false,
      }
    },
    computed: {
        allChannels() {
            let result = {}
            for (let key in state.boxes) {
                let channels = store.getBox(key).channels
                for (let channel in channels) {
                    let item = channels[channel]
                    result[item.epg_id] = item
                }
            }
            return result
        }
    },
    components: {
        'box-card': boxElement,
        'recordings-card': recordingsElement,
        'active-recordings-card': activeRecordingsElement,
        'series-recordings-card': seriesRecordingsElement,
        'modal-prompt': prompt.promptElement,
        'program-record-card': programRecordElement,
        'player-window': playerElement,
        'tv-guide-grid': tvGuideElement,
        'search-guide-card': searchGuideElement,
        'toast-host': toastElement,
        'channels-card': channelsElement
    },
    mounted() {
        setTimeout(() => { this.slow = true }, 20000);
        set_data('boxes');
        set_data('epg');
        set_data('channels');
        set_data('artwork_status');
        rememberTab();
    },
    template: `

    <modal-prompt/>
    <program-record-card/>
    <player-window/>
    <toast-host/>

    <div class="tab-content" id="myTabContent">

      <div v-if="Object.values(state.boxes).length == 0" class="text-body-secondary py-4" role="status">
        <span class="spinner-border spinner-border-sm me-2" aria-hidden="true"></span>Looking for FetchTV boxes…
        <div v-if="slow" class="mt-2">Upgraded the box to Phoenix? <a href="settings.html">Connect to it in Settings</a>.</div>
      </div>

      <div class="tab-pane fade show active" id="boxes" role="tabpanel" aria-labelledby="boxes-tab">
        <div class="row g-3">
          <div class="col-lg-5">
            <box-card v-if="state.boxes" v-for="box in Object.values(state.boxes)" :key="box.terminal_id" :box="box"/>
          </div>
          <div class="col-lg-7">
            <active-recordings-card :recordings="state.activeRecordings" title="Coming up" :limit="6" link-to-scheduled/>
          </div>
        </div>
      </div>

      <div class="tab-pane fade" id="guide" role="tabpanel" aria-labelledby="guide-tab">
          <tv-guide-grid :channels="allChannels"/>
      </div>

      <div class="tab-pane fade" id="search" role="tabpanel" aria-labelledby="search-guide-tab">
          <search-guide-card/>
      </div>

      <div class="tab-pane fade" id="stored" role="tabpanel" aria-labelledby="stored-tab">
         <recordings-card/>
      </div>

      <div class="tab-pane fade" id="scheduled" role="tabpanel" aria-labelledby="scheduled-tab">
        <div class="row g-3">
          <div class="col-lg-7">
            <active-recordings-card :recordings="state.activeRecordings" title="Scheduled recordings"/>
          </div>
          <div class="col-lg-5">
            <series-recordings-card :series="state.seriesRecordings"/>
          </div>
        </div>
      </div>

      <div class="tab-pane fade" id="channels" role="tabpanel" aria-labelledby="channels-tab">
        <channels-card/>
      </div>

    </div>
    `
  })

  // The open tab is kept in the address (#guide), so a reload, or the back button, comes back to it
  function rememberTab() {
    const show = (hash) => {
      const button = document.querySelector('[data-bs-toggle="tab"][data-bs-target="' + hash + '"]')
      if (button) {
        bootstrap.Tab.getOrCreateInstance(button).show()
      }
    }
    if (location.hash) {
      show(location.hash)
    }
    document.querySelectorAll('[data-bs-toggle="tab"]').forEach((button) => {
      button.addEventListener('shown.bs.tab', () => {
        const hash = button.dataset.bsTarget
        if (location.hash !== hash) {
          history.pushState(null, '', hash)
        }
        document.dispatchEvent(new CustomEvent('fetchtv:tab', {detail: hash}))
      })
    })
    globalThis.addEventListener('popstate', () => show(location.hash || '#boxes'))
  }

  startListener();  // first, so it knows where the messages are before the page loads its data
  fetchTvApp.mount('#fetch-boxes')
  myOwnPlayerToggle().bind(document.getElementById('ownPlayerToggle'))
