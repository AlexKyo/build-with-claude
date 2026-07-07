#!/usr/bin/env python3
"""Manual end-to-end test of the cc_approve round-trip (no Claude Code).

Make sure 'cc approve' is OPEN on the device (showing "waiting for
Claude Code..."), then run this. It sends a fake tool prompt, waits up
to 60 s for your Y/N on the device, and prints what came back.

Usage:
    python cc_approve_test.py [tool] [hint]
    python cc_approve_test.py Bash "rm -rf ./build/"
"""

import json
import os
import sys
import time

import serial
from serial.tools import list_ports


def find_port():
    ov = os.environ.get("CC_APPROVE_PORT")
    if ov:
        return ov
    for p in list_ports.comports():
        if getattr(p, "vid", None) == 0x303A:
            return p.device
    return None


def main():
    port = find_port()
    if not port:
        print("no Cardputer port found")
        sys.exit(1)
    tool = sys.argv[1] if len(sys.argv) > 1 else "Bash"
    hint = sys.argv[2] if len(sys.argv) > 2 else "rm -rf ./build/"
    print("opening", port, "— device should show the prompt; press Y or N")
    with serial.Serial(port, 115200, timeout=1.0) as s:
        s.reset_input_buffer()
        msg = json.dumps({"tool": tool, "hint": hint})
        print("sent:", msg)
        s.write((msg + "\n").encode())
        t0 = time.time()
        while time.time() - t0 < 60:
            line = s.readline().decode("utf-8", "replace").strip()
            if not line:
                continue
            print("  device:", repr(line))
            try:
                obj = json.loads(line)
            except Exception:
                continue
            if "decision" in obj:
                print(">>> DECISION:", obj["decision"])
                return
        print("timeout — no decision (did you press Y/N on the device?)")


if __name__ == "__main__":
    main()
