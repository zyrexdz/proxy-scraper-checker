"""Protocol constants and parsing.

Buckets (one output file each):
  - http   ← http:// and https://
  - socks4 ← socks4:// and socks4a://
  - socks5 ← socks5:// and socks5h://
"""

from __future__ import annotations

from enum import Enum
from typing import Final


class Protocol(str, Enum):
    """Wire-level protocol bucket for scrape/check/export."""

    HTTP = "http"
    SOCKS4 = "socks4"
    SOCKS5 = "socks5"

    @property
    def scheme(self) -> str:
        """URL scheme for aiohttp / aiohttp-socks."""
        return {
            Protocol.HTTP: "http",
            Protocol.SOCKS4: "socks4",
            Protocol.SOCKS5: "socks5h",  # remote DNS
        }[self]

    @property
    def label(self) -> str:
        return {
            Protocol.HTTP: "HTTP",
            Protocol.SOCKS4: "SOCKS4",
            Protocol.SOCKS5: "SOCKS5",
        }[self]

    @property
    def file_stem(self) -> str:
        """Filename token: working_http / working_socks4 / working_socks5."""
        return self.value

    @classmethod
    def parse(cls, raw: str) -> Protocol:
        """Map aliases into the three buckets."""
        norm = raw.strip().lower().replace(" ", "").replace("_", "")
        if norm in ("http", "https", "httphttps", "http/https"):
            return cls.HTTP
        if norm in ("socks4", "socks4a"):
            return cls.SOCKS4
        if norm in ("socks5", "socks5h", "socks"):
            return cls.SOCKS5
        raise ValueError(f"unknown proxy protocol: {raw!r}")

    @classmethod
    def from_scheme(cls, scheme: str) -> Protocol | None:
        try:
            return cls.parse(scheme)
        except ValueError:
            return None


ALL_PROTOCOLS: Final[tuple[Protocol, ...]] = (
    Protocol.HTTP,
    Protocol.SOCKS4,
    Protocol.SOCKS5,
)

# Aliases documented for CLI/help
SCHEME_ALIASES: Final[dict[str, Protocol]] = {
    "http": Protocol.HTTP,
    "https": Protocol.HTTP,
    "socks4": Protocol.SOCKS4,
    "socks4a": Protocol.SOCKS4,
    "socks5": Protocol.SOCKS5,
    "socks5h": Protocol.SOCKS5,
}
