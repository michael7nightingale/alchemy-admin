"""Request handlers, mixed into ``Admin``."""

from .actions import ActionHandlers
from .data import DataHandlers
from .listing import ListHandlers
from .pages import PageHandlers
from .records import RecordHandlers
from .session import SessionHandlers


class Handlers(SessionHandlers, PageHandlers, ListHandlers, RecordHandlers, ActionHandlers, DataHandlers):
    pass


__all__ = ["Handlers"]
