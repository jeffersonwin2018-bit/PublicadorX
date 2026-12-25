"""Registro de conectores. Para añadir una red: crea su módulo, añádela aquí y en platforms.py."""

from .linkedin import LinkedIn
from .meta import Meta
from .threads import Threads
from .tiktok import TikTok
from .x import X
from .youtube import YouTube, YouTubeAgent

CONNECTORS = {
    c.provider: c
    for c in (Meta(), TikTok(), YouTube(), YouTubeAgent(), LinkedIn(), X(), Threads())
}


def for_network(network, agent=False):
    if network == "YouTube" and agent:
        return CONNECTORS["youtube_agent"]
    return next(c for c in CONNECTORS.values() if network in c.networks)
