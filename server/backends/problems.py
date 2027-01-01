"""Says in words why a box could not be used. The code stays in the text, to look up or report."""
from __future__ import annotations

NO_BOX = 'MISSING_CONFIGURATION'  # nothing has been set up yet
NO_LOGIN = 'NO_LOGIN'  # the activation code or PIN was left out
_KNOWN = {
    NO_BOX: 'No box is set up yet',
    NO_LOGIN: 'Give both the activation code and the PIN',
    'DISCONNECTED': 'The connection to the box was lost. Try again in a moment',  # it had worked
    'NOT_STARTED': 'The app is still starting. Try again in a moment',
    'TVHEADEND_ERROR': 'The Phoenix box could not be used',
    'UNREACHABLE': 'The Phoenix box does not answer. Check that it is on, and its address',
    'WRONG_LOGIN': 'The Phoenix box did not accept the username or password',
    'NOT_ALLOWED': 'The Phoenix box does not let this user in',
    'NOT_TVHEADEND': 'What answers at that address is not a Phoenix box',
    'BAD_ADDRESS': 'The address of the Phoenix box cannot be used',
    'TIMEOUT': 'Fetch did not answer in time. Try again in a few minutes',
    'NETWORK_ERROR': "Fetch could not be reached. Check this server's internet connection",
    'INVALID_RESPONSE': 'Fetch gave an answer that was not expected. Try again in a few minutes',
}


def explain(code: str | None) -> str:
    code = str(code or 'LOGIN_FAILED')
    if code in (NO_BOX, NO_LOGIN):
        return _KNOWN[code]
    if code.startswith('HTTP_5'):
        return f"Fetch's service has a problem. Try again in a few minutes ({code})"
    return f"{_KNOWN.get(code, 'Fetch did not accept the login. Check the activation code and PIN')} ({code})"
