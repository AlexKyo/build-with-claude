"""WiFi Setup -- pick a network, type a password, persist it.

A self-contained launcher app (peers with hello_cardputer / snake /
claude_buddy) that lets the user configure their OWN WiFi from the
device, no laptop required. On a successful connect-test it writes
/flash/wifi.json; on the next boot wifi_event.connect() reads that
file instead of the event defaults. After saving (or clearing) we
machine.reset() back into the launcher, which reconnects with the
new credentials.

Flow:
    top menu -> Scan & connect -> scan list -> password -> test -> reset
                                  (open network: skip password)
    top menu -> Clear saved WiFi -> clear -> reset

UI follows the same conventions as hello_cardputer.py: 240x135,
inlined five-colour palette, 20px DARK header + ORANGE hairline,
bottom hint strip, DejaVu9, centred via textWidth.

Navigation keys match the launcher's _intent: ``;`` ``,`` ``w`` = up,
``.`` ``/`` ``s`` = down. Enter is 0x0A on this build (we also accept
0x0D). ESC (0x1B) = back / exit. We deliberately do NOT use letter
keys (q etc.) as exit triggers because letters are valid password
characters.
"""

import time

import M5
import machine
from hardware import MatrixKeyboard

import wifi_event


# Palette inlined from ui_theme -- same five colours the rest of the
# bundle uses, so the app feels visually coherent with its peers.
_BLACK = 0x000000
_ORANGE = 0xCC785C
_CREAM = 0xF0EEE6
_DARK = 0x1F1F1F
_GRAY_MID = 0x777777
_GREEN = 0x6BBF59
_RED = 0xE06C75

_LCD = M5.Lcd

_W = 240
_H = 135

_CONTENT_TOP = 26
_CONTENT_BOTTOM = _H - 22   # leave room for the bottom hint strip
_MAX_LIST_ROWS = 6


# ------------------------------------------------------------------ draw

def _set_font():
    try:
        _LCD.setFont(_LCD.FONTS.DejaVu9)
    except Exception as e:
        print("wifi_setup: setFont fallback:", e)


def _center_x(text):
    return (_W - _LCD.textWidth(text)) // 2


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


def _text(text, x, y, fg=_CREAM, bg=_BLACK, size=1):
    _LCD.setTextSize(size)
    _LCD.setTextColor(fg, bg)
    _LCD.drawString(text, x, y)


def _truncate(text, max_px):
    """Trim `text` to fit `max_px` pixels, appending '..' if cut."""
    if _LCD.textWidth(text) <= max_px:
        return text
    i = len(text)
    while i > 1 and _LCD.textWidth(text[:i] + "..") > max_px:
        i -= 1
    return text[:i] + ".."


# -------------------------------------------------------------- keyboard

def _norm(k):
    """Reduce a MatrixKeyboard return to: a single char (printable), or
    one of the tokens 'enter' / 'esc' / 'del', or None."""
    if k is None:
        return None
    if isinstance(k, int):
        if k in (0x0A, 0x0D):
            return "enter"
        if k == 0x1B:
            return "esc"
        if k in (0x08, 0x7F):
            return "del"
        if 0x20 <= k <= 0x7E:
            return chr(k)
        return None
    if isinstance(k, str) and k:
        c = k[0]
        if c in ("\r", "\n"):
            return "enter"
        if c == "\x1b":
            return "esc"
        if c in ("\x08", "\x7f"):
            return "del"
        if 0x20 <= ord(c) <= 0x7E:
            return c
        return None
    return None


def _menu_intent(t):
    """For list/menu screens: ; , w = up; . / s = down; enter/esc pass
    through; everything else (incl. 'del') is ignored."""
    if t is None or t == "del":
        return None
    if t in ("enter", "esc"):
        return t
    c = t.lower()
    if c in (";", ",", "w"):
        return "up"
    if c in (".", "/", "s"):
        return "down"
    return None


def _wait_key(kb):
    """Block until a key is pressed; return its _norm() token."""
    while True:
        kb.tick()
        t = _norm(kb.get_key())
        if t is not None:
            return t
        time.sleep_ms(40)


# --------------------------------------------------------------- screens

def _top_menu(kb):
    """Return 'scan', 'clear', or None (ESC -> exit to launcher)."""
    opts = ["Scan & connect", "Clear saved WiFi"]
    cur = 0
    while True:
        _draw_chrome("WiFi Setup", ";/,/W/S move   Enter=ok   ESC=back")
        row_h = 24
        start_y = _CONTENT_TOP + 16
        for i, label in enumerate(opts):
            y = start_y + i * row_h
            sel = (i == cur)
            if sel:
                _LCD.fillRect(8, y - 2, _W - 16, row_h - 4, _DARK)
                _LCD.fillRect(8, y - 2, 3, row_h - 4, _ORANGE)
            _text(label, 22, y + 3,
                  _CREAM if sel else _GRAY_MID,
                  _DARK if sel else _BLACK, 1)
        d = _menu_intent(_wait_key(kb))
        if d == "up":
            cur = (cur - 1) % len(opts)
        elif d == "down":
            cur = (cur + 1) % len(opts)
        elif d == "enter":
            return "scan" if cur == 0 else "clear"
        elif d == "esc":
            return None


