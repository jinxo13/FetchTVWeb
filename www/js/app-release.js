export default function appRelease() {
    return {check, show};
}

/** Asks the server whether a newer release of the app is out, and shows the answer after `element` */
async function check(element) {
    try {
        const response = await fetch('app_release')
        show(element, response.ok ? await response.json() : null)
    } catch (err) {
        console.log('Could not check for a newer release: ' + err)
    }
}

/** Puts a badge after `element`: up to date, or a link to the newer release. Nothing while that is not known. */
function show(element, release) {
    if (!release?.latest) {
        return
    }
    const badge = document.createElement(release.update ? 'a' : 'span')
    badge.id = 'appRelease'
    badge.className = 'badge rounded-pill flex-shrink-0 me-2 '
    if (release.update) {
        badge.className += 'text-bg-warning text-decoration-none'
        badge.href = release.url
        badge.target = '_blank'
        badge.rel = 'noopener noreferrer'
        badge.title = 'FetchTVWeb ' + release.latest
        badge.setAttribute('aria-label', 'Update available: ' + badge.title)
        const icon = document.createElement('i')
        icon.className = 'bi bi-arrow-up-circle'
        icon.setAttribute('aria-hidden', 'true')
        const words = document.createElement('span')
        words.className = 'd-none d-xl-inline ms-1'  // the icon alone where the tabs need the room
        words.textContent = 'Update available'
        badge.append(icon, words)
    } else {
        badge.className += 'text-bg-success d-none d-xl-inline'
        badge.title = 'FetchTVWeb is up to date'
        badge.textContent = 'Up to date'
    }
    element.after(badge)
}
