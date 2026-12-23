// Cancelling a booked programme or series after asking, shared by the search results and the programme dialog.
import myBooking from "./booking.js";
import myUtils from "./utils.js";
import myModalPrompt from "./components/modal-prompt.js";

const booking = myBooking();
const utils = myUtils();
const prompt = myModalPrompt();

export default function programmeActions() {
    return {cancelRecording, cancelSeries, timeDetails};
}

/** "Today, 8:30 pm – 9:30 pm · 1 h" */
function timeDetails(program) {
    return utils.dayLabel(program.start) + ', ' + utils.timeRange(program.start, program.end) + ' · ' +
        utils.durationLabel(program.end - program.start)
}

/** Cancels a booked programme (booked: from booking.status) once the user agrees */
async function cancelRecording(program, booked) {
    const yes = await prompt.confirmAction({title: 'Cancel this recording?',
        text: '<b>' + utils.escapeHtml(program.title) + '</b><br>' + utils.escapeHtml(timeDetails(program)),
        confirm: 'Cancel recording'})
    if (yes) {
        return booking.cancelProgram(program, {terminalId: booked.terminalId, programId: booked.programId})
    }
    return false
}

/** Stops recording a programme's series once the user agrees; recordings already made are kept */
async function cancelSeries(program, booked) {
    const yes = await prompt.confirmAction({title: 'Stop recording this series?',
        text: 'Future episodes of <b>' + utils.escapeHtml(program.title) + '</b> will not be recorded. ' +
            'Recordings already made are kept.', confirm: 'Cancel series'})
    if (yes) {
        return booking.cancelSeries(program.title, {terminalId: booked.terminalId, seriesLink: program.series_link,
            programId: booked.programId || program.program_id})
    }
    return false
}
