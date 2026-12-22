#!/usr/bin/env python3
"""The figure of the samples of a drift (spec 013b, evidence E5) or of a fault (spec 013c): the Deployment's replicas, ready and available replicas against the seconds after the injection (a
drift) or from the first sample (a fault), one panel per run, drawn from the `samples.csv` and the `events.jsonl` that the runner wrote. Nothing is typed by hand (constitution principle VII).

  plot_samples.py --out FILE --title TEXT RUN_DIR [RUN_DIR ...]

The layout is data (`layout`), the drawing is `render` (Pillow, no other library). The figure carries no date: the same data give the same file.
"""
import argparse
import csv
import datetime
import json
import os
import pathlib
import sys

WIDTH, TOP, PANEL = 1000, 64, 330
LEFT, RIGHT, UP, DOWN = 78, 28, 44, 56
SERIES = (("replicas", "replicas wanted", (31, 119, 180), 4), ("ready", "ready", (44, 160, 44), 3), ("available", "available", (214, 39, 40), 2))
PODS = ("status_replicas", "pods that exist", (230, 120, 20), 1)
MARKS = {"drift_detected": "detected", "manual_action": "manual action", "drift_corrected": "corrected"}
FAULTS = ("bad-image", "invalid-manifest", "api-outage")
FAULT_MARKS = {"change_detected": "change detected", "apply_finished": "sync finished", "fault_reported": "fault reported", "outage_started": "control plane paused", "outage_ended": "control plane resumed",
               "manual_action": "manual action", "all_ready": "all ready"}
