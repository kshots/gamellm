"""Inject keyboard/mouse input into a (nested) X display via XTEST.

Only the display passed in is affected: point it at gamescope's nested
Xwayland (e.g. ``:1``) and the user's own desktop never sees these events.
Verified to produce core *and* XI2 raw events (RawKeyPress, RawButtonPress,
RawMotion), which is what Wine/Proton games read for mouse-look.
"""

from __future__ import annotations

import time

from Xlib import X, XK, display as xdisplay
from Xlib.ext import xtest

# Friendly aliases -> X keysym names.
_ALIASES = {
    "esc": "Escape", "escape": "Escape", "enter": "Return", "return": "Return",
    "space": "space", "tab": "Tab", "shift": "Shift_L", "ctrl": "Control_L",
    "control": "Control_L", "alt": "Alt_L", "backspace": "BackSpace",
    "up": "Up", "down": "Down", "left": "Left", "right": "Right",
    "delete": "Delete", "home": "Home", "end": "End",
    "pageup": "Prior", "pagedown": "Next",
}

BUTTONS = {"left": 1, "middle": 2, "right": 3, "wheel_up": 4, "wheel_down": 5}


class XInput:
    def __init__(self, x_display: str):
        self.name = x_display
        self.d = xdisplay.Display(x_display)
        if not self.d.has_extension("XTEST"):
            raise RuntimeError(f"XTEST not available on {x_display}")
        self.screen = self.d.screen()

    # -- keyboard ---------------------------------------------------------
    def _keycode(self, key: str) -> int:
        name = _ALIASES.get(key.lower(), key)
        keysym = XK.string_to_keysym(name)
        if keysym == 0 and len(name) == 1:
            keysym = ord(name)
        code = self.d.keysym_to_keycode(keysym)
        if code == 0:
            raise ValueError(f"unknown key {key!r}")
        return code

    def key_down(self, key: str) -> None:
        xtest.fake_input(self.d, X.KeyPress, self._keycode(key))
        self.d.sync()

    def key_up(self, key: str) -> None:
        xtest.fake_input(self.d, X.KeyRelease, self._keycode(key))
        self.d.sync()

    def tap(self, key: str, hold: float = 0.05) -> None:
        self.key_down(key)
        time.sleep(hold)
        self.key_up(key)

    def hold(self, key: str, seconds: float) -> None:
        """Hold a key (e.g. 'w' to walk forward) for ``seconds``."""
        self.tap(key, hold=seconds)

    def combo(self, *keys: str, hold: float = 0.05) -> None:
        for k in keys:
            self.key_down(k)
        time.sleep(hold)
        for k in reversed(keys):
            self.key_up(k)

    def type_text(self, text: str, interval: float = 0.02) -> None:
        for ch in text:
            if ch == "\n":
                self.tap("Return")
            elif ch == " ":
                self.tap("space")
            elif ch.isupper() or ch in '~!@#$%^&*()_+{}|:"<>?':
                self.combo("Shift_L", self._shift_base(ch))
            else:
                self.tap(_PUNCT.get(ch, ch))
            time.sleep(interval)

    @staticmethod
    def _shift_base(ch: str) -> str:
        if ch.isalpha():
            return ch.lower()
        return _PUNCT[_SHIFTED[ch]] if _SHIFTED[ch] in _PUNCT else _SHIFTED[ch]

    # -- mouse ------------------------------------------------------------
    def move_to(self, x: int, y: int) -> None:
        xtest.fake_input(self.d, X.MotionNotify, x=int(x), y=int(y))
        self.d.sync()

    def move_by(self, dx: int, dy: int, steps: int = 1, interval: float = 0.01) -> None:
        """Relative motion (mouse-look). Split into steps for smooth turning."""
        for i in range(steps):
            sx = round(dx * (i + 1) / steps) - round(dx * i / steps)
            sy = round(dy * (i + 1) / steps) - round(dy * i / steps)
            xtest.fake_input(self.d, X.MotionNotify, detail=1, x=sx, y=sy)
            self.d.sync()
            if steps > 1:
                time.sleep(interval)

    def button_down(self, button: str | int = "left") -> None:
        xtest.fake_input(self.d, X.ButtonPress, BUTTONS.get(button, button))
        self.d.sync()

    def button_up(self, button: str | int = "left") -> None:
        xtest.fake_input(self.d, X.ButtonRelease, BUTTONS.get(button, button))
        self.d.sync()

    def click(self, button: str | int = "left", x: int | None = None, y: int | None = None,
              hold: float = 0.05) -> None:
        if x is not None and y is not None:
            self.move_to(x, y)
            time.sleep(0.03)
        self.button_down(button)
        time.sleep(hold)
        self.button_up(button)

    def scroll(self, clicks: int) -> None:
        btn = "wheel_up" if clicks > 0 else "wheel_down"
        for _ in range(abs(clicks)):
            self.click(btn, hold=0.01)
            time.sleep(0.02)

    def pointer(self) -> tuple[int, int]:
        p = self.screen.root.query_pointer()
        return p.root_x, p.root_y

    def release_all(self) -> None:
        """Safety: release modifier/movement keys and buttons that may be stuck."""
        for k in ("w", "a", "s", "d", "Shift_L", "Control_L", "Alt_L", "space"):
            try:
                self.key_up(k)
            except ValueError:
                pass
        for b in (1, 2, 3):
            xtest.fake_input(self.d, X.ButtonRelease, b)
        self.d.sync()

    def close(self) -> None:
        self.d.close()


_PUNCT = {
    "-": "minus", "=": "equal", "[": "bracketleft", "]": "bracketright",
    "\\": "backslash", ";": "semicolon", "'": "apostrophe", ",": "comma",
    ".": "period", "/": "slash", "`": "grave",
}
_SHIFTED = {
    "~": "`", "!": "1", "@": "2", "#": "3", "$": "4", "%": "5", "^": "6",
    "&": "7", "*": "8", "(": "9", ")": "0", "_": "-", "+": "=", "{": "[",
    "}": "]", "|": "\\", ":": ";", '"': "'", "<": ",", ">": ".", "?": "/",
}
