// IPTV on the Setup page as one path of eight steps: Dispatcharr, its channels and their listings, the relay, one
// channel tried on the TV, then the rest. With a source of the user's own (Custom), one step gives it, in place of
// those of Dispatcharr and the relay. Where it has got to is worked out from what is there now.
import dispatcharrSetup from './dispatcharr-setup.js';
import {flowStep} from './flow-step.js';
import iptvSetup from './iptv-setup.js';
import playlistSource from './playlist-source.js';
import {send} from './settings.js';


export default function iptvFlow() {
    return {iptvFlowElement};
}

const iptvFlowElement = {
    components: {FlowStep: flowStep, DispatcharrSetup: dispatcharrSetup().dispatcharrSetupElement,
        IptvSetup: iptvSetup().iptvSetupElement, PlaylistSource: playlistSource().playlistSourceElement},
    // status: what the Setup page's check found
    props: {status: Object, custom: Boolean, usualDispatcharr: String, usualRelay: String, login: Object},
    emits: ['changed'],
    data() {
        return {dispatcharr: {}, relay: {}, noLogin: false, skipListings: false, adding: false, listingsError: '',
            profile: this.status.profile || ''};
    },
    computed: {
        found() {
            return this.status.iptv || {};
        },
        onBox() {
            return Math.max(this.found.on_box || 0, this.relay.added || 0);
        },
        /** Carrying on with video alone: chosen, or the user's own source was given without listings */
        noListings() {
            return !!this.found.no_listings || this.skipListings || this.custom && !!this.relay.ready && !this.relay.guide;
        },
        /** One who has their channels in Dispatcharr already need not log in to it */
        withoutLogin() {
            return this.noLogin || !!this.relay.ready && !this.dispatcharr.connected;
        },
        done() {
            const there = this.onBox > 0;
            const rest = {
                6: there,
                7: this.onBox > 1 || there && !!this.found.confirmed,
                8: this.onBox > 1 && !this.relay.adding,  // still going: not finished yet
            };
            if (this.custom) {
                // nothing is done until the source is given, whatever is on the box already
                const read = !!this.relay.ready;
                const listed = !!this.found.listings || this.noListings;
                return {3: read, 4: read && listed, 5: read, 6: read && rest[6], 7: read && rest[7], 8: read && rest[8]};
            }
            const channels = this.dispatcharr.channels > 0 && !this.dispatcharr.pending || this.withoutLogin || there;
            return {
                1: !!this.dispatcharr.connected || this.withoutLogin || there,
                2: channels || !!this.dispatcharr.found,
                3: channels,
                4: !!this.found.listings || this.noListings,
                5: !!this.relay.ready,
                ...rest,
            };
        },
        /** The step to do now: 9 when there is none */
        current() {
            const next = [1, 2, 3, 4, 5, 6, 7, 8].find((number) => !this.done[number] &&
                // the listings wait for Dispatcharr's address, which the relay's step gives if no login did
                !(number === 4 && !this.custom && !this.status.dispatcharr_url) &&
                !(this.custom && (number < 3 || number === 5)));
            return next || 9;
        },
        /** Their listings are added as soon as there are channels, and Dispatcharr's address is known */
        wanted() {
            // with a source of the user's own, the server adds them as it is saved
            return !this.custom && this.done[3] && !this.done[4] && this.status.dispatcharr_url || '';
        },
    },
    watch: {
        // another source: what was said of the last one's listings does not go for it
        'status.dispatcharr_url'() {
            this.skipListings = false;
        },
        'status.profile'() {
            this.skipListings = false;
        },
        wanted: {
            immediate: true,
            handler(address) {
                if (address && !this.listingsError) {
                    return this.addListings();
                }
                return null;
            },
        },
    },
    methods: {
        /** Kept on the server, so that it holds after the page is opened again */
        async choose(choices) {
            try {
                const {ok} = await send('setup/choices', choices);
                if (ok) {
                    this.$emit('changed');
                }
            } catch (err) {
                console.log(err);
            }
        },
        withoutListings() {
            this.skipListings = true;
            return this.choose({iptv_no_listings: true});
        },
        saveProfile() {
            this.listingsError = '';
            return this.choose({profile: this.profile.trim()});
        },
        /** A source of the user's own was read: its channels are to be listed afresh */
        sourceSaved() {
            this.skipListings = false;
            this.$refs.setup.refresh();
            this.$emit('changed');
        },
        async addListings() {
            const address = this.status.dispatcharr_url;
            if (this.adding || this.custom || !address || !this.done[3]) {
                return;
            }
            this.adding = true;
            this.listingsError = '';
            try {
                const profile = this.status.profile ? '/' + encodeURIComponent(this.status.profile) : '';
                const url = address + '/output/epg' + profile + '?tvg_id_source=tvg_id';
                const {ok, answer} = await send('settings/guide', {action: 'iptv', url});
                if (ok) {
                    this.skipListings = false;
                    this.$emit('changed');
                } else {
                    this.listingsError = answer.error || 'The listings were not added';
                }
            } catch (err) {
                console.log(err);
                this.listingsError = 'The server could not be reached';
            } finally {
                this.adding = false;
            }
        },
        async confirm() {
            try {
                const {ok} = await send('setup/choices', {iptv_confirmed: true});
                if (ok) {
                    this.$emit('changed');
                }
            } catch (err) {
                console.log(err);
            }
        },
    },
    template: `
    <div id="iptvFlow">
      <PlaylistSource v-if="custom" :relay-url="status.relay_url" :usual="usualRelay" :current="current" :done="done[3]"
                      :saved="relay" @saved="sourceSaved" />
      <DispatcharrSetup v-else :address="status.dispatcharr_url" :usual="usualDispatcharr" :current="current" :done="done"
                        @flags="dispatcharr = $event" @nologin="noLogin = true" @changed="$emit('changed')" />
      <FlowStep :number="4" :label="custom ? 2 : 4" title="Their listings in the TV guide" :done="done[4]" :current="current">
        <p class="small mb-1" v-if="found.listings">Added: the TV guide has the listings of your IPTV channels.</p>
        <p class="small mb-1" v-else-if="adding" role="status"><span class="spinner-border spinner-border-sm me-1"></span>Adding their listings to the TV guide</p>
        <p class="small mb-1" v-else-if="noListings" id="videoOnly">Video only: these channels show no programmes.
          {{ custom ? 'To add them later, give their address in step 1.' : 'They can be added at any time.' }}</p>
        <p class="small mb-1" v-else-if="custom">The TV guide does not have them yet, or has another source's. Read the channels
          again in step 1.</p>
        <button type="button" class="btn btn-link btn-sm ps-0" id="skipOwnListings" v-if="custom && !found.listings && !noListings"
                @click="withoutListings">Carry on without them</button>
        <template v-if="!custom && !adding">
          <div v-if="listingsError" class="alert alert-danger py-2" id="listingsError" role="alert">{{ listingsError }}</div>
          <template v-if="!found.listings">
            <button type="button" class="btn btn-primary btn-sm" id="addListings" :disabled="!status.dispatcharr_url || !done[3]"
                    @click="addListings">Add their listings</button>
            <button type="button" class="btn btn-link btn-sm" id="skipListings" v-if="!noListings" @click="withoutListings">Carry on without them</button>
          </template>
          <form class="input-group input-group-sm mt-2" id="profileForm" @submit.prevent="saveProfile">
            <input class="form-control" id="profile" v-model="profile" autocomplete="off" aria-label="Channel profile"
                   placeholder="Only one channel profile? Its name, such as My TV">
            <button type="submit" class="btn btn-outline-secondary" :disabled="profile.trim() === (status.profile || '')">Use it</button>
          </form>
          <div class="form-text">Leave empty for all your channels. Dispatcharr matches capitals exactly.</div>
        </template>
      </FlowStep>
      <IptvSetup ref="setup" :custom="custom" :dispatcharr-url="status.dispatcharr_url" :relay-url="status.relay_url" :usual="usualRelay"
                 :current="current" :done="done" :confirmed="!!found.confirmed" :no-listings="noListings"
                 :profile="custom ? '' : status.profile" :login="login"
                 @flags="relay = $event" @confirm="confirm" @changed="$emit('changed')" />
      <div v-if="current > 8" class="alert alert-success py-2 mt-2 mb-0" id="iptvDone">Your IPTV channels are on your box. To add
        more, go to step {{ custom ? 3 : 6 }} and press Show channels.</div>
    </div>
    `
};
