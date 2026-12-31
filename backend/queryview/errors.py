"""The base of every error a route answers with its own status: raised where
the fault is found, turned into a response once, in app.create_app."""

from __future__ import annotations


class StatusError(Exception):
    """A fault whose text is for the user; `status` is the HTTP status it answers."""

    status = 400

    def __init__(self, message: str, status: int | None = None):
        super().__init__(message)
        if status is not None:
            self.status = status
