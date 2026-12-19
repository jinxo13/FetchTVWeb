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

    const store = myStore();
    const state = store.state;
    const prompt = myModalPrompt();

    let lastMessageTime = 0;
    function startListener() {
      setInterval(function() {
        let params = {
            'time': lastMessageTime
        }
        utils.request('messages', params)
        .then(response => {
            if(response.ok){
                return response.json()
            }
        })
        .then(response => {
          //if just starting up skip the cached messages
          /*
          if (lastMessageTime === 0 && response.length > 0) {
            lastMessageTime = Math.round(response[response.length-1].time)
            return
          }
          */
          for (let key in response) {
            processMessage(response[key])
          }
        })
        .catch(err => {
            // The server is unreachable for the moment, try again on the next tick
            console.log(err);
        })
      }, 1000);
    }

    function processMessage(msg) {
        lastMessageTime = Math.round(msg.time);
        let message = msg.message;
        if (msg.group == 'BOX') {
          set_data('boxes');
          set_data('channels');
          // the day the guide is showing, not always today
          set_data('epg', {'for_date': state.epgForDate});
          return;
        }
        let box =  store.getBox(msg.terminal_id)
        if (!box) {
            return;
        }
        box.lastReceived = new Date();
        switch(msg.group) {
            case 'STATE':
                box.state = message;
                set_data('current_program', {'box_id': box.terminal_id});
                break;
            case 'FUTURE_RECORDINGS':
                state.activeRecordings = message;
                break;
            case 'SERIES':
                set_data('series_recordings')
                break;
            case 'RECORDINGS':
            case 'RECORDING':
                // Update or add value
                let messages = {}
                messages[message.id] = message
                if (msg.command == 'RECORDINGS_DELETE') {
                    for (let key in message) {
                        message[key].pending_delete = true
                        messages[message[key].id] = message[key]
                    }
                }
                let updated = false;
                for (let key in state.recordings) {
                    let recording = state.recordings[key]
                    if (recording.id in messages) {
                        if (messages[recording.id].size) {
                          state.recordings[key] = messages[recording.id]
                        }
                        updated = true;
                        break;
                    }
                }
                if (!updated) {
                    state.recordings.push(message);
                }
                set_data('active_recordings')
                break;
        }
    }

    function set_data(path, params={}) {
        utils.request(path, params)
        .then(response => {
            if(response.ok){
                return response.json()
            }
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
        set_data('boxes');
        set_data('epg');
        set_data('channels');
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

  fetchTvApp.mount('#fetch-boxes')
  myOwnPlayerToggle().bind(document.getElementById('ownPlayerToggle'))

  startListener();
