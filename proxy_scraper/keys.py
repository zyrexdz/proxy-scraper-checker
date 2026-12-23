from __future__ import annotations

import os
import select
import sys

UP = "up"
DOWN = "down"
LEFT = "left"
RIGHT = "right"
ENTER = "enter"
SPACE = "space"
ESCAPE = "escape"
BACKSPACE = "backspace"
TAB = "tab"

_WINDOWS_KEY_MAP = {
    "H": UP,
    "P": DOWN,
    "K": UP,
    "M": DOWN,
    "G": LEFT,
    "O": RIGHT,
    "I": TAB,
}

_POSIX_KEY_MAP = {
    "A": UP,
    "B": DOWN,
    "D": LEFT,
    "C": RIGHT,
}


def _termios():
    import importlib

    return importlib.import_module("termios")


def _tty():
    import importlib

    return importlib.import_module("tty")


def _msvcrt():
    import importlib

    return importlib.import_module("msvcrt")


class KeyReader:
    def __init__(self) -> None:
        self._fd: int = -1
        self._old: object = None
        self._is_windows = sys.platform == "win32"
        self._interactive = self._detect()

    def _detect(self) -> bool:
        try:
            if not sys.stdin.isatty():
                return False
        except (AttributeError, ValueError):
            return False
        return True

    @property
    def interactive(self) -> bool:
        return self._interactive

    def __enter__(self) -> KeyReader:
        if self._interactive:
            if self._is_windows:
                self._msvcrt = _msvcrt()
            else:
                self._fd = sys.stdin.fileno()
                self._old = _termios().tcgetattr(self._fd)
                _tty().setraw(self._fd)
        return self

    def __exit__(self, *exc) -> None:
        if self._interactive and not self._is_windows and self._fd >= 0:
            module = _termios()
            module.tcsetattr(self._fd, module.TCSADRAIN, self._old)

    def read_key(self) -> str | None:
        if not self._interactive:
            return None
        if self._is_windows:
            return self._read_windows()
        return self._read_posix()

    def _read_windows(self) -> str | None:
        getwch = self._msvcrt.getwch
        while True:
            ch = getwch()
            if ch == chr(3):
                raise KeyboardInterrupt
            if ch in ("\x00", "\xe0"):
                code = getwch()
                mapped = _WINDOWS_KEY_MAP.get(code)
                if mapped:
                    return mapped
                continue
            if ch in ("\r", "\n"):
                return ENTER
            if ch == " ":
                return SPACE
            if ch == "\x1b":
                return ESCAPE
            if ch == "\x08":
                return BACKSPACE
            if ch == "\t":
                return TAB
            return ch

    def _read_posix(self) -> str | None:
        data = os.read(sys.stdin.fileno(), 1)
        if data == bytes([3]):
            raise KeyboardInterrupt
        if not data:
            raise EOFError
        if data == b"\x1b":
            return self._read_escape()
        if data in (b"\r", b"\n"):
            return ENTER
        if data == b" ":
            return SPACE
        if data in (b"\x7f", b"\x08"):
            return BACKSPACE
        if data == b"\t":
            return TAB
        return data.decode("utf-8", "ignore")

    def _read_escape(self) -> str:
        fd = sys.stdin.fileno()
        if not select.select([fd], [], [], 0.05)[0]:
            return ESCAPE
        second = os.read(fd, 1)
        if second != b"[":
            return ESCAPE
        if not select.select([fd], [], [], 0.05)[0]:
            return ESCAPE
        final = os.read(fd, 1).decode("ascii", "ignore")
        return _POSIX_KEY_MAP.get(final, ESCAPE)
