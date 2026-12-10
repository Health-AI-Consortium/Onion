"""The base class of every bridge: the network below a bridge node, as
:class:`onion.v6.sub_central.BridgeClient` uses it."""
from __future__ import annotations

from abc import ABC, abstractmethod

from onion.protocol import Envelope


class Bridge(ABC):
    """The network below a bridge node, for one bridge call.

    ``BridgeClient.task.create`` calls :meth:`run` (one round), and
    ``BridgeClient.organization.list`` calls :meth:`sites`. A bridge opens its session
    (e.g. a Flare job, a login) at its first :meth:`run` or :meth:`sites`, so making one
    has no side effects. All rounds of the call share that session, which ends at
    :meth:`close` (or at the end of a ``with`` block). After that the bridge can't be
    used again: one bridge object is one bridge call.

    Subclasses implement :meth:`_open` (start the session, return it or anything the
    other two need), :meth:`_run` and :meth:`_sites`, and :meth:`_close` if the session
    has to be ended.
    """

    _session = None
    _closed = False

    def session(self):
        """The session of this bridge call, opened on first use."""
        if self._closed:
            raise RuntimeError(f"{type(self).__name__}: this bridge call already ended")
        if self._session is None:
            self._session = self._open()
        return self._session

    def run(self, envelope: Envelope) -> dict:
        """One round on ``envelope.sites`` (None: all sites).

        Returns ``{"results": [...], "sites": [...]}``, one result per site in site-name
        order.
        """
        return self._run(self.session(), envelope)

    def sites(self) -> list[str]:
        """The names of the sites below this bridge, in any order (``BridgeClient`` sorts
        and caches them)."""
        return self._sites(self.session())

    def close(self) -> None:
        """End the session, if it was opened. Further calls raise ``RuntimeError``."""
        session, self._session, self._closed = self._session, None, True
        if session is not None:
            self._close(session)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    @abstractmethod
    def _open(self):
        """Start this bridge call's session (e.g. a Flare job, a login) and return it."""

    @abstractmethod
    def _run(self, session, envelope: Envelope) -> dict:
        """One round, with the open session."""

    @abstractmethod
    def _sites(self, session) -> list[str]:
        """The site names, in any order, with the open session."""

    def _close(self, session) -> None:
        """End the session (default: nothing to end)."""
