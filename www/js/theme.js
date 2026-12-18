// Light or dark: follows the system unless the user picked one. Loaded before the styles, so the page never flashes.
(function () {
    const KEY = 'fetchtvweb.theme';
    const media = globalThis.matchMedia?.('(prefers-color-scheme: dark)');

    function chosen() {
        try {
            return globalThis.localStorage?.getItem(KEY) || '';
        } catch (err) {
            console.log('Cannot read the theme setting: ' + err);
            return '';
        }
    }

    function apply() {
        const theme = chosen() || (media?.matches ? 'dark' : 'light');
        document.documentElement.dataset.bsTheme = theme;
        return theme;
    }

    apply();
    media?.addEventListener?.('change', apply);

    document.addEventListener('DOMContentLoaded', () => {
        document.getElementById('themeToggle')?.addEventListener('click', () => {
            const next = document.documentElement.dataset.bsTheme === 'dark' ? 'light' : 'dark';
            try {
                globalThis.localStorage?.setItem(KEY, next);
            } catch (err) {
                console.log('Cannot save the theme setting: ' + err);
            }
            apply();
        });
    });
})();
