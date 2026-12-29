"""Names of the processor and graphics cards, short enough to read at a glance."""

import os
import re
import shlex

VENDORS = (("NVIDIA", "NVIDIA"), ("Advanced Micro Devices", "AMD"), ("AMD", "AMD"), ("Intel", "Intel"))
GRAPHICS_CLASSES = ("VGA compatible controller", "3D controller", "Display controller")


def clean_processor(name):
    name = re.sub(r"\((R|TM|r|tm)\)|®|™", "", name)
    name = re.sub(r"@.*$", " ", name)  # clock speed
    name = re.sub(r"\b\d+(st|nd|rd|th) Gen\b", " ", name)
    name = re.sub(r"\b(w/|with) .*Graphics.*$", " ", name)
    name = re.sub(r"\b[\w-]+-Core Processor\b|\bCPU\b|\bProcessor\b", " ", name)
    return " ".join(name.split())


def processor():
    """(name, number of cores); the number is 0 if it is unknown."""
    name, cores, package = "", set(), "0"
    try:
        with open("/proc/cpuinfo") as f:
            for line in f:
                key, _, value = line.partition(":")
                key, value = key.strip(), value.strip()
                if key == "model name" and not name:
                    name = clean_processor(value)
                elif key == "physical id":
                    package = value
                elif key == "core id":
                    cores.add((package, value))
    except OSError:
        pass
    return name or os.uname().machine, len(cores)


def graphics(lspci_output):
    """Card names from the output of 'lspci -mm'."""
    cards = []
    for line in lspci_output.splitlines():
        try:
            fields = [f for f in shlex.split(line)[1:] if not re.fullmatch(r"-[rp]\w+", f)]
        except ValueError:
            continue
        if len(fields) < 3 or fields[0] not in GRAPHICS_CLASSES:
            continue
        vendor = next((short for long, short in VENDORS if long in fields[1]),
                      re.sub(r",? (Inc|Corporation|Corp|Ltd)\b\.?", "", fields[1]))
        device = fields[2]
        marketing = re.search(r"\[([^\]]+)\]\s*$", device)
        if marketing:
            device = marketing.group(1)
        elif re.fullmatch(r"Device [0-9a-fA-F]{4}", device):
            device = "graphics"  # newer than the list of known devices
        cards.append(device if device.startswith(vendor) else f"{vendor} {device}")
    return cards
