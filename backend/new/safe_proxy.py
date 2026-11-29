"""Loopback proxy that only lets the scraper's browser reach public addresses.

Checking the URL up front isn't enough: redirects, subresources and DNS
rebinding can all reach internal hosts. Every browser connection goes through
this proxy, which resolves the name once and connects to the address it checked.
"""
import asyncio
import ipaddress
import socket
from typing import Optional
from urllib.parse import urlsplit

# All routable IPv6 unicast. Excludes NAT64, site-local and IPv4-compatible
# forms, some of which Python reports as global.
_IPV6_UNICAST = ipaddress.ip_network("2000::/3")


def is_public_ip(value: str) -> bool:
    ip = ipaddress.ip_address(value.split("%")[0])
    if isinstance(ip, ipaddress.IPv6Address):
        if ip.ipv4_mapped:
            return is_public_ip(str(ip.ipv4_mapped))
        if ip not in _IPV6_UNICAST or ip.teredo or ip.sixtofour:
            return False
    return ip.is_global and not ip.is_multicast


async def resolve_public(host: str, port: int) -> list[str]:
    """Addresses for host, or [] unless every one of them is public."""
    try:
        infos = await asyncio.get_running_loop().getaddrinfo(
            host, port, type=socket.SOCK_STREAM
        )
    except (OSError, UnicodeError):
        return []
    ips = list(dict.fromkeys(str(i[4][0]) for i in infos))
    return ips if all(is_public_ip(ip) for ip in ips) else []


async def is_safe_url(url: str) -> bool:
    try:
        parts = urlsplit(url)
        port = parts.port or (443 if parts.scheme == "https" else 80)
    except ValueError:
        return False
    if parts.scheme not in ("http", "https") or not parts.hostname:
        return False
    if parts.username or parts.password:
        return False
    return bool(await resolve_public(parts.hostname, port))


async def _pipe(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    try:
        while data := await reader.read(65536):
            writer.write(data)
            await writer.drain()
    except OSError:
        pass
    finally:
        writer.close()


async def _connect(
    host: str, port: int
) -> Optional[tuple[asyncio.StreamReader, asyncio.StreamWriter]]:
    for ip in await resolve_public(host, port):
        try:
            return await asyncio.wait_for(asyncio.open_connection(ip, port), 10)
        except (OSError, asyncio.TimeoutError):
            continue
    return None


async def _handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    try:
        head = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), 15)
        lines = head.decode("latin-1").split("\r\n")
        method, target, version = lines[0].split(" ")
        tunnel = method == "CONNECT"
        parts = urlsplit(f"//{target}" if tunnel else target)
        upstream = None
        if parts.hostname and (tunnel or parts.scheme == "http"):
            upstream = await _connect(parts.hostname, parts.port or (443 if tunnel else 80))
        if upstream is None:
            writer.write(b"HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")
            await writer.drain()
            writer.close()
            return
        up_reader, up_writer = upstream
        if tunnel:
            writer.write(b"HTTP/1.1 200 Connection Established\r\n\r\n")
            await writer.drain()
        else:
            path = (parts.path or "/") + (f"?{parts.query}" if parts.query else "")
            kept = [
                h for h in lines[1:]
                if h and h.split(":")[0].lower() not in ("connection", "proxy-connection")
            ]
            # One request per connection, so the next one is checked again.
            request = "\r\n".join([f"{method} {path} {version}", *kept, "Connection: close", "", ""])
            up_writer.write(request.encode("latin-1"))
            await up_writer.drain()
        await asyncio.gather(_pipe(reader, up_writer), _pipe(up_reader, writer))
    except (OSError, ValueError, asyncio.TimeoutError,
            asyncio.IncompleteReadError, asyncio.LimitOverrunError):
        writer.close()


async def start_proxy() -> tuple[asyncio.Server, str]:
    server = await asyncio.start_server(_handle, "127.0.0.1", 0)
    return server, f"http://127.0.0.1:{server.sockets[0].getsockname()[1]}"
