// What the page can ask the server to change: the method and address of each. The parts in braces are taken from the
// parameters. What is left of them is sent as JSON, or in the address of a DELETE. Reads are plain GETs.
export const ACTIONS = {
    send_remote_key: ['POST', 'boxes/{terminal_id}/keys'],
    set_standby: ['PUT', 'boxes/{terminal_id}/standby'],
    change_channel: ['PUT', 'boxes/{terminal_id}/channel'],
    record_program: ['POST', 'bookings'],
    cancel_recording: ['DELETE', 'boxes/{terminal_id}/bookings/{program_id}'],
    record_series: ['POST', 'series'],
    cancel_series: ['DELETE', 'boxes/{terminal_id}/series'],
    delete_recording: ['DELETE', 'boxes/{terminal_id}/recordings/{recording_id}'],
    delete_recordings: ['DELETE', 'boxes/{terminal_id}/recordings'],
    unlist_played: ['DELETE', 'boxes/{terminal_id}/recordings/{recording_id}/played'],
    save_position: ['PUT', 'boxes/{terminal_id}/recordings/{recording_id}/position'],
    set_favourite: ['PUT', 'channels/{epg_id}/favourite'],
    set_channel_region: ['PUT', 'channels/region'],
    start_channel_scan: ['POST', 'channel_scan'],
    stop_channel_scan: ['DELETE', 'channel_scan'],
    forget_channel_scan: ['DELETE', 'channel_scan/results'],
    set_artwork_match: ['PUT', 'artwork_match'],
};

const withQuery = (address, params) => {
    const query = String(new URLSearchParams(params));
    return query ? address + '?' + query : address;
};

/** The address and fetch options for one of ACTIONS, or for reading `name` when it is not one */
export function toRequest(name, params = {}) {
    if (!Object.hasOwn(ACTIONS, name)) {
        return {url: name + '?' + new URLSearchParams(params), options: {method: 'GET', headers: {}}};
    }
    const [method, template] = ACTIONS[name];
    const rest = {...params};
    const address = template.replaceAll(/{(\w+)}/g, (_, key) => {
        delete rest[key];
        return encodeURIComponent(params[key]);
    });
    if (method === 'DELETE') {
        return {url: withQuery(address, rest), options: {method}};
    }
    return {url: address, options: {method, headers: {'Content-Type': 'application/json'}, body: JSON.stringify(rest)}};
}
