#!/usr/bin/env python3
"""Claude Code PreToolUse hook -> Cardputer-Adv physical approval key.

Installed as a PreToolUse hook (see settings.json snippet below).
Before Bash/Write/Edit it sends the tool call to the device app
apps/cc_approve.py over USB-serial; the user presses Y/N on the
device; this hook returns a permissionDecision (allow/deny).

Device unreachable / no answer -> FALLS THROUGH (no permissionDecision),
so Claude Code's normal permission prompt still handles it. The device
is an overlay gate, not a hard requirement. Set FAIL_CLOSED=True to
deny instead when the device is unreachable.

Run via a python that has pyserial (the m5-onboard venv does):
    /Users/alexqiao/.cache/m5-onboard-venv/bin/python cc_device_approve.py

settings.json snippet (project .claude/settings.json or ~/.claude/settings.json):
{
  "hooks": {
    "PreToolUse": [
      { "matcher": "Bash|Write|Edit",
        "hooks": [ { "type": "command",
                     "command": "/Users/alexqiao/.cache/m5-onboard-venv/bin/python /Users/alexqiao/build-with-claude/buddy/scripts/cc_device_approve.py",
                     "timeout": 90 } ] }
    ]
  }
}
"""

import json
import os
import sys
import time

try:
    import serial
    from serial.tools import list_ports
except ImportError:
    # No pyserial in this interpreter -> can't gate. Fall through.
    sys.stderr.write("cc_device_approve: pyserial missing; falling through\n")
    sys.exit(0)

BAUD = 115200
WAIT_S = 60.0         # how long to wait for a keypress on the device
FAIL_CLOSED = False   # True = deny if device unreachable; False = fall through


def _find_port():
    ov = os.environ.get("CC_APPROVE_PORT")
    if ov:
        return ov
    for p in list_ports.comports():
        if getattr(p, "vid", None) == 0x303A:  # Espressif native USB
            return p.device
    return None


def _hint_for(tool, ti):
    if tool == "Bash":
        return ti.get("command", "")
    if tool in ("Write", "Edit", "Read"):
        return ti.get("file_path", "")
    try:
        return json.dumps(ti)[:80]
    except Exception:
        return str(ti)[:80]


def _ask_device(tool, hint):
    """Return 'approve' | 'deny' | None (None = unreachable / no answer)."""
    port = _find_port()
    if not port:
        return None
    try:
        with serial.Serial(port, BAUD, timeout=1.0) as s:
            s.reset_input_buffer()
            msg = json.dumps({"tool": tool, "hint": hint[:120]}) + "\n"
            s.write(msg.encode())
            t0 = time.time()
            while time.time() - t0 < WAIT_S:
                line = s.readline().decode("utf-8", "replace").strip()
                if not line:
                    continue
                try:
                    d = json.loads(line).get("decision")
                except Exception:
                    continue
                if d in ("approve", "deny"):
                    return d
            return None
    except (OSError, serial.SerialException) as e:
        sys.stderr.write("cc_device_approve: device error: {}\n".format(e))
        return None


def _emit(permission_decision, reason):
    json.dump({
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": permission_decision,
            "permissionDecisionReason": reason,
        }
    }, sys.stdout)


def main():
    # Opt-in: only contact the device when CC_APPROVE is set in the
    # environment. Without it the hook is inert (falls through to normal
    # Claude Code permission), so it's safe to install globally and it
    # only takes effect in sessions where you exported CC_APPROVE=1
    # (with the cc_approve app open on the device).
    if not os.environ.get("CC_APPROVE"):
        return
    try:
        payload = json.load(sys.stdin)
    except Exception:
        payload = {}
    tool = payload.get("tool_name", "")
    ti = payload.get("tool_input", {}) or {}

    decision = _ask_device(tool, _hint_for(tool, ti))
    if decision == "approve":
        _emit("allow", "Approved on Cardputer")
    elif decision == "deny":
        _emit("deny", "Denied on Cardputer")
    elif FAIL_CLOSED:
        _emit("deny", "Cardputer approval key unreachable")
    else:
        # Fall through: exit 0 with no JSON -> normal Claude Code permission.
        sys.stderr.write("cc_device_approve: no device decision; falling through\n")


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        # Never emit partial JSON; fall through on unexpected failure.
        sys.stderr.write("cc_device_approve: internal error: {}\n".format(e))
        sys.exit(0)
