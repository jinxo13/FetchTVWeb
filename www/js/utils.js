import {toRequest} from "./api.js";

export default function utils() {
    return {
        getTime,
        getDateTime,
        getDate,
        getDay,
        request,
        getFileSize,
        displayData,
        escapeHtml,
        sleep,
        episodeLabel,
        episodeAsked,
        durationLabel,
        dayLabel,
        timeRange,
        programKind,
        PROGRAM_KINDS
    };
}

const weekday = ["Sunday","Monday","Tuesday","Wednesday","Thursday","Friday","Saturday"];

function sleep (time) {
  return new Promise((resolve) => setTimeout(resolve, time));
}

function displayData(data) {
  // Browsers block navigating to data: URLs, so show the JSON from a blob instead
  const blob = new Blob([JSON.stringify(data, null, 2)], {type: 'application/json'});
  window.open(URL.createObjectURL(blob));
}

// Text from the guide or the box (programme and recording names) must never be treated as HTML
function escapeHtml(text) {
  return String(text ?? '').replaceAll(/[&<>"']/g, (c) => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
}

function getFileSize(size) {
    if (!size || size < 1) {
        return '0 B';
    }
    let i = Math.floor(Math.log(size) / Math.log(1024));
    i = Math.min(i, 4);
    return (size / Math.pow(1024, i)).toFixed(2) * 1 + ' ' + ['B', 'kB', 'MB', 'GB', 'TB'][i];
}

// Locale aware, without splitting a formatted string (that only worked for some locales)
function getTime(time_msec) {
    return new Date(time_msec).toLocaleTimeString([], {hour: 'numeric', minute: '2-digit'})
}

function getDateTime(time_msec) {
    return getDate(time_msec) + ' ' + getTime(time_msec)
}

function getDate(time_msec) {
    return new Date(time_msec).toLocaleDateString()
}

function getDay(time_msec) {
    return weekday[new Date(time_msec).getDay()];
}

/**
 * What the server is told to find an episode by: its season and episode numbers, title (subtitle) and description,
 * those it has. null when there is nothing to go on.
 */
function episodeAsked({season, episode, subtitle, description} = {}) {
    const asked = {
        ...(season > 0 && episode > 0 ? {season, episode} : {}),
        ...(subtitle ? {subtitle} : {}),
        ...(description ? {description: String(description).slice(0, 600)} : {})
    }
    return Object.keys(asked).length ? asked : null
}

/** "S2 E3 · The pilot", "S2 · Special", "The pilot" or "" */
function episodeLabel(season, episode, title) {
    let label = ''
    if (episode) {
        label = 'S' + (season || '?') + ' E' + episode
    } else if (season) {
        label = 'S' + season
    }
    if (title) {
        label += (label ? ' · ' : '') + title
    }
    return label
}

/** 5400000 -> "1 h 30 min", 1800000 -> "30 min" */
function durationLabel(msec) {
    const minutes = Math.round((Number(msec) || 0) / 60000)
    if (minutes < 1) {
        return '< 1 min'
    }
    const h = Math.floor(minutes / 60), m = minutes % 60
    return (h ? h + ' h' : '') + (h && m ? ' ' : '') + (m ? m + ' min' : '')
}

/** "Today", "Tomorrow", "Yesterday", or "Wed 20 Dec" (with the year when it is not this year) */
function dayLabel(msec, now = Date.now()) {
    const day = new Date(msec)
    const start = (d) => new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime()
    const days = Math.round((start(day) - start(new Date(now))) / 86400000)
    const names = {'-1': 'Yesterday', '0': 'Today', '1': 'Tomorrow'}
    if (names[days]) {
        return names[days]
    }
    const options = {weekday: 'short', day: 'numeric', month: 'short'}
    if (day.getFullYear() !== new Date(now).getFullYear()) {
        options.year = 'numeric'
    }
    return day.toLocaleDateString([], options)
}

// The guide has no type of programme, and no movie genre (movies come as Comedy, Drama, Action & Adventure...).
// A long programme without a season, episode or episode title, outside the factual genres, is probably a movie.
const MOVIE_MINUTES = 75
const NOT_MOVIES = new Set(['news', 'special interest', 'music'])
const PROGRAM_KINDS = [['movie', 'Movies'], ['series', 'Series'], ['news', 'News'], ['sport', 'Sport'], ['other', 'Other']]

/** A guide programme's type, worked out from its details: movie, series, news, sport or other */
function programKind(program) {
    const genre = String(program?.genre || '').trim().toLowerCase()
    if (genre === 'news') {
        return 'news'
    }
    if (genre.startsWith('sport')) {
        return 'sport'
    }
    if (program.series_no || program.episode_no || program.episode_title) {
        return 'series'
    }
    if (!NOT_MOVIES.has(genre) && program.end - program.start >= MOVIE_MINUTES * 60000) {
        return 'movie'
    }
    return 'other'
}

/** "8:30 pm – 9:30 pm" */
function timeRange(start, end) {
    return getTime(start) + ' – ' + getTime(end)
}

/** Asks the server for `path`, or for one of the changes in api.js. `more` is added to fetch's options. */
function request(path, params, more = {}) {
    const {url, options} = toRequest(path, params)
    return fetch(url, {...options, ...more})
    .then(response => {
        if (response.status === 401) {
            // The login has expired (or the server restarted): log in again
            globalThis.location.href = 'login';
        } else if (!response.ok) {
            console.log("Server returned " + response.status + " : " + response.statusText);
        }
        return response;
    })
}

/** Copies what a textarea holds: false when it could only be selected, as the clipboard needs https (or localhost) */
export async function copyFrom(box) {
    box.select();
    try {
        await navigator.clipboard.writeText(box.value);
        return true;
    } catch (err) {
        console.log('Could not copy: ' + err);
        return false;
    }
}
