"""Connect to the event WiFi network on boot.

This module hardcodes the SSID and password for a SPECIFIC EVENT
network. It is **not** a leaked credential — the AP is publicly
broadcast at the venue, the password is the published handout, and
the bundle ships with both baked in so attendees don't have to type
anything to get on the network.

The credentials below are intentionally part of the public repo for
the event-bundle case. To use this bundle elsewhere:

  - Replace ``SSID`` / ``PASSWORD`` with your own, OR
  - Remove the ``wifi_event.connect_with_splash(...)`` call from
    ``main.py`` to disable the auto-connect entirely.

The module deliberately does NOT touch NVS. UIFlow's startup reads
WiFi creds from NVS keys (``ssid0``, ``pswd0``, ``net_mode``,
etc.); we set ``boot_option=2`` to bypass UIFlow's launcher, so
those keys may or may not be honored depending on UIFlow's exact
boot path. Doing the connect in pure Python from our own ``main.py``
is deterministic regardless of that.
"""

# --- EVENT WIFI ---------------------------------------------------------
# Public broadcast at the venue. Replace for use elsewhere.
SSID = "cardputer"
PASSWORD = "cardconnect"
# -----------------------------------------------------------------------

# How long to wait for an IP before giving up. The venue network is
# 2.4 GHz; on a fresh boot the WLAN chip needs a few seconds to scan
# and associate. 8 s is generous without being annoying if the
# network isn't actually present (e.g. running this code at home).
CONNECT_TIMEOUT_MS = 8000


# --- USER WIFI CONFIG ----------------------------------------------------
# Optional override of the event defaults above. The WiFi Setup app
# (apps/wifi_setup.py) writes /flash/wifi.json from the device; at
# connect() time we prefer those credentials and fall back to the
# event SSID/PASSWORD when the file is missing or unreadable. Kept in
# pure Python (no NVS) for the same deterministic-boot reason the rest
# of this module avoids NVS.
_CONFIG_PATH = "/flash/wifi.json"


def load_config():
    """Return {"ssid", "password"} from /flash/wifi.json, or None.

    None if the file is missing, unreadable, or doesn't validate.
    Never raises -- a missing or corrupt file simply means "use the
    event defaults". An open network is stored with an empty password.
    """
    try:
        import json
        with open(_CONFIG_PATH, "r") as f:
            data = json.load(f)
        ssid = data.get("ssid")
        password = data.get("password")
        if isinstance(ssid, str) and isinstance(password, str) and ssid:
            return {"ssid": ssid, "password": password}
    except Exception:
        pass
    return None


def save_config(ssid, password):
    """Persist user WiFi credentials to /flash/wifi.json (overwrite)."""
    import json
    with open(_CONFIG_PATH, "w") as f:
        json.dump({"ssid": ssid, "password": password}, f)


def clear_config():
    """Delete the user WiFi config if present. Idempotent."""
    try:
        import os
        os.remove(_CONFIG_PATH)
    except OSError:
        pass


def connect(timeout_ms=CONNECT_TIMEOUT_MS):
    """Try to connect to the event WiFi. Returns a status dict.

    On success:
      {"ok": True, "ssid": <str>, "ip": <str>, "rssi": <int|None>,
       "elapsed_ms": <int>}

    On failure:
      {"ok": False, "ssid": <str>, "err": <str>, "elapsed_ms": <int>}

    Idempotent: if the STA is already connected (e.g. retried after
    a soft reboot that didn't drop the link), returns success
    immediately without re-connecting.
    """
    import network
    import time

    # Prefer user-saved credentials (/flash/wifi.json, written by the
    # WiFi Setup app) over the event defaults baked in above.
    cfg = load_config()
    ssid = cfg["ssid"] if cfg else SSID
    password = cfg["password"] if cfg else PASSWORD

    sta = network.WLAN(network.STA_IF)
    if not sta.active():
        sta.active(True)

    if sta.isconnected():
        info = sta.ifconfig()
        return {
            "ok": True,
            "ssid": ssid,
            "ip": info[0],
            "rssi": _safe_rssi(sta),
            "elapsed_ms": 0,
        }

    t0 = time.ticks_ms()
    try:
        sta.connect(ssid, password)
    except Exception as e:
        return {
            "ok": False,
            "ssid": ssid,
            "err": "connect call failed: {}".format(e),
            "elapsed_ms": time.ticks_diff(time.ticks_ms(), t0),
        }

    while not sta.isconnected():
        if time.ticks_diff(time.ticks_ms(), t0) > timeout_ms:
            return {
                "ok": False,
                "ssid": ssid,
                "err": "no IP within {}ms".format(timeout_ms),
                "elapsed_ms": time.ticks_diff(time.ticks_ms(), t0),
            }
        time.sleep_ms(200)

    info = sta.ifconfig()
    return {
        "ok": True,
        "ssid": SSID,
        "ip": info[0],
        "rssi": _safe_rssi(sta),
        "elapsed_ms": time.ticks_diff(time.ticks_ms(), t0),
    }


def is_connected():
    """Lightweight query for code that wants to render a status pip
    without re-attempting the connect. Returns True iff the STA
    currently reports an active link."""
    try:
        import network
        return network.WLAN(network.STA_IF).isconnected()
    except Exception:
        return False


def _safe_rssi(sta):
    """``sta.status('rssi')`` is supported on most builds but not
    universally. Wrap so a missing implementation doesn't crash the
    caller."""
    try:
        return sta.status("rssi")
    except Exception:
        return None
