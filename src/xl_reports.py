#!/usr/bin/python3
"""Print Mint's current system reports as JSON. Runs as its own process,
because the reports are separate scripts that can be slow or fail."""

import contextlib
import json
import os
import sys

sys.excepthook = sys.__excepthook__  # see xl-system-settings.py
sys.path.insert(0, "/usr/lib/linuxmint/mintreport")


def main():
    import gi
    gi.require_version("Gtk", "3.0")
    from gi.repository import Gio
    from common import INFO_DIR, InfoReportContainer
    ignored = Gio.Settings(schema_id="com.linuxmint.report").get_strv("ignored-reports")
    found = []
    for name in sorted(os.listdir(INFO_DIR)):
        uuid = name.split("_")[-1]
        if uuid in ignored:
            continue
        try:
            report = InfoReportContainer(uuid, os.path.join(INFO_DIR, name)).instance
            if report.is_pertinent():
                found.append(str(report.title))
        except Exception as e:
            print(f"Report {name} failed: {e}", file=sys.stderr)
    return found


if __name__ == "__main__":
    with contextlib.redirect_stdout(sys.stderr):
        reports = main()
    print(json.dumps(reports))
