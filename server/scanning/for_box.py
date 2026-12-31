"""The channel choices and the channel scan of the box in use."""
import state
from scanning import channel_scan, channels


def channel_for(box, epg_channel_id: str):
    """The box's channel to record a guide channel on: the best of its ids for it (see channels.py)"""
    return channels.best_for(box.dvb_channels, channels.region_names(state.backend.epg_regions), channel_settings(),
                             epg_channel_id)


def channel_settings() -> channels.ChannelSettings:
    if state.channel_settings is None:
        state.channel_settings = channels.ChannelSettings(state.DATA_DIR / 'channels.json')
    return state.channel_settings


def scanner() -> channel_scan.ChannelScan:
    if state.scanner is None:
        state.scanner = state.backend.scanner(channel_settings(), state.DATA_DIR)
    return state.scanner
