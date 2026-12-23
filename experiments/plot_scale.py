#!/usr/bin/env python3
"""The figure and the figures of the scale scenarios (spec 013d, evidence E5, and the tables of `cell_tables.py scale`): the time from the request to the last `all_ready` against the number of
applications for each treatment, and one panel per cell with the moment each application finished its apply and became Ready, in seconds after the request. Drawn from the `events.jsonl`,
`intervals.csv` and `result.json` that the runner wrote; nothing is typed by hand (constitution principle VII).

  plot_scale.py --out FILE --title TEXT DIR       DIR holds scale-N/<treatment>/ for N = 3, 5, 10

The numbers (`numbers`) and the layout (`cell_layout`, `trend`) are data, tested without an image library; `render` draws them (Pillow, no other library). The figure carries no date: the same
data give the same file.
"""
import argparse
import csv
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.abspath(os.path.join(HERE, "..", "scripts", "events")))
import events as E  # noqa: E402
import plot_samples  # noqa: E402

SCALES = (3, 5, 10)
TREATMENTS = ("push", "pull-polling", "pull-webhook")
COLOURS = {"push": (31, 119, 180), "pull-polling": (214, 39, 40), "pull-webhook": (44, 160, 44)}
WIDTH, TOP, TREND, PANEL = 1000, 64, 360, 300
LEFT, RIGHT, UP, DOWN = 110, 28, 44, 56
MARKS = (("change_detected", "change detected"), ("apply_started", "apply started"), ("all_ready", "all ready"))
FILES = ("result.json", "intervals.csv", "events.jsonl")


def read_events(path):
    with open(path) as f:
        return [json.loads(line) for line in f if line.strip()]


def read_intervals(path):
    with open(path, newline="") as f:
        return {r["interval"]: (float(r["seconds"]), float(r["plus_minus_seconds"])) for r in csv.DictReader(f)}


def read_result(path):
    with open(path) as f:
        return json.load(f)


def scale_cells(d):
    """[(N, treatment, directory)] of the cells in `d`, by N and then by treatment; a cell with a file missing is named."""
    cells = []
    for n in SCALES:
        for t in TREATMENTS:
            cell = os.path.join(d, f"scale-{n}", t)
            if not os.path.isfile(os.path.join(cell, "result.json")):
                continue
            missing = [f for f in FILES if not os.path.isfile(os.path.join(cell, f))]
            if missing:
                raise ValueError(f"scale-{n}/{t}: {', '.join(missing)} missing")
            cells.append((n, t, cell))
    if not cells:
        raise ValueError(f"no scale cell in {d} (scale-N/<treatment>/result.json)")
    return cells


def of(rows, name):
    return [r for r in rows if r["event"] == name]


def latest_per_app(rows, name):
    out = {}
    for r in of(rows, name):
        if r["app"] not in out or E.parse_ts(r["ts"]) >= E.parse_ts(out[r["app"]]["ts"]):
            out[r["app"]] = r
    return out


def difference(a, b):
    """(seconds, plus or minus) from event `a` to event `b` of the same clock: no clock offset enters, only the resolution of each source, as in events.py intervals."""
    if a["clock"] != b["clock"]:
        raise ValueError(f"{a['event']} and {b['event']} are on different clocks: their difference needs the clock offset")
    ra, rb = E.SOURCES[a["source"]][1], E.SOURCES[b["source"]][1]
    return round(E.parse_ts(b["ts"]) + rb / 2 - (E.parse_ts(a["ts"]) + ra / 2), 3), round((ra + rb) / 2, 4)


def numbers(rows):
    """What the events of one cell say without a clock offset: the number of applications that became Ready, `apply_started` to the first and to the last `apply_finished`, and the spread of the
    `apply_finished` and of the `ready` events over the applications (the latest event of an application stands for it)."""
    started = sorted(of(rows, "apply_started"), key=lambda r: E.parse_ts(r["ts"]))
    finished, ready = latest_per_app(rows, "apply_finished"), latest_per_app(rows, "ready")
    for name, found in (("apply_started", started), ("apply_finished", finished), ("ready", ready)):
        if not found:
            raise ValueError(f"the events have no {name}")
    by_time = lambda group: sorted(group.values(), key=lambda r: (E.parse_ts(r["ts"]), r["app"]))
    f, r = by_time(finished), by_time(ready)
    return {"applications": len(ready), "apply_to_first": difference(started[0], f[0]), "apply_to_last": difference(started[0], f[-1]),
            "apply_spread": difference(f[0], f[-1]), "ready_spread": difference(r[0], r[-1])}


