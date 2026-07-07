"""Switch to the stock UIFlow home screen (bidirectional, reversible).

Sets NVS ``uiflow.boot_option = 1`` and reboots. boot_option=1 boots
UIFlow's stock launcher -- the device's original home screen, which
also lists the apps under /flash/apps/. To come back to the Claude
launcher, run "switch claude" from that home screen (it sets
boot_option=2, which runs /flash/main.py).

Why toggle NVS instead of deleting /flash/main.py: deleting main.py
while boot_option is still 2 leaves the device with nothing to run,
and it boots to a black screen. Toggling boot_option is the correct,
reversible switch -- nothing is deleted, so either side can switch
back at any time.

NVS write follows the uiflow2_nvs reference: erase_key then set_u8.
UIFlow's startup reads boot_option as u8; a blob/str-tagged value
would make it boot-loop.

UI/exit conventions match the other apps in the bundle.
"""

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

_TARGET = 1  # boot_option value: 1 = UIFlow launcher (stock home)


def _set_font():
    try:
        _LCD.setFont(_LCD.FONTS.DejaVu9)
    except Exception as e:
        print("switch_uiflow: setFont fallback:", e)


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


def _is_enter(k):
    if isinstance(k, int):
        return k in (0x0A, 0x0D)
    if isinstance(k, str) and k:
        return k[0] in ("\r", "\n")
    return False


def _is_esc(k):
    if isinstance(k, int):
        return k == 0x1B
    if isinstance(k, str) and k:
        return k[0] == "\x1b"
    return False


def _set_boot_option(value):
    import esp32
    nvs = esp32.NVS("uiflow")
    try:
        nvs.erase_key("boot_option")
    except Exception:
        pass
    nvs.set_u8("boot_option", value)
    nvs.commit()


def run():
    _set_font()
    # Debounce the launch keypress so selecting this app from the
    # launcher doesn't land as the confirmation.
    time.sleep_ms(400)
    try:
        _draw_chrome("Switch to UIFlow", "Enter=confirm   ESC=cancel")
        _text("Reboot into the stock UIFlow", 10, 30, _CREAM, _BLACK, 1)
        _text("home screen?", 10, 44, _CREAM, _BLACK, 1)
        _text("Reversible: run 'switch claude'", 10, 68, _GRAY_MID, _BLACK, 1)
        _text("from the UIFlow home to return.", 10, 82, _GRAY_MID, _BLACK, 1)

        kb = MatrixKeyboard()
        confirmed = False
        while True:
            kb.tick()
            k = kb.get_key()
            if _is_enter(k):
                confirmed = True
                break
            if _is_esc(k):
                break
            time.sleep_ms(40)

        if confirmed:
            try:
                _set_boot_option(_TARGET)
            except Exception as e:
                print("switch_uiflow: set boot_option:", e)
            _draw_chrome("Switch to UIFlow", "rebooting...")
            _text("Switching -- rebooting now.", 10, 60, _ORANGE, _BLACK, 1)
            time.sleep_ms(800)
        # else: cancelled -> reset back to the current launcher
    finally:
        try:
            _LCD.fillScreen(_BLACK)
        except Exception as e:
            print("switch_uiflow: clear warning:", e)
        time.sleep_ms(200)
        machine.reset()


# The launcher invokes apps via __import__, which runs the module body
# -- so a bare run() at the bottom is the entrypoint (same as the other
# apps in the bundle).
run()
