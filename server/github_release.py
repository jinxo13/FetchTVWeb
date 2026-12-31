"""A project's newest release, from its public page on GitHub. Nothing about the user or the box is sent."""
from __future__ import annotations

import logging

import requests

TIMEOUT = (5, 15)

logger = logging.getLogger(__name__)


def page(repository: str) -> str:
    """The address of the newest release, for a person to read"""
    return f'https://github.com/{repository}/releases/latest'


def newest(repository: str) -> dict:
    """What GitHub says of the newest release, or {} when it cannot say"""
    try:
        response = requests.get(f'https://api.github.com/repos/{repository}/releases/latest', timeout=TIMEOUT,
                                headers={'Accept': 'application/vnd.github+json', 'User-Agent': 'FetchTVWeb'})
        response.raise_for_status()
        release = response.json()
    except (requests.RequestException, ValueError) as error:
        logger.info('Could not ask GitHub for the latest release of %s: %s', repository, error)
        return {}
    return release if isinstance(release, dict) else {}
