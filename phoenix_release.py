"""The newest Phoenix release, from the project's public page on GitHub. Nothing about the user or the box is sent.

The box's own version cannot be read over the network (only Tvheadend's can), so it is not compared here.
"""
from __future__ import annotations

import logging
import re

import requests

REPOSITORY = 'smd81734/PhoenixDVR'
LATEST = f'https://api.github.com/repos/{REPOSITORY}/releases/latest'
PAGE = f'https://github.com/{REPOSITORY}/releases/latest'
# the update a box installs, such as phoenix-update-2026-01-31-build7.tar.gz
PACKAGE = re.compile(r'phoenix-update-(\d{4})-(\d{2})-(\d{2})-build(\d+)\.tar\.gz')
TIMEOUT = (5, 15)

logger = logging.getLogger(__name__)


def latest() -> dict | None:
    """{version, url} of the newest release, or None when GitHub cannot say"""
    try:
        response = requests.get(LATEST, timeout=TIMEOUT, headers={'Accept': 'application/vnd.github+json',
                                                                  'User-Agent': 'FetchTVWeb'})
        response.raise_for_status()
        for asset in response.json().get('assets', []):
            found = PACKAGE.fullmatch(str(asset.get('name', '')))
            if found:
                year, month, day, build = found.groups()
                return {'version': f'{year}.{month}.{day} build {build}', 'url': PAGE}
    except (requests.RequestException, ValueError, AttributeError, TypeError) as error:
        logger.info('Could not ask GitHub for the latest Phoenix release: %s', error)
    return None
