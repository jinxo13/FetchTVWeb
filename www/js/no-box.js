// What the first page shows while no box is connected: a welcome when none is set up yet, else what went wrong.
const WAIT_MS = 3000;

function element(tag, className, text = '') {
    const made = document.createElement(tag);
    made.className = className;
    made.textContent = text;
    return made;
}

function settingsLink(className, text, page = 'settings.html') {
    const link = element('a', className, text);
    link.href = page;
    return link;
}

function welcome(panel) {
    panel.className = 'card card-body shadow-sm mx-auto text-center py-5';
    panel.style.maxWidth = '34rem';
    panel.append(element('h1', 'h4', 'Welcome to FetchTV Web'),
        element('p', 'mb-4', 'Connect your box to see the TV guide, book recordings and watch. You need the activation ' +
            'code and PIN of your Fetch box, or the Tvheadend login of your Phoenix box.'),
        settingsLink('btn btn-primary align-self-center', 'Connect my box', 'setup.html'));
}

/** Fills `panel` from what /health answered */
export default function noBox(panel, status, reload = () => globalThis.location.reload()) {
    panel.replaceChildren();
    if (status.error === 'MISSING_CONFIGURATION') {
        welcome(panel);
        return;
    }
    panel.className = 'alert alert-warning';
    panel.setAttribute('role', 'alert');
    if (status.error === 'SWITCHING') {
        setTimeout(reload, WAIT_MS);
        panel.append('The box is being changed. This page opens by itself when it is ready, or see the ',
            settingsLink('alert-link', 'settings'), '.');
        return;
    }
    panel.append((status.message || 'The box is not available (' + status.error + ')') + '. ',
        settingsLink('alert-link', 'Open Settings'));
}