def _signal_bars(rssi):
    if not isinstance(rssi, int):
        return ""
    if rssi >= -55:
        return "|||"
    if rssi >= -70:
        return "|| "
    return "|  "


def _is_open(authmode):
    try:
        return int(authmode) == 0
    except Exception:
        return False


def _scan_networks():
    """Return a list of {ssid, rssi, open}, best-RSSI-per-SSID, sorted
    strongest first. Empty list on any failure."""
    try:
        import network
        sta = network.WLAN(network.STA_IF)
        if not sta.active():
            sta.active(True)
        # Abort any in-flight connect attempt the boot wifi_event.connect()
        # left running in the background. While the STA is busy trying to
        # associate, sta.scan() returns an empty list (and can block on
        # some builds), so the user would see "no networks" even in a
        # room full of APs. Disconnecting first makes scan behave.
        try:
            sta.disconnect()
            time.sleep_ms(300)
        except Exception:
            pass
        seen = {}
        for row in sta.scan():
            # ESP32 MicroPython scan tuple:
            #   (ssid, bssid, channel, rssi, authmode, hidden)
            try:
                ssid = row[0]
                if isinstance(ssid, bytes):
                    ssid = ssid.decode("utf-8", "replace")
                rssi = row[3]
                authmode = row[4] if len(row) > 4 else 1
            except Exception:
                continue
            if not ssid:
                continue
            rssi = rssi if isinstance(rssi, int) else -100
            prev = seen.get(ssid)
            if prev is None or rssi > prev["rssi"]:
                seen[ssid] = {"ssid": ssid, "rssi": rssi, "open": _is_open(authmode)}
        return sorted(seen.values(), key=lambda d: d["rssi"], reverse=True)
    except Exception as e:
        print("wifi_setup: scan failed:", e)
        return []


def _scan_and_pick(kb):
    """Scan, let the user pick a network. Returns (ssid, is_open) or
    None on cancel / nothing found."""
    _draw_chrome("WiFi Setup", "scanning...")
    nets = _scan_networks()
    if not nets:
        _text("No networks found", 10, _CONTENT_TOP + 28, _GRAY_MID, _BLACK, 1)
        _text("ESC to go back", 10, _CONTENT_TOP + 48, _GRAY_MID, _BLACK, 1)
        while True:
            if _menu_intent(_wait_key(kb)) == "esc":
                return None
    nets = nets[:16]  # cap so a huge scan doesn't make scrolling silly
    cur = 0
    top = 0
    row_h = (_CONTENT_BOTTOM - _CONTENT_TOP) // _MAX_LIST_ROWS
    while True:
        _draw_chrome("Pick network", ";/,/W/S move   Enter=ok   ESC=back")
        for i in range(_MAX_LIST_ROWS):
            idx = top + i
            if idx >= len(nets):
                break
            net = nets[idx]
            y = _CONTENT_TOP + i * row_h
            sel = (idx == cur)
            if sel:
                _LCD.fillRect(6, y, _W - 12, row_h - 1, _DARK)
            _text(">" if sel else " ", 8, y + 1, _ORANGE, _DARK, 1)
            lock = " " if net["open"] else "*"
            label = _truncate(net["ssid"], _W - 80)
            _text(lock + " " + label, 22, y + 1,
                  _CREAM if sel else _GRAY_MID,
                  _DARK if sel else _BLACK, 1)
            bars = _signal_bars(net["rssi"])
            if bars:
                _text(bars, _W - 10 - _LCD.textWidth(bars), y + 1,
                      _ORANGE if sel else _GRAY_MID,
                      _DARK if sel else _BLACK, 1)
        d = _menu_intent(_wait_key(kb))
        if d == "up":
            if cur > 0:
                cur -= 1
            if cur < top:
                top = cur
        elif d == "down":
            if cur < len(nets) - 1:
                cur += 1
            if cur >= top + _MAX_LIST_ROWS:
                top = cur - _MAX_LIST_ROWS + 1
        elif d == "enter":
            n = nets[cur]
            return (n["ssid"], n["open"])
        elif d == "esc":
            return None


