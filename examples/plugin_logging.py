"""A plugin that logs redacted request metadata and timing."""

from __future__ import annotations

import logging

from blupy import Blu, BluPlugin
from blupy.core.protocol import IncomingResponse, OutgoingRequest

log = logging.getLogger("example")


class Timing(BluPlugin):
    """Logs route, status and elapsed time of every call."""

    name = "timing"

    def on_response(self, request: OutgoingRequest, response: IncomingResponse) -> None:
        """Log one line per reply; headers are redacted, bodies are never logged."""
        log.info("%s -> %d in %.3fs", request.route.path, response.status, response.elapsed)


def main() -> None:
    """Register the plugin and make one call."""
    logging.basicConfig(level=logging.INFO)
    with Blu(plugins=[Timing()]) as blu:
        blu.banks.list()


if __name__ == "__main__":
    main()
