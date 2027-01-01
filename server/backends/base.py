"""What the app asks of a box, whichever kind it is: a Fetch box (fetch.py) or a Phoenix box (phoenix.py).

The app holds one Backend and uses nothing else of it, so it need not know which kind it has. The boxes it gives
(get_box) are pyfetchtv's SetTopBox, or PhoenixBox which overrides it: that is where a box is told to do something
(send_key, play_channel, record_program, cancel_recording, delete_recordings...).
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from pathlib import Path


class Backend(ABC):
    # what the pages offer for a box of this kind (www/js/store.js has the Fetch box's, for a box that says nothing)
    capabilities: dict
    terminal_id: str | None = None  # the one box's, when the kind has only one; else a box is always named
    epg_channels: dict  # the guide's channels by id
    epg_regions: dict
    account = None  # the Fetch account; a kind without one has none

    # ---- connecting ----
    @abstractmethod
    def connect(self, settings: dict | None) -> str:
        """Connects with `settings`; DISCONNECTED once connected (what a later loss shows as), else why it could not"""

    @abstractmethod
    def close(self) -> None:
        """Disconnects"""

    @property
    @abstractmethod
    def is_connected(self) -> bool: ...

    @abstractmethod
    def not_sent(self) -> tuple:
        """Why a box was not told to do something, and the status to answer with"""

    @abstractmethod
    def silent_for(self, terminal_id: str) -> int | None:
        """Seconds since a box was last heard from, if that is known"""

    # ---- the boxes, the guide and what has happened ----
    @abstractmethod
    def get_boxes(self) -> dict:
        """The boxes by terminal id"""

    @abstractmethod
    def get_box(self, terminal_id: str):
        """A box, or None"""

    @abstractmethod
    def about(self, box) -> dict:
        """What the pages show of a box, and may offer for it"""

    @abstractmethod
    def get_epg(self, for_date=None) -> dict:
        """The guide from a day on: programmes by guide channel id"""

    @abstractmethod
    def find_program(self, name: str) -> list:
        """The guide's programmes with a name like this one"""

    @property
    @abstractmethod
    def messages(self) -> list:
        """What the pages have yet to be told, in order"""

    # ---- recordings and live television ----
    @abstractmethod
    def file_url(self, recording) -> str:
        """Where the box serves a recording's file"""

    @abstractmethod
    def moved(self, url: str) -> str:
        """An address the box gives, as it should be asked for"""

    def picture(self, image_id: int) -> tuple | None:
        """(picture, type) for a programme's picture the app has to serve, or None"""
        return None

    def live_url(self, channel_id: int):
        """Where to read a channel as it is broadcast, or None when it cannot be watched so"""
        return None

    def channel_name(self, channel_id: int) -> str:
        return str(channel_id)

    def logo(self, channel_id: int) -> tuple | None:
        """(picture, type) for a channel logo the app has to serve, or None"""
        return None

    # ---- channels ----
    @abstractmethod
    def scanner(self, settings, data_dir: Path):
        """The channel scan for this kind of box"""

    def sources(self, box) -> dict:
        """How each channel is received, by channel id, when the box says"""
        return {}

    def reception(self, box) -> dict:
        """How well each channel is received, by channel id, when the box says"""
        return {}

    def broadcast_names(self) -> list[tuple[str, list[str]]]:
        """Who broadcasts each aerial multiplex, and its channels' names, when the box says: they often name the area"""
        return []

    def remember_address(self, path: Path) -> None:
        """Keeps where the box was found, for a kind that has to be looked for"""
        return None

    # ---- pairing with a box's own web page ----
    def use_web_token(self, token: str) -> str:
        """Takes the token pairing gave, and returns the box's software version; nothing for a kind without"""
        return ''