INTS = ("generation", "replicas", "status_replicas", "ready", "available", "updated", "call_ms")
FONTS = ["/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "/usr/share/fonts/dejavu/DejaVuSans.ttf"]


def seconds_of(ts):
    return datetime.datetime.strptime(ts, "%Y-%m-%dT%H:%M:%S.%fZ").replace(tzinfo=datetime.timezone.utc).timestamp()


def read_run(d):
    """(the rows of samples.csv with their numbers, the events of events.jsonl) of one run directory."""
    rows = []
    with open(os.path.join(d, "samples.csv"), newline="") as f:
        for r in csv.DictReader(f):
            row = dict(r)
            row["seconds"] = float(r["seconds"])
            for k in INTS:
                row[k] = int(r[k]) if r.get(k, "") != "" else None
            rows.append(row)
    events = []
    path = os.path.join(d, "events.jsonl")
    if os.path.isfile(path):
        with open(path) as f:
            events = [json.loads(line) for line in f if line.strip()]
    return rows, events


def series_of(scenario=""):
    """The series of a figure: a fault also draws the pods that exist (`status.replicas`), the one that a bad release leaves crash-looping next to the ready one."""
    return SERIES + (PODS,) if scenario in FAULTS else SERIES


def position(x, x_min, x_max, left, right):
    """Where `x` of the axis (seconds, from `x_min` to `x_max`) is drawn between the pixel columns `left` and `right`."""
    return left + (right - left) * (x - x_min) / (x_max - x_min)


def axis_label(scenario=""):
    return "seconds from the first sample" if scenario in FAULTS else "seconds after the injection"


def baseline_tag(rows, scenario=""):
    """The tag of the last row of a Deployment that exists for a drift (the runs end corrected, on the baseline); of the first for a fault (the Deployment is left with the new image in the window)."""
    present = [r for r in rows if r["state"] == "present"]
    if not present:
        return ""
    return present[0 if scenario in FAULTS else -1]["tag"]


def runs_of(rows, label_of):
    out, current = [], None
    for r in rows:
        label = label_of(r)
        if current and current[0] == label:
            current[2] = r["seconds"]
        elif label:
            current = [label, r["seconds"], r["seconds"]]
            out.append(current)
        else:
            current = None
    return [tuple(x) for x in out]


def layout(rows, events, scenario=""):
    if not rows:
        raise ValueError("a run without samples cannot be drawn")
    base = baseline_tag(rows, scenario)
    series = {name: [(r["seconds"], r[name]) for r in rows if r[name] is not None] for name, *_ in series_of(scenario)}
    bands = runs_of(rows, lambda r: "deployment absent" if r["state"] == "absent" else ("another image" if r["state"] == "present" and r["tag"] != base else None))
    bands.sort(key=lambda b: b[1])
    marks = []
    injected = next((e["ts"] for e in events if e["event"] == "drift_injected"), None)
    if scenario in FAULTS and rows[0].get("utc"):
        t0 = seconds_of(rows[0]["utc"]) - rows[0]["seconds"]
        at = {e["event"]: round(seconds_of(e["ts"]) - t0, 3) for e in reversed(events) if e["event"] in FAULT_MARKS}
        marks = sorted((x, FAULT_MARKS[name]) for name, x in at.items())
        if "outage_started" in at and "outage_ended" in at:
            bands.append(("control plane paused", at["outage_started"], at["outage_ended"]))
    elif injected:
        t0 = seconds_of(injected)
        marks = [(round(seconds_of(e["ts"]) - t0, 3), MARKS[e["event"]]) for e in events if e["event"] in MARKS]
    bands.sort(key=lambda b: b[1])
    top = max([v for pts in series.values() for _, v in pts] + [1])
    x_min = min([0.0] + [m[0] for m in marks] + [b[1] for b in bands if b[0] == "control plane paused"])
    return {"series": series, "bands": bands, "marks": marks, "x_min": x_min, "x_max": max([r["seconds"] for r in rows] + [m[0] for m in marks]), "y_max": top, "axis": axis_label(scenario)}


def ticks(x_max, n=5, x_min=0.0):
    """The ticks of the time axis, from its start `x_min` to its end `x_max`: (seconds, label); whole seconds for a span of ten seconds or more, tenths for a shorter one."""
    decimals = 0 if x_max - x_min >= 10 else 1
    return [(x_min + (x_max - x_min) * k / n, f"{x_min + (x_max - x_min) * k / n:.{decimals}f}") for k in range(n + 1)]


def text_x(x, right, wide):
    """Where the text of a mark or of a band begins: just right of its line, and no further right than `wide` pixels before the right edge of the panel."""
    return min(x + 3, right - wide)


def axis_ticks(lay):
    """The ticks of the panel of `lay`: from the start of its axis (the first sample, or the earliest mark or pause) to its end, which is at least a second."""
    return ticks(max(lay["x_max"], 1.0), x_min=lay.get("x_min", 0.0))


def drawn_marks(lay, rows=4):
    """(x, text, row) of the marks whose text is written: a mark that a band already names is not written twice, and the texts go on `rows` rows in turn so that marks close together do not overlap."""
    named = {b[0] for b in lay["bands"]}
    shown = [(x, text) for x, text in lay["marks"] if text not in named]
    return [(x, text, i % rows) for i, (x, text) in enumerate(shown)]


def panel_label(res):
    kept = {True: "yes", False: "no", None: "not observed"}[res["service_kept"]]
    return f"{res['treatment']}: {res['class']}, service kept: {kept}"


def font(size):
    from PIL import ImageFont
    for f in FONTS:
        if pathlib.Path(f).exists():
            return ImageFont.truetype(f, size)
    return ImageFont.load_default()


def render(panels, title, path):
    """One panel per run: step lines of the series (the fourth only for a fault), the bands where the image was another or the Deployment was gone, the marks of the events."""
    from PIL import Image, ImageDraw
    img = Image.new("RGB", (WIDTH, TOP + PANEL * len(panels)), (255, 255, 255))
    d = ImageDraw.Draw(img)
    small, mid, big = font(13), font(15), font(20)
    d.text((LEFT, 18), title, fill=(20, 20, 20), font=big)
    for i, (label, lay) in enumerate(panels):
        y0 = TOP + i * PANEL
        x_lo, x_hi, y_lo, y_hi = LEFT, WIDTH - RIGHT, y0 + UP, y0 + PANEL - DOWN
        x_min, x_max, y_max = lay.get("x_min", 0.0), max(lay["x_max"], 1.0), lay["y_max"] + 1

        def px(x):
            return position(x, x_min, x_max, x_lo, x_hi)

        def py(v):
            return y_hi - (y_hi - y_lo) * v / y_max

        d.text((LEFT, y0 + 8), label, fill=(20, 20, 20), font=mid)
        for name, a, b in lay["bands"]:
            fill = (252, 226, 226) if name == "another image" else (226, 226, 226)
            d.rectangle([px(a), y_lo, max(px(b), px(a) + 3), y_hi], fill=fill)
            d.text((text_x(px(a), x_hi, 100), y_lo + 2), name, fill=(120, 60, 60), font=small)
        d.rectangle([x_lo, y_lo, x_hi, y_hi], outline=(120, 120, 120))
        for v in range(0, int(y_max) + 1):
            d.line([x_lo - 4, py(v), x_lo, py(v)], fill=(120, 120, 120))
            d.text((x_lo - 24, py(v) - 7), str(v), fill=(60, 60, 60), font=small)
        for x, text in axis_ticks(lay):
            d.line([px(x), y_hi, px(x), y_hi + 4], fill=(120, 120, 120))
            d.text((px(x) - 12, y_hi + 7), text, fill=(60, 60, 60), font=small)
        d.text((x_lo + (x_hi - x_lo) // 2 - 90, y_hi + 28), lay.get("axis", axis_label()), fill=(60, 60, 60), font=small)
        drawn = [s for s in SERIES + (PODS,) if s[0] in lay["series"]]
        for name, text, colour, width in drawn:
            pts, line = lay["series"][name], []
            for j, (x, v) in enumerate(pts):
                if j:
                    line.append((px(x), py(pts[j - 1][1])))
                line.append((px(x), py(v)))
            if len(line) > 1:
                d.line(line, fill=colour, width=width)
        for x, _ in lay["marks"]:
            d.line([px(x), y_lo, px(x), y_hi], fill=(80, 80, 80), width=1)
        for x, text, row in drawn_marks(lay):
            d.text((text_x(px(x), x_hi, 150), y_lo + 18 + 14 * row), text, fill=(40, 40, 40), font=small)
        for k, (name, text, colour, width) in enumerate(drawn):
            d.line([x_hi - 150, y0 + 14 + 16 * k, x_hi - 126, y0 + 14 + 16 * k], fill=colour, width=width)
            d.text((x_hi - 120, y0 + 7 + 16 * k), text, fill=(40, 40, 40), font=small)
    img.save(path)


def main(argv):
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--title", required=True)
    ap.add_argument("runs", nargs="+")
    a = ap.parse_args(argv)
    panels = []
    for d in a.runs:
        rows, events = read_run(d)
        with open(os.path.join(d, "result.json")) as f:
            res = json.load(f)
        panels.append((panel_label(res), layout(rows, events, res["scenario"])))
    os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
    render(panels, a.title, a.out)
    print(f"wrote {a.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