def _password_input(kb, ssid):
    """Type a password (masked). Returns the string, or None on ESC."""
    pw = []
    while True:
        _draw_chrome("Password", "Enter=save   Backspace=del   ESC=back")
        _text("Network:", 10, _CONTENT_TOP, _GRAY_MID, _BLACK, 1)
        _text(_truncate(ssid, _W - 20), 10, _CONTENT_TOP + 14, _CREAM, _BLACK, 1)
        field_y = _CONTENT_TOP + 42
        _LCD.fillRect(8, field_y, _W - 16, 22, _DARK)
        # Show the password in the clear -- masked '*' entry is nearly
        # unusable on this tiny screen with no feedback. It's a personal
        # device the user is holding, so shoulder-surfing isn't the
        # threat here; usability is.
        if pw:
            _text("".join(pw), 14, field_y + 5, _ORANGE, _DARK, 1)
        else:
            _text("(type password)", 14, field_y + 5, _GRAY_MID, _DARK, 1)
        t = _wait_key(kb)
        if t == "esc":
            return None
        elif t == "enter":
            return "".join(pw)
        elif t == "del":
            if pw:
                pw.pop()
        elif t is not None and len(t) == 1 and len(pw) < 63:
            pw.append(t)


def _try_connect(ssid, password, timeout_ms=12000):
    """Connect to (ssid, password) directly and report the result.
    Does NOT touch /flash/wifi.json -- the caller saves only on
    success. Mirrors wifi_event.connect()'s shape."""
    import network
    sta = network.WLAN(network.STA_IF)
    if not sta.active():
        sta.active(True)
    if sta.isconnected():
        sta.disconnect()
    t0 = time.ticks_ms()
    try:
        sta.connect(ssid, password)
    except Exception as e:
        return {"ok": False, "err": "connect call failed: {}".format(e)}
    while not sta.isconnected():
        if time.ticks_diff(time.ticks_ms(), t0) > timeout_ms:
            return {"ok": False, "err": "no IP within {}ms".format(timeout_ms)}
        time.sleep_ms(200)
    try:
        ip = sta.ifconfig()[0]
    except Exception:
        ip = "?"
    return {"ok": True, "ip": ip}


def _result(kb, ok, title, detail):
    """Show a full-screen result. Returns 'proceed' (Enter) or 'back'
    (ESC) so the caller can decide whether to reset or return to the
    menu."""
    _draw_chrome("WiFi Setup", "Enter=reboot   ESC=back")
    _text(title, 10, _CONTENT_TOP, _GREEN if ok else _RED, _BLACK, 2)
    _text(_truncate(detail, _W - 20), 10, _CONTENT_TOP + 32, _CREAM, _BLACK, 1)
    while True:
        t = _wait_key(kb)
        if t == "enter":
            return "proceed"
        if t == "esc":
            return "back"


def _save_and_test(kb, ssid, password):
    """Test-connect with the given creds; on success persist them.
    Returns 'proceed' or 'back' from the result screen."""
    _draw_chrome("WiFi Setup", "testing connection...")
    _text("Connecting to:", 10, _CONTENT_TOP, _GRAY_MID, _BLACK, 1)
    _text(_truncate(ssid, _W - 20), 10, _CONTENT_TOP + 14, _CREAM, _BLACK, 1)
    res = _try_connect(ssid, password)
    if res.get("ok"):
        try:
            wifi_event.save_config(ssid, password)
        except Exception as e:
            return _result(kb, False, "Save failed", str(e))
        return _result(kb, True, "Connected!", "IP: " + str(res.get("ip", "?")))
    return _result(kb, False, "Could not connect", str(res.get("err", "unknown")))


def _clear_flow(kb):
    wifi_event.clear_config()
    return _result(kb, True, "Cleared", "Saved WiFi removed")


def run():
    _set_font()
    # Debounce the launch keypress so selecting this app from the
    # launcher doesn't land as the first menu navigation.
    time.sleep_ms(400)
    try:
        kb = MatrixKeyboard()
        while True:
            choice = _top_menu(kb)
            if choice is None:
                break  # ESC -> exit to launcher
            if choice == "scan":
                picked = _scan_and_pick(kb)
                if picked is None:
                    continue
                ssid, is_open = picked
                password = "" if is_open else _password_input(kb, ssid)
                if password is None:
                    continue
                if _save_and_test(kb, ssid, password) == "back":
                    continue  # let them retry without rebooting
                break  # -> reset
            elif choice == "clear":
                _clear_flow(kb)
                break  # -> reset
    finally:
        # Match the other apps' exit protocol: clear, brief pause,
        # soft-reboot back to the launcher.
        try:
            _LCD.fillScreen(_BLACK)
        except Exception as e:
            print("wifi_setup: clear warning:", e)
        time.sleep_ms(200)
        machine.reset()


# UIFlow's launcher invokes apps via __import__, which runs the module
# body -- so a bare run() at the bottom is the entrypoint (same as the
# other apps in the bundle).
run()
