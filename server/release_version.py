"""Resolve the release locally, in a Git archive, or in a Docker image."""
import os
import re
import subprocess
from pathlib import Path


# Git writes the release here when it makes an archive of the source
ARCHIVED = '$Format:%(describe:tags,match=v[0-9]*)$'


def release_version():
    tag = os.getenv('FETCHTVWEB_VERSION') or ARCHIVED
    root = Path(__file__).resolve().parent.parent
    if tag.startswith('$Format:') and (root / '.git').exists():
        try:
            tag = subprocess.check_output(
                ['git', 'describe', '--tags', '--match', 'v[0-9]*'],
                cwd=root, stderr=subprocess.DEVNULL, text=True, timeout=5
            ).strip()
        except (OSError, subprocess.SubprocessError):
            return 'unknown'
    version = tag.removeprefix('v')
    return version if re.fullmatch(r'\d+\.\d+\.\d+(-\d+-g[0-9a-f]+)?', version) else 'unknown'


VERSION = release_version()
