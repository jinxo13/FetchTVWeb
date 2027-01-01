// IPTV on the Setup page as one path of eight steps: Dispatcharr, its channels and their listings, the relay, one
// channel tried on the TV, then the rest. With a source of the user's own (Custom), one step gives it, in place of
// those of Dispatcharr and the relay. Where it has got to is worked out from what is there now.
import dispatcharrSetup from './dispatcharr-setup.js';
import {flowStep} from './flow-step.js';
import iptvSetup from './iptv-setup.js';
import playlistSource from './playlist-source.js';
import {send} from './settings.js';

const LISTINGS_PATH = '/output/epg?tvg_id_source=tvg_id';

export default function iptvFlow() {
    return {iptvFlowElement};
}

const iptvFlowElement = {
    components: {FlowStep: flowStep, DispatcharrSetup: dispatcharrSetup().dispatcharrSetupElement,
        IptvSetup: iptvSetup().iptvSetupElement, PlaylistSource: playlistSource().playlistSourceElement},
    // status: what the Setup page's check found
    props: {status: Object, custom: Boolean, usualDispatcharr: String, usualRelay: String},
    emits: ['changed'],
    data() {
        return {dispatcharr: {}, relay: {}, noLogin: false, skipListings: false, adding: false, listingsError: ''};
    },
    computed: {
        found() {
            return this.status.iptv || {};
        },
        onBox() {
            return Math.max(this.found.on_box || 0, this.relay.added || 0);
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
                const listed = !!this.found.listings || this.skipListings || !this.relay.guide;
                return {3: read, 4: read && listed, 5: read, 6: read && rest[6], 7: read && rest[7], 8: read && rest[8]};
            }
            const channels = this.dispatcharr.channels > 0 && !this.dispatcharr.pending || this.withoutLogin || there;
            return {
                1: !!this.dispatcharr.connected || this.withoutLogin || there,
                2: channels || !!this.dispatcharr.found,
                3: channels,
                4: !!this.found.listings || this.skipListings,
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
        /** A source of the user's own was read: its channels are to be listed afresh */
        sourceSaved() {
            this.$refs.setup.refresh();
            this.$emit('changed');
        },
        async addListings() {
            if (this.adding || !this.wanted) {
                return;
            }
            this.adding = true;
            this.listingsError = '';
            try {
                const {ok, answer} = await send('settings/guide', {action: 'iptv', url: this.wanted + LISTINGS_PATH});
                if (ok) {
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
        <p class="small mb-1" v-if="custom && !found.listings">{{ relay.guide ? 'They are not in the TV guide yet. Read the channels again in step 1.' :
          'You gave no listings, so these channels show no programmes. Add an address in step 1 if you have one.' }}</p>
        <button type="button" class="btn btn-link btn-sm ps-0" id="skipOwnListings" v-if="custom && !found.listings && relay.guide && !skipListings"
                @click="skipListings = true">Carry on without them</button>
        <p class="small mb-1" v-else-if="found.listings">Added: the TV guide has the listings of your IPTV channels.</p>
        <p class="small mb-1" v-else-if="adding" role="status"><span class="spinner-border spinner-border-sm me-1"></span>Adding their listings to the TV guide</p>
        <template v-else-if="!custom">
          <div v-if="listingsError" class="alert alert-danger py-2" id="listingsError" role="alert">{{ listingsError }}</div>
          <button type="button" class="btn btn-primary btn-sm" id="addListings" :disabled="!wanted" @click="addListings">Add their listings</button>
          <button type="button" class="btn btn-link btn-sm" id="skipListings" @click="skipListings = true">Carry on without them</button>
        </template>
      </FlowStep>
      <IptvSetup ref="setup" :custom="custom" :dispatcharr-url="status.dispatcharr_url" :relay-url="status.relay_url" :usual="usualRelay"
                 :current="current" :done="done" :confirmed="!!found.confirmed"
                 @flags="relay = $event" @confirm="confirm" @changed="$emit('changed')" />
      <div v-if="current > 8" class="alert alert-success py-2 mt-2 mb-0" id="iptvDone">Your IPTV channels are on your box. To add
        more, go to step {{ custom ? 3 : 6 }} and press Show channels.</div>
    </div>
    `
};
