"""Send HTTP headers and response bodies promptly on shared worker listeners."""

import asyncio
import socket

from uvicorn.protocols.http.auto import AutoHTTPProtocol


class HTTPProtocol(AutoHTTPProtocol):
    def connection_made(self, transport: asyncio.Transport) -> None:
        sock = transport.get_extra_info("socket")
        if sock is not None and sock.family in (socket.AF_INET, socket.AF_INET6):
            # Uvicorn's shared listener uses protocol 0. asyncio skips its usual
            # TCP_NODELAY setup on sockets accepted from that listener.
            sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        super().connection_made(transport)
