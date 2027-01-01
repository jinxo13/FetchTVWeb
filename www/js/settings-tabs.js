// The Settings page's tabs: the box, then pictures and the TV guide. Both stay loaded, so that one hears of a change made
// on the other, and what was typed is kept.
import guideSource from './guide-source.js';
import settings from './settings.js';

const TABS = [{id: 'box', label: 'Box'}, {id: 'guide', label: 'Pictures and TV guide'}];

export default function settingsTabs() {
    return {settingsTabsElement};
}

const settingsTabsElement = {
    components: {BoxForm: settings().settingsElement, GuideForm: guideSource().guideSourceElement},
    data() {
        return {tab: TABS.some(({id}) => '#' + id === globalThis.location.hash) ? globalThis.location.hash.slice(1) : 'box',
            TABS};
    },
    methods: {
        show(tab) {
            this.tab = tab;
            globalThis.history.replaceState(null, '', '#' + tab);  // a reload keeps the tab
        },
    },
    template: `
    <div>
      <ul class="nav nav-tabs mb-3">
        <li class="nav-item" v-for="item in TABS" :key="item.id">
          <button type="button" class="nav-link" :id="'tab-' + item.id" :class="{active: tab === item.id}"
                  :aria-current="tab === item.id ? 'page' : null" @click="show(item.id)">{{ item.label }}</button>
        </li>
        <li class="nav-item ms-auto"><a class="nav-link" href="setup.html" id="checkSetup">Check my setup</a></li>
      </ul>
      <div v-show="tab === 'box'" id="panel-box"><BoxForm /></div>
      <div v-show="tab === 'guide'" id="panel-guide"><GuideForm explain-missing /></div>
    </div>
    `
};
