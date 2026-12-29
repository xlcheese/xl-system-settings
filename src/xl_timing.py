"""The --timing option: says what the program is doing while it starts.

A second thread watches the first one, and shows what it was busy with
whenever the window stops responding for longer than HANG seconds.
"""

import sys
import threading
import time
import traceback

HANG = 0.7
START = time.monotonic()
enabled = False
last_beat = START
last_step = "starting"


def step(text):
    global last_step
    last_step = text
    if enabled:
        print(f"[{time.monotonic() - START:6.2f}s] {text}", file=sys.stderr, flush=True)


def enable():
    global enabled
    enabled = True
    main = threading.main_thread().ident

    def watch():
        while True:
            time.sleep(0.1)
            beat = last_beat
            if time.monotonic() - beat < HANG:
                continue
            stack = traceback.extract_stack(sys._current_frames().get(main))[-4:]
            print(f"[{time.monotonic() - START:6.2f}s] not responding; last step: {last_step}\n"
                  + "".join(f"           {f.filename}:{f.lineno} {f.name}\n" for f in stack),
                  end="", file=sys.stderr, flush=True)
            while last_beat == beat:
                time.sleep(0.05)
            print(f"[{time.monotonic() - START:6.2f}s] responding again after "
                  f"{last_beat - beat:.2f} seconds", file=sys.stderr, flush=True)
    threading.Thread(target=watch, daemon=True).start()


def beat():
    """Call this regularly from the main loop."""
    global last_beat
    last_beat = time.monotonic()
    return True
