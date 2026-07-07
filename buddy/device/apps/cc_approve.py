"""cc approve -- a physical approval key for Claude Code (the CLI).

This is NOT the BLE claude_buddy app (that one pairs with Claude
Desktop's Hardware Buddy). This app talks to the Claude Code CLI on
your laptop over USB-serial instead:

    laptop  --{"tool","hint"}-->  device shows the pending call,
                                  waits for a physical Y/N press
    device  --{"decision"}----->  laptop approves or blocks the tool

Wire format: newline-terminated UTF-8 JSON, one message per line.
  inbound : {"tool": "Bash", "hint": "rm -rf ./build/"}
  outbound: {"decision": "approve" | "deny"}

Open this app on the device (it shows "waiting for Claude Code..."),
then run Claude Code on the laptop with the PreToolUse hook installed
(buddy/scripts/cc_device_approve.py + a settings.json hook entry).
ESC or Q exits back to the launcher.

Why a custom app and not reuse claude_buddy: claude_buddy speaks the
Hardware Buddy BLE protocol to Claude Desktop; this app speaks a tiny
JSON-over-serial protocol to a local hook. Different host, different
transport, so a separate app.

UI/exit conventions match the other apps in the bundle.
"""

import json
import select
import sys
import time

import M5
import machine
from hardware import MatrixKeyboard


# Palette inlined from ui_theme -- same five colours the rest of the
# bundle uses, so the app feels visually coherent with its peers.
_BLACK = 0x000000
_ORANGE = 0xCC785C
_CREAM = 0xF0EEE6
_DARK = 0x1F1F1F
_GRAY_MID = 0x777777

_LCD = M5.Lcd
_W = 240
_H = 135


def _set_font():
    try:
        _LCD.setFont(_LCD.FONTS.DejaVu9)
    except Exception as e:
        print("cc_approve: setFont fallback:", e)


def _center_x(text):
    return (_W - _LCD.textWidth(text)) // 2


def _text(text, x, y, fg=_CREAM, bg=_BLACK, size=1):
    _LCD.setTextSize(size)
    _LCD.setTextColor(fg, bg)
    _LCD.drawString(text, x, y)


def _draw_chrome(title, hint):
    _LCD.fillScreen(_BLACK)
    _LCD.fillRect(0, 0, _W, 20, _DARK)
    _LCD.fillRect(0, 20, _W, 1, _ORANGE)
    _LCD.setTextSize(1)
    _LCD.setTextColor(_ORANGE, _DARK)
    _LCD.drawString(title, 6, 5)
    _LCD.fillRect(0, _H - 18, _W, 18, _DARK)
    _LCD.setTextColor(_GRAY_MID, _DARK)
    _LCD.drawString(hint, _center_x(hint), _H - 14)


def _truncate(text, max_px):
    if _LCD.textWidth(text) <= max_px:
        return text
    i = len(text)
    while i > 1 and _LCD.textWidth(text[:i] + "..") > max_px:
        i -= 1
    return text[:i] + ".."


def _draw_waiting():
    _draw_chrome("CC Approve", "ESC=quit")
    msg = "waiting for Claude Code..."
    _text(msg, _center_x(msg), 60, _GRAY_MID, _BLACK, 1)


def _draw_prompt(msg):
    _draw_chrome("Approve?", "Y=approve   N=deny   ESC=quit")
    tool = str(msg.get("tool", "?"))
    hint = str(msg.get("hint", ""))
    _text("Tool:", 10, 28, _GRAY_MID, _BLACK, 1)
    _text(tool, 10, 42, _CREAM, _BLACK, 2)
    _text("cmd:", 10, 72, _GRAY_MID, _BLACK, 1)
    _text(_truncate(hint, _W - 20), 10, 86, _ORANGE, _BLACK, 1)


def _send(obj):
    """Write one JSON line to USB-serial for the laptop hook to read."""
    sys.stdout.write(json.dumps(obj) + "\n")
    sys.stdout.flush()


def _norm(k):
    """Reduce a MatrixKeyboard return to a single char or the 'esc' token."""
    if k is None:
        return None
    if isinstance(k, int):
        if k == 0x1B:
            return "esc"
        if 0x20 <= k <= 0x7E:
            return chr(k)
        return None
    if isinstance(k, str) and k:
        c = k[0]
        if c == "\x1b":
            return "esc"
        if 0x20 <= ord(c) <= 0x7E:
            return c
        return None
    return None


def run():
    _set_font()
    # Debounce the launch keypress so selecting this app from the
    # launcher doesn't land as a phantom Y/N.
    time.sleep_ms(400)
    try:
        _draw_waiting()
        kb = MatrixKeyboard()
        poll = select.poll()
        poll.register(sys.stdin, 1)  # POLLIN
        buf = ""
        pending = None  # current prompt dict while awaiting Y/N
        while True:
            # --- physical keyboard ---
            kb.tick()
            t = _norm(kb.get_key())
            if t == "esc" or t in ("q", "Q"):
                return  # -> finally -> reset to launcher
            if pending is not None and t is not None:
                lo = t.lower()
                if lo == "y":
                    _send({"decision": "approve"})
                    pending = None
                    _draw_waiting()
                elif lo == "n":
                    _send({"decision": "deny"})
                    pending = None
                    _draw_waiting()

            # --- USB-serial in (non-blocking, one byte per tick) ---
            if poll.poll(0):
                try:
                    c = sys.stdin.read(1)
                except Exception:
                    c = None
                if c:
                    buf += c
                    if c == "\n":
                        line = buf.strip()
                        buf = ""
                        if line and pending is None:
                            try:
                                msg = json.loads(line)
                            except Exception:
                                msg = None
                            if isinstance(msg, dict) and msg.get("tool"):
                                pending = msg
                                _draw_prompt(msg)
            time.sleep_ms(20)
    finally:
        # Match the other apps' exit protocol: clear, brief pause,
        # soft-reboot back to the launcher.
        try:
            _LCD.fillScreen(_BLACK)
        except Exception as e:
            print("cc_approve: clear warning:", e)
        time.sleep_ms(200)
        machine.reset()


# The launcher invokes apps via __import__, which runs the module body
# -- so a bare run() at the bottom is the entrypoint (same as the other
# apps in the bundle).
run()
