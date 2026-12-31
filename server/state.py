"""What changes while the server runs. Other modules read and set these as state.<name>."""
import os
import threading
from pathlib import Path

import config
from backends.base import Backend
from release_version import VERSION
from scanning import channel_scan, channels
from services import app_release, enhancer_artwork

stream_slots = threading.BoundedSemaphore(config.MAX_STREAMS)
direct_slots = threading.BoundedSemaphore(config.MAX_DIRECT_STREAMS)
# Persistent Fetch identity and channel settings (DATA_DIR is /data in Docker)
DATA_DIR = Path(os.getenv('DATA_DIR', 'data'))
channel_settings: channels.ChannelSettings | None = None
scanner: channel_scan.ChannelScan | None = None
# Programme pictures from EPG-Art-Enhancer (EPG_ART_ENHANCER_URL in .env), or None for none
pictures: enhancer_artwork.EnhancerArtwork | None = None
backend: Backend | None = None  # the box in use
startup_error = "NOT_STARTED"
switching = False  # while the Settings page changes the box: the connection comes and goes
release_check = app_release.ReleaseCheck(VERSION)
# One change of box at a time, and one search of the network
switch_lock = threading.Lock()
find_lock = threading.Lock()