def cell_layout(rows, result):
    """The panel of one cell: [(application, apply_finished, ready)] in the order of the `ready` events, and the marks, in seconds after the request on the host's clock (an event on GitHub's clock
    is moved to it by the middle of the offset interval of the run, which is drawn, not used for a number)."""
    request = of(rows, "manual_action")
    if not request:
        raise ValueError("the events have no manual_action: the request is the origin of the axis")
    off = E.offset_of(rows)
    t0 = E.parse_ts(request[0]["ts"])

    def x(r):
        t = E.parse_ts(r["ts"])
        if r["clock"] == "github":
            if off is None:
                raise ValueError("an event on GitHub's clock needs a clock_offset event")
            t -= (off[0] + off[1]) / 2
        return round(t - t0, 3)

    finished, ready = latest_per_app(rows, "apply_finished"), latest_per_app(rows, "ready")
    missing = sorted(set(ready) - set(finished))
    if missing:
        raise ValueError(f"no apply_finished for {', '.join(missing)}")
    apps = sorted(((a, x(finished[a]), x(ready[a])) for a in ready), key=lambda t: (t[2], t[0]))
    marks = sorted((x(first), text) for name, text in MARKS for first in of(rows, name)[:1])
    return {"apps": apps, "marks": marks, "x_max": max([a[2] for a in apps] + [m[0] for m in marks])}


def trend(cells):
    """The time from the request to the last all_ready (seconds, plus or minus) against the number of applications, for each treatment."""
    series = {}
    for n, t, cell in cells:
        total, pm = read_intervals(os.path.join(cell, "intervals.csv"))["manual_action->all_ready"]
        series.setdefault(t, []).append((n, total, pm))
    return {"series": series, "x_ticks": sorted({n for n, _, _ in cells}), "y_max": max(s + pm for pts in series.values() for _, s, pm in pts)}


def panel_label(res, total):
    return f"{res['treatment']}, {res['scenario'].split('-')[1]} applications, {res['class']}: the request to the last all_ready took {total[0]:.1f} ± {total[1]:.1f} s"


