// The button in the top bar that chooses where videos play: in the page's player, or in the computer's own player
// (VLC, Media Player...). The choice is kept in the browser (store.js).
import myStore from "./store.js";

const store = myStore();
const { watchEffect } = Vue;

export default function ownPlayerToggle() {
    return {bind};
}

const ON = 'Videos open in your own player (VLC, Media Player…). Click to play them on this page instead.';
const OFF = 'Videos play on this page. Click to open them in your own player (VLC, Media Player…) instead.';

/** Makes `button` switch the setting, and show it (pressed, and its tooltip) */
function bind(button) {
    if (!button) {
        return;
    }
    button.addEventListener('click', () => store.setOwnPlayer(!store.state.ownPlayer));
    watchEffect(() => {
        const on = store.state.ownPlayer;
        button.setAttribute('aria-pressed', String(on));
        button.title = on ? ON : OFF;
        button.classList.toggle('active', on);
        button.classList.toggle('text-primary', on);
    });
}
