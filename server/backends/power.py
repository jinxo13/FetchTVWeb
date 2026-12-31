"""Whether a box is in standby: asking it, waiting for the answer, and logging changes."""
import threading
import time

from pyfetchtv.api.const.message_types import MessageType

import config
import state

# How long to wait for the box to say whether it is in standby, and when to ask again after the power key
STANDBY_ANSWER_SEC = 5.0
STANDBY_RECHECK_SEC = (3.0, 10.0)
# How often each box's standby flag, idle flag and play state are looked at, to log changes. Only what pyfetchtv
# already holds is read: nothing is sent to the box.
BOX_STATE_LOG_SEC = 5.0


def newest_sequence() -> int:
    """The sequence number of the newest message published, 0 if there is none"""
    return max((m.sequence for m in state.backend.messages), default=0)


def state_arrived(terminal_id: str, after: int, timeout: float) -> bool:
    """Waits for the box's whole state: a BOX message for it (BOX_FOUND, which pyfetchtv publishes once it has
    taken the state in, updating the same box) newer than sequence `after`. False if none comes in time."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if any(m.sequence > after and m.group == MessageType.BOX and m.terminal_id == terminal_id
               for m in state.backend.messages):
            return True
        time.sleep(0.1)
    return False


def power_state(box) -> str:
    """What a box says about being asleep, for the log: its standby and idle flags and its play state"""
    play_state = getattr(box.state, 'play_state', None)
    play_state = getattr(play_state, 'name', play_state)
    return f'standby={bool(box.is_in_standby)} idle={bool(box.is_idle)} play_state={play_state}'


class BoxStateLog:
    """Logs a box's power_state whenever it changes.

    A box has been seen asleep while saying it was not in standby (play state IDLE), so these values are logged
    to learn which of them tells that it is asleep.
    """

    def __init__(self):
        self.seen: dict[str, str] = {}

    def check(self, boxes) -> None:
        for box in boxes:
            power = power_state(box)
            if self.seen.get(box.terminal_id) != power:
                self.seen[box.terminal_id] = power
                config.logger.info('Box %s: %s', box.label or box.terminal_id, power)

    def watch(self, get_boxes, interval: float = BOX_STATE_LOG_SEC,
              stop: threading.Event | None = None) -> threading.Thread:
        """Checks the boxes every interval seconds, in a daemon thread, until stop is set"""
        stop = stop or threading.Event()

        def run():
            while not stop.is_set():
                try:
                    self.check(list(get_boxes().values()))
                except Exception:  # a box being replaced as it is read: try again next time
                    config.logger.exception('Could not read the boxes\' state')
                stop.wait(interval)
        thread = threading.Thread(target=run, name='box-state-log', daemon=True)
        thread.start()
        return thread


def ask_state_later(terminal_id: str) -> None:
    """Asks the box for its state again a little later, so pages learn that it went to standby or woke"""
    def ask():
        box = state.backend.get_box(terminal_id)
        if box is not None:
            box.is_alive()
    for delay in STANDBY_RECHECK_SEC:
        timer = threading.Timer(delay, ask)
        timer.daemon = True
        timer.start()
