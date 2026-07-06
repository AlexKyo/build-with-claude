# WiFi Setup feature for the Cardputer-Adv buddy bundle

**Date:** 2026-07-06
**Status:** Approved (design), proceeding to implementation plan
**Scope:** Single, self-contained feature — add an on-device WiFi setup app + make boot connect read saved creds.

## Problem

The buddy bundle hardcodes event-WiFi credentials (`SSID = "cardputer"`, `PASSWORD = "cardconnect"`) at the top of `buddy/device/wifi_event.py`. To connect the device to their own network, a user must edit source and re-push. The user wants an **on-device feature** to set their own WiFi without touching a laptop.

## Goal

A launcher menu app **"WiFi Setup"** that lets the user scan for networks, pick one, enter a password, and persist it to `/flash/`. On every subsequent boot the device connects to that network automatically. Delivered as a single new `.py` plus a small edit to `wifi_event.py` — pushed over USB, no re-flash.

## Non-goals (YAGNI)

- Multiple saved networks / roaming list.
- Hidden (non-broadcast) SSID manual entry (decided in brainstorming).
- Static IP / gateway / DNS configuration.
- WPA2-Enterprise (802.1X).

## Architecture

Two decoupled changes:

1. **New app** `buddy/device/apps/wifi_setup.py` — self-contained, follows the `hello_cardputer.py` pattern (inlined palette, `MatrixKeyboard` polled at ~40 ms, exit via `machine.reset()`). Writes `/flash/wifi.json`.
2. **Modify** `buddy/device/wifi_event.py` — resolve credentials from `/flash/wifi.json` at `connect()` time if present; otherwise fall back to the existing event defaults. Add `load_config() / save_config() / clear_config()` helpers.

**Rationale:** the boot connect flow (`main.py:464` `_connect_wifi_with_splash()` → `wifi_event.connect()`) stays untouched. A plain JSON file is trivial to inspect and remove. The app integrates with the existing launcher for free because `main.py` auto-discovers anything in `/flash/apps/`.

## Storage format

`/flash/wifi.json`:

```json
{"ssid": "<string>", "password": "<string>"}
```

Single network; each save overwrites. Deleting the file reverts to event-default behaviour.

## `wifi_event.py` changes

- Add `load_config()` → `dict | None` (read `/flash/wifi.json`; return `None` if missing or invalid JSON).
- Add `save_config(ssid, password)` and `clear_config()` (used by the app).
- In `connect()`: resolve `(ssid, password) = load_config() or (SSID, PASSWORD)`; pass those to `sta.connect()` and into the returned `"ssid"` field.
- Leave `CONNECT_TIMEOUT_MS`, the idempotent `isconnected()` short-circuit, `is_connected()`, and `_safe_rssi()` unchanged.
- No NVS writes (the existing module deliberately stays pure-Python for determinism; `boot_option=2` already bypasses UIFlow's launcher).

## App: `wifi_setup.py`

Launcher entry **"WiFi Setup"**. Flow:

- **Top menu:** `① Scan & connect` / `② Clear saved WiFi` (ESC or `q` → exit to launcher via `machine.reset()`).
- **① Scan & connect:**
  1. Scan (`network.WLAN(STA_IF).scan()`), show "Scanning…" first (scan blocks ~1–3 s).
  2. Scrollable list of results, sorted by RSSI desc and de-duplicated by SSID. `↑/↓` move, `Enter` select, `ESC` back. Each row: SSID (truncated with ellipsis if > screen width), signal pip, lock icon if encrypted.
  3. If the selected network auth mode is OPEN → skip password, go to save.
  4. Otherwise password input: masked `*`, `Backspace` deletes, `Enter` confirms, `ESC` back to list. (Optional: momentarily show the last typed char.)
  5. Save → `wifi_event.save_config(ssid, password)` → test connect (~8 s, reuse `wifi_event.connect()`) → show **Success + IP** or **Failure + reason**.
  6. `Enter` → `machine.reset()` (reboots into launcher, reconnects with the new creds).
- **② Clear saved WiFi:** `wifi_event.clear_config()` (delete `/flash/wifi.json`), show "Cleared", `Enter` → reset.

## UI conventions (match `hello_cardputer.py`)

240×135 landscape. Palette inlined: `BLACK`, `ORANGE 0xCC785C`, `CREAM 0xF0EEE6`, `DARK 0x1F1F1F`, `GRAY_MID 0x777777`. Font `DejaVu9`. 20 px DARK header + 1 px ORANGE hairline at y=20; content area; bottom hint strip. Centre text via `_LCD.textWidth(...)`.

## Keyboard

`MatrixKeyboard` from `hardware`: `kb.tick()` + `kb.get_key()` at ~40 ms. `get_key()` returns `int` ASCII for printables, `0x0D` Enter, `0x1B` ESC; Backspace code to be verified on device. Debounce the launch keypress 400 ms (same as the other apps).

## Exit

`machine.reset()` in a `finally` block (clear screen first) — identical protocol to `hello`/`snake`; soft-reboots back into the launcher.

## Error handling

- Scan fails or returns nothing → "No networks found", back to top menu.
- Connect timeout / auth failure → show reason, offer retry or back.
- File write/read error → toast, do not crash.
- Invalid JSON on load → treat as no config (log, ignore).

## Verification

1. Push with the venv interpreter `~/.cache/m5-onboard-venv/bin/python` via `buddy/scripts/push.py --files apps/wifi_setup.py buddy/device/wifi_event.py --port <PORT>` (port was `/dev/cu.usbmodem101`; re-verify with `detect.py`). No re-flash.
2. On device: open **WiFi Setup** → Scan → pick home WiFi → type password → see **Success + IP**.
3. Reboot the device → confirm launcher chrome shows **Connected · IP** for the home network.
4. `tail_serial.py` to confirm the connect log line.
5. **Clear saved WiFi** → confirm the device reverts to the event-default / offline behaviour.

## Risks / gotchas

- **Keyboard symbol entry:** SSIDs/passwords commonly need digits and `. _ -`. Confirm `get_key()` yields these as expected via the Cardputer's Fn layer; adjust the printable filter if needed.
- **Long SSIDs** on a 240 px screen → truncate with ellipsis in the list rows.
- **STA + BLE coexistence:** Claude Buddy runs a BLE peripheral; WiFi STA also uses 2.4 GHz. ESP32-S3 supports STA + BLE concurrently — verify Claude Buddy still pairs after WiFi comes up.
- **Scan blocks the loop** ~1–3 s; draw "Scanning…" before calling `scan()`.

## Files touched

- **NEW** `buddy/device/apps/wifi_setup.py`
- **MODIFY** `buddy/device/wifi_event.py` (add config helpers; use config in `connect()`)
- **No change** to `main.py` — boot flow unchanged.
