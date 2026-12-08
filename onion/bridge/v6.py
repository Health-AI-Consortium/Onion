"""Bridge from a vantage6 node to another vantage6 network (v6 → v6).

Generalised from the former ``sub_central`` in ``src_v6/local.py``: instead of
re-sending a hardcoded ``local`` task, it forwards whatever function call the
envelope describes.
"""
from __future__ import annotations

import os
from typing import Callable

from onion.protocol import Envelope


class V6Bridge:
    """Runs envelopes on a lower vantage6 network from a bridge node.

    A node is a v6 bridge node if ``ONION_V6_SERVER_URL`` is set (:attr:`configured`).
    Running rounds (:meth:`rounds`) is not implemented yet.
    """

    def __init__(self, getenv: Callable[[str], str | None] = os.environ.get):
        self.server_url = getenv("ONION_V6_SERVER_URL")

    @property
    def configured(self) -> bool:
        return bool(self.server_url)

    def rounds(self):
        raise NotImplementedError("the vantage6 bridge (ONION_V6_*) can't run rounds yet")


def connect_from_env(encryption: bool = False):
    """Log in to the lower-layer vantage6 server using SERVER_URL/PORT/API, USERNAME/PASSWORD."""
    from vantage6.client import UserClient

    client = UserClient(os.environ["SERVER_URL"], os.environ["SERVER_PORT"],
                        os.environ["SERVER_API"], log_level="debug")
    client.authenticate(os.environ["USERNAME"], os.environ["PASSWORD"])
    if encryption:
        client.setup_encryption(os.environ["PRIVATE_KEY"])
    return client


def run_on_v6(envelope: Envelope, client, organizations: list,
              collaboration: int | None = None) -> list:
    """Run ``envelope`` on ``organizations`` of a lower v6 network and return their results.

    ``client`` is a ``UserClient`` (see :func:`connect_from_env`) or, for tests,
    :class:`onion.v6.mock.MockClient`.
    """
    task = client.task.create(
        input_=envelope.to_v6_input(),
        organizations=organizations,
        collaboration=collaboration,
        image=envelope.image,
        name=f"onion_{envelope.method}",
        description=f"onion bridge: {envelope.method} from {envelope.image or envelope.package}",
    )
    return client.wait_for_results(task.get("id"))
