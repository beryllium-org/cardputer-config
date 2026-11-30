from board import DISPLAY as _display
from sys import stdin as _stdin
from sys import stdout as _stdout
from supervisor import runtime as _runtime
import displayio as _displayio
import os as _os
import terminalio as _terminalio

_palette = _displayio.Palette(2)
_palette[1] = 0xFFFFFF

cl_str = b"\x1b[2J\x1b[3J\x1b[H"
lm_str = (
    cl_str
    + b" Console locked, press ENTER to unlock\n\r"
    + b"-" * 39
    + b"\n\r"
    + b"  ,-----------,     System active\n\r"
    + b"  | 4    9.01 |     -------------\n\r"
    + b"  |           |\n\r"
    + b"  |           |     Battery: ???%\n\r"
    + b"  | BERYLLIUM |\n\r"
    + b"  '-----------'\n\r"
)


class cardputerVT:
    def __init__(self) -> None:
        self._terminal = None
        self._r = None
        self._tg = None
        self._b = False
        self._lines = None
        self._chars = None
        self._conn = False
        self._fpolls = 0
        self._bat = None
        self._bat_vstate = -1
        self._in_buf = str()
        self._gfx = False  # graphics mode (app owns the screen)
        self._gui_group = _displayio.Group()  # graphics-mode root group
        try:
            # bwm lives on the board FS, not in this package; a missing
            # file means the graphical environment is not installed
            _os.stat("/Beryllium/bin/bwm.lja")
            self._bwm = True
        except OSError:
            self._bwm = False
        self._r = _displayio.Group()
        font_width, font_height = _terminalio.FONT.get_bounding_box()
        self._lines = int(_display.height / font_height) - 1
        self._chars = int(_display.width / font_width) - 1
        tg = _displayio.TileGrid(
            _terminalio.FONT.bitmap,
            pixel_shader=_palette,
            width=self._chars,
            height=self._lines,
            tile_width=font_width,
            tile_height=font_height,
            x=(_display.width - (self._chars * font_width)) // 2,
            y=(_display.height - (self._lines * font_height)) // 2,
        )
        self._terminal = _terminalio.Terminal(tg, _terminalio.FONT)
        self._r.append(tg)
        _display.root_group = self._r
        self._terminal.write(self._lock())

    def _lock(self, bat=None) -> bytes:
        """The full lock screen, always starting from a cleared terminal.

        Redrawing from the current cursor position appends a second copy
        below the first and pushes the battery line off-screen, so every
        lock-screen write must go through this (lm_str carries cl_str).
        """
        if bat is None:
            bat = self.battery
        scr = lm_str.rstrip(b"\n\r")
        if bat < 0:
            scr = scr.replace(b"     Battery: ???%", b"")
        else:
            bats = str(bat)
            if len(bats) < 3:  # no str.rjust in CircuitPython
                bats = " " * (3 - len(bats)) + bats
            scr = scr.replace(b"???", bytes(bats, "utf-8"))
        if self._bwm:
            hint = b" Run `bwm` for graphics"
            # keep the last column untouched: writing it pushes the
            # Terminal cursor past the end and auto-scrolls the screen
            pad = self._chars - 1 - len(hint)
            if pad > 0:
                hint = b" " * pad + hint
            scr += b"\n\r" + hint
        return scr

    @property
    def enabled(self):
        return self._conn

    @property
    def display(self):
        return _display

    @display.setter
    def display(self, displayobj) -> None:
        raise OSError("This console does not support alternative displays")

    @property
    def terminal(self):
        return self._terminal

    @property
    def size(self) -> list:
        return [self._chars, self._lines]

    @property
    def scale(self) -> int:
        """GUI draw scale for the graphics mode: quarter-pixel surfaces."""
        return 2

    @property
    def in_waiting(self) -> int:
        self._rr()
        return len(self._in_buf)

    def _rr(self, block=False) -> None:
        if not block:
            while _runtime.serial_bytes_available:
                cb = _stdin.read(1)
                if cb == chr(8):
                    cb = chr(127)
                elif cb == chr(3):
                    continue
                self._in_buf += cb
        else:
            self._in_buf += _stdin.read()

    @property
    def battery(self) -> int:
        return self._bat.percentage if self._bat is not None else -1

    @battery.setter
    def battery(self, batobj) -> None:
        if batobj is None:
            self._bat = None
            return
        try:
            batobj.voltage
            self._bat = batobj
        except:
            print("Invalid battery object")

    @property
    def connected(self) -> bool:
        if self._gfx:
            # graphics mode: the app owns the screen -- no dimming, no
            # lock screen; just report the connection state
            return self._conn
        if self._conn:
            return True
        if self.in_waiting and "\n" in self._in_buf:
            _display.brightness = 1.0
            self._fpolls = 0
            self.enable()
        if self._in_buf:
            self.reset_input_buffer()
            _display.brightness = 1.0
            self._fpolls = 0
        if not self._conn:
            if self._fpolls < 15:
                curr = self.battery
                if curr != -1 and curr != self._bat_vstate:
                    self._terminal.write(self._lock(curr))
                    self._bat_vstate = curr
                self._fpolls += 1
            elif _display.brightness:
                try:
                    _display.brightness -= 0.1
                except:
                    _display.brightness = 0
        else:
            self._bat_vstate = -1
        return self._conn

    def disconnect(self) -> None:
        self.disable()

    def reset_input_buffer(self) -> None:
        self._in_buf = str()

    def read(self, count=None):
        if count is None:
            if not self._in_buf:
                self._rr(block=True)
        else:
            got = -1
            while got < count:
                self._rr()
                got = len(self._in_buf)
            del got
        if count is None:
            count = len(self._in_buf)
        try:
            res = bytes(self._in_buf[:count], "utf-8")
            self._in_buf = self._in_buf[count:]
            del count
            return res
        except:
            return None

    def enable(self) -> None:
        if self._gfx:
            return  # graphics mode: the app owns the screen
        self._terminal.write(cl_str)
        _display.root_group = self._r
        self._conn = True
        _display.brightness = 1.0
        _display.refresh()

    def disable(self) -> None:
        if self._gfx:
            # never stay in graphics mode without an app driving it
            self.mode(False)
        self._conn = False
        self._terminal.write(self._lock())
        self.connected

    def write(self, data=bytes) -> int:
        if not self._conn:
            return 0
        res = self._terminal.write(data)
        _display.refresh()
        return res

    def mode(self, graphics: bool = False) -> None:
        """Switch between text (False) and graphics (True) mode.

        Graphics mode hands the screen to `gui_group` (empty unless an
        app allocated its own group via the gui_group property) and pins
        brightness to 0.99, disabling the lock screen and dimming. Text
        input is unchanged.
        """
        if graphics and not self._gfx:
            self._gfx = True
            _display.brightness = 0.99
            _display.root_group = self._gui_group
            _display.refresh()
        elif not graphics and self._gfx:
            self._gfx = False
            _display.root_group = self._r
            _display.refresh()

    @property
    def gui_group(self):
        return self._gui_group

    @gui_group.setter
    def gui_group(self, group) -> None:
        if group is None:
            group = _displayio.Group()
        self._gui_group = group
        if self._gfx:
            _display.root_group = group
            _display.refresh()

    def deinit(self) -> None:
        if self._gfx:
            self._gfx = False
            _display.root_group = self._r
        _display.brightness = 1.0
        self._terminal.write(
            cl_str + b" " * 9 + b"Console deinitialized\n\r" + b"-" * 39
        )
        del self._in_buf
        del self
