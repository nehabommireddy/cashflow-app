"""The single in-memory session: active dataset, scenario stack, chat history.

One presenter, one session. Not multi-user.
"""
from __future__ import annotations

import threading


class Session:
    def __init__(self) -> None:
        self.lock = threading.RLock()
        self.dataset: dict | None = None   # the active dataset (see adapter.make_dataset)
        self.upload: dict | None = None    # the last successful upload, kept so it can be re-selected
        self.changes: list[dict] = []      # applied scenario changes, oldest first
        self.history: list[dict] = []      # chat turns: {"role", "content"}

    @property
    def active_id(self) -> str | None:
        return self.dataset["id"] if self.dataset else None

    def activate(self, dataset: dict) -> None:
        """Make `dataset` active and clear any scenario and chat history."""
        self.dataset = dataset
        self.clear_scenario()

    def clear_scenario(self) -> None:
        self.changes = []
        self.history = []

    def clear_all(self) -> None:
        self.dataset = None
        self.upload = None
        self.clear_scenario()


session = Session()