def render(lay, panels, title, path):
    """The trend on top, then one panel per cell: a row per application with a square where its apply finished and a circle where it became Ready, the marks of the events as vertical lines."""
    from PIL import Image, ImageDraw
    img = Image.new("RGB", (WIDTH, TOP + TREND + PANEL * len(panels)), (255, 255, 255))
    d = ImageDraw.Draw(img)
    small, mid, big = plot_samples.font(13), plot_samples.font(15), plot_samples.font(20)
    d.text((LEFT, 18), title, fill=(20, 20, 20), font=big)
    x_lo, x_hi, y_lo, y_hi = LEFT, WIDTH - RIGHT, TOP + UP, TOP + TREND - DOWN
    d.text((LEFT, TOP + 8), "the request to the last all_ready (seconds, ± the clock offset) against the number of applications deployed", fill=(20, 20, 20), font=mid)
    n_min, n_max, y_max = lay["x_ticks"][0], lay["x_ticks"][-1], lay["y_max"] * 1.1

    def px(n):
        return plot_samples.position(n, n_min - 0.5, n_max + 0.5, x_lo, x_hi)

    def py(v):
        return y_hi - (y_hi - y_lo) * v / y_max

    d.rectangle([x_lo, y_lo, x_hi, y_hi], outline=(120, 120, 120))
    for n in lay["x_ticks"]:
        d.line([px(n), y_hi, px(n), y_hi + 4], fill=(120, 120, 120))
        d.text((px(n) - 6, y_hi + 7), str(n), fill=(60, 60, 60), font=small)
    d.text((x_lo + (x_hi - x_lo) // 2 - 80, y_hi + 28), "applications deployed", fill=(60, 60, 60), font=small)
    for k in range(6):
        v = y_max * k / 5
        d.line([x_lo - 4, py(v), x_lo, py(v)], fill=(120, 120, 120))
        d.text((x_lo - 46, py(v) - 7), f"{v:.0f}", fill=(60, 60, 60), font=small)
    for i, (name, pts) in enumerate(sorted(lay["series"].items())):
        colour = COLOURS.get(name, (60, 60, 60))
        d.line([(px(n), py(s)) for n, s, _ in pts], fill=colour, width=2)
        for n, s, pm in pts:
            d.line([px(n), py(s - pm), px(n), py(s + pm)], fill=colour, width=1)
            d.ellipse([px(n) - 4, py(s) - 4, px(n) + 4, py(s) + 4], fill=colour)
        d.line([x_hi - 150, y_hi - 52 + 16 * i, x_hi - 126, y_hi - 52 + 16 * i], fill=colour, width=3)
        d.text((x_hi - 120, y_hi - 59 + 16 * i), name, fill=(40, 40, 40), font=small)
    x_max = max([max(p["x_max"] for _, p in panels), 1.0]) if panels else 1.0
    for i, (label, p) in enumerate(panels):
        y0 = TOP + TREND + i * PANEL
        y_lo, y_hi = y0 + UP, y0 + PANEL - DOWN
        d.text((LEFT, y0 + 8), label, fill=(20, 20, 20), font=mid)

        def qx(x):
            return plot_samples.position(x, 0.0, x_max, x_lo, x_hi)

        d.rectangle([x_lo, y_lo, x_hi, y_hi], outline=(120, 120, 120))
        for x, text in plot_samples.ticks(x_max):
            d.line([qx(x), y_hi, qx(x), y_hi + 4], fill=(120, 120, 120))
            d.text((qx(x) - 12, y_hi + 7), text, fill=(60, 60, 60), font=small)
        d.text((x_lo + (x_hi - x_lo) // 2 - 70, y_hi + 28), "seconds after the request", fill=(60, 60, 60), font=small)
        for k, (x, text) in enumerate(p["marks"]):
            d.line([qx(x), y_lo, qx(x), y_hi], fill=(150, 150, 150), width=1)
            d.text((plot_samples.text_x(qx(x), x_hi, 110), y_lo + 2 + 14 * (k % 3)), text, fill=(40, 40, 40), font=small)
        step = (y_hi - y_lo) / (len(p["apps"]) + 1)
        for j, (app, applied, ready) in enumerate(p["apps"], 1):
            y = y_lo + step * j
            d.text((6, y - 7), app, fill=(40, 40, 40), font=small)
            d.line([qx(applied), y, qx(ready), y], fill=(190, 190, 190), width=1)
            d.rectangle([qx(applied) - 3, y - 3, qx(applied) + 3, y + 3], fill=(230, 120, 20))
            d.ellipse([qx(ready) - 4, y - 4, qx(ready) + 4, y + 4], fill=(44, 160, 44))
        d.rectangle([x_hi - 150, y0 + 10, x_hi - 144, y0 + 16], fill=(230, 120, 20))
        d.text((x_hi - 136, y0 + 7), "apply finished", fill=(40, 40, 40), font=small)
        d.ellipse([x_hi - 150, y0 + 24, x_hi - 142, y0 + 32], fill=(44, 160, 44))
        d.text((x_hi - 136, y0 + 23), "ready", fill=(40, 40, 40), font=small)
    img.save(path)


def main(argv):
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--title", required=True)
    ap.add_argument("dir")
    a = ap.parse_args(argv)
    try:
        cells = scale_cells(a.dir)
    except ValueError as e:
        raise SystemExit(str(e))
    panels = []
    for n, t, cell in cells:
        res = read_result(os.path.join(cell, "result.json"))
        panels.append((panel_label(res, read_intervals(os.path.join(cell, "intervals.csv"))["manual_action->all_ready"]), cell_layout(read_events(os.path.join(cell, "events.jsonl")), res)))
    os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
    render(trend(cells), panels, a.title, a.out)
    print(f"wrote {a.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
