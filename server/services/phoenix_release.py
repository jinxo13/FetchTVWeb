"""The newest Phoenix release. The version installed comes from the box itself (see phoenix_page)."""
from __future__ import annotations

import re

from services import github_release

REPOSITORY = 'smd81734/PhoenixDVR'
PAGE = github_release.page(REPOSITORY)
# the update a box installs, such as phoenix-update-2026-01-31-build7.tar.gz
PACKAGE = re.compile(r'phoenix-update-(\d{4})-(\d{2})-(\d{2})-build(\d+)\.tar\.gz')


def latest() -> dict | None:
    """{version, url} of the newest release, or None when GitHub cannot say"""
    for asset in github_release.newest(REPOSITORY).get('assets') or []:
        found = PACKAGE.fullmatch(str(asset.get('name', ''))) if isinstance(asset, dict) else None
        if found:
            year, month, day, build = found.groups()
            return {'version': f'{year}.{month}.{day} build {build}', 'url': PAGE}
    return None
