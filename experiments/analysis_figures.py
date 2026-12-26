"""The figures of Chapter 6 (spec 011), drawn from the rows of the tables of analysis.py (and, for the repeated detection measurement, from its samples), so that a figure cannot show another number
than its table. A figure is a list of shapes, tested without an image library; `render` draws them (Pillow, no other library). The figures carry no date.

Shapes: ("rect", (x0, y0, x1, y1), colour), ("dot", (x, y), radius, colour), ("line", (x0, y0, x1, y1), colour, width), ("text", (x, y), string, size, colour).
"""
import collections

import plot_samples

Figure = collections.namedtuple("Figure", "width height shapes")

NAMES = ("F1-deployment-time", "F2-change-detection", "F3-drift", "F4-scale", "F5-outcomes")
TREATMENTS = ("push", "pull-polling", "pull-webhook")
COLOURS = {"push": (31, 119, 180), "pull-polling": (214, 39, 40), "pull-webhook": (44, 160, 44)}
CLASS_COLOURS = {"converged": (178, 223, 138), "contained": (166, 206, 227), "degraded": (253, 191, 111), "false-success": (251, 154, 153), "needs-action": (255, 242, 153)}
SEGMENT_COLOURS = {"build and tag": (176, 176, 176), "pick-up": (230, 120, 20), "detected to Ready": (44, 160, 44), "waiting for a person": (214, 214, 214),
                   "after the person acted": (31, 119, 180), "without a person": (44, 160, 44)}
PALETTE = ((31, 119, 180), (230, 120, 20), (44, 160, 44), (148, 103, 189))
INK, GREY, MEDIAN, WHITE = (25, 25, 25), (130, 130, 130), (214, 39, 40), (255, 255, 255)
WIDTH, LEFT, RIGHT = 1000, 280, 90


def records(table):
    return [dict(zip(table.header, row)) for row in table.rows]


def text(x, y, string, size=13, colour=INK):
    return ("text", (x, y), string, size, colour)


def scale(value, top, left=LEFT, right=WIDTH - RIGHT):
    return plot_samples.position(value, 0.0, top, left, right)


def axis(y, top, label):
    """The time axis under a panel: the line, its ticks and what it measures."""
    shapes = [("line", (LEFT, y, WIDTH - RIGHT, y), GREY, 1)]
    for value, shown in plot_samples.ticks(top):
        shapes += [("line", (scale(value, top), y, scale(value, top), y + 4), GREY, 1), text(scale(value, top) - 10, y + 7, shown, 12, GREY)]
    return shapes + [text(LEFT, y + 24, label, 12, GREY)]


def time_bars(table):
    stages = (("build and tag", "Build and tag (s)"), ("pick-up", "Pick-up (s)"), ("detected to Ready", "Detected to Ready (s)"))
    return [(f"{r['Scenario']}, {r['Treatment']}", [(name, float(r[column])) for name, column in stages], r["Commit to Ready (s)"]) for r in records(table)]


def drift_bars(table):
    bars = []
    for r in records(table):
        total, acted = float(r["Corrected after the injection (s)"]), r["Corrected after the person acted (s)"]
        parts = [("without a person", total)] if acted == "-" else [("waiting for a person", total - float(acted)), ("after the person acted", float(acted))]
        bars.append((f"{r['Scenario']}, {r['Treatment']}", parts, r["Corrected after the injection (s)"]))
    return bars


def bars_figure(title, bars, note):
    """Horizontal stacked bars: [(label, [(segment, seconds)], the total as written in the table)]."""
    names = list(dict.fromkeys(name for _, parts, _ in bars for name, _ in parts))
    colours = {name: SEGMENT_COLOURS.get(name, PALETTE[i % len(PALETTE)]) for i, name in enumerate(names)}
    top = max(sum(v for _, v in parts) for _, parts, _ in bars)
    shapes = [text(20, 14, title, 20)]
    for i, name in enumerate(names):
        x = LEFT + 210 * i
        shapes += [("rect", (x, 50, x + 12, 62), colours[name]), text(x + 18, 48, name)]
    y = 84
    for label, parts, total in bars:
        x = scale(0.0, top)
        shapes.append(text(20, y + 3, label))
        for name, value in parts:
            end = x + scale(value, top) - scale(0.0, top)
            shapes.append(("rect", (x, y, end, y + 20), colours[name]))
            if end - x > 44:
                shapes.append(text(x + 5, y + 3, f"{value:.1f}", 12))
            x = end
        shapes.append(text(x + 6, y + 3, f"{total} s"))
        y += 34
    shapes += axis(y + 4, top, "seconds") + [text(20, y + 52, note, 12, GREY)]
    return Figure(WIDTH, y + 80, shapes)


def strips_figure(title, variants, note):
    """One strip of dots per variant: [(name, samples, median as written in the table)]; the dots are spread up and down so that they do not hide each other."""
    top = max(max(samples) for _, samples, _ in variants) * 1.02
    shapes, y = [text(20, 14, title, 20)], 64
    for name, samples, median in variants:
        middle = y + 40
        shapes.append(text(20, middle - 8, f"{name}: {len(samples)} samples, median {median} s"))
        shapes += [("dot", (scale(v, top), middle + ((i * 7) % 21 - 10) * 2), 3, COLOURS["pull-polling" if name == "poll" else "pull-webhook"]) for i, v in enumerate(samples)]
        shapes.append(("line", (scale(float(median), top), y + 12, scale(float(median), top), y + 68), MEDIAN, 3))
        y += 90
    shapes += axis(y, top, "seconds from the push of the commit") + [text(20, y + 48, note, 12, GREY)]
    return Figure(WIDTH, y + 76, shapes)


def scale_figure(title, table):
    """Two panels, each from zero: the time from the request and the time from the start of the apply, against the number of applications."""
    rows, shapes = records(table), [text(20, 14, title, 20)]
    numbers = sorted({int(r["Applications"]) for r in rows})
    treatments = list(dict.fromkeys(r["Treatment"] for r in rows))
    for i, name in enumerate(treatments):
        x = LEFT + 150 * i
        shapes += [("rect", (x, 50, x + 12, 62), COLOURS[name]), text(x + 18, 48, name)]
    panels = (("Request to all Ready (s)", "from the request to all Ready"), ("Apply start to all Ready (s)", "from the start of the apply to all Ready"))
    for p, (column, caption) in enumerate(panels):
        y0 = 80 + p * 300
        base, high = y0 + 240, y0 + 40
        top = max(float(r[column]) for r in rows) * 1.15

        def px(n):
            return plot_samples.position(n, numbers[0] - 1, numbers[-1] + 1, LEFT, WIDTH - RIGHT)

        shapes += [text(20, y0 + 10, caption, 15), ("line", (LEFT, base, WIDTH - RIGHT, base), GREY, 1), ("line", (LEFT, high, LEFT, base), GREY, 1)]
        for n in numbers:
            shapes.append(text(px(n) - 38, base + 8, f"{n} applications", 12, GREY))
        for value, shown in plot_samples.ticks(top, n=4):
            y = base - (base - high) * value / top
            shapes += [("line", (LEFT - 4, y, LEFT, y), GREY, 1), text(LEFT - 34, y - 7, shown, 12, GREY)]
        for name in treatments:
            points = [(px(int(r["Applications"])), base - (base - high) * float(r[column]) / top, r[column]) for r in rows if r["Treatment"] == name]
            shapes += [("line", (a[0], a[1], b[0], b[1]), COLOURS[name], 2) for a, b in zip(points, points[1:])]
            for x, y, value in points:
                shapes += [("dot", (x, y), 5, COLOURS[name]), text(x + 8, y - 16, value, 12, COLOURS[name])]
    shapes.append(text(20, 690, "Seconds; one run per cell: a small difference means nothing.", 12, GREY))
    return Figure(WIDTH, 716, shapes)


def grid_figure(title, table):
    """Scenarios against treatments: each cell in the colour of its class, with the class and the author's judgement."""
    found = {(r["Scenario"], r["Treatment"]): r for r in records(table)}
    scenarios = list(dict.fromkeys(r["Scenario"] for r in records(table)))
    shapes = [text(20, 14, title, 20)]
    for i, (name, colour) in enumerate(CLASS_COLOURS.items()):
        x = 20 + 170 * i
        shapes += [("rect", (x, 48, x + 14, 62), colour), text(x + 20, 47, name)]
    for j, treatment in enumerate(TREATMENTS):
        shapes.append(text(LEFT - 70 + 240 * j, 78, treatment, 14))
    y = 100
    for scenario in scenarios:
        shapes.append(text(20, y + 6, scenario))
        for j, treatment in enumerate(TREATMENTS):
            x = LEFT - 80 + 240 * j
            r = found.get((scenario, treatment))
            if r:
                shapes += [("rect", (x, y, x + 232, y + 28), CLASS_COLOURS[r["Class"]]), text(x + 10, y + 6, f"{r['Class']}, {r['Judgement']}")]
            else:
                shapes.append(text(x + 10, y + 6, "not run", 13, GREY))
        y += 32
    shapes += [text(20, y + 10, "Class measured by the runner, then the author's judgement against the expectation; one run per cell.", 12, GREY),
               text(20, y + 28, "The class goes by the last report: a first report of success that did not hold is counted in the table of the faults.", 12, GREY)]
    return Figure(WIDTH, y + 56, shapes)


def figures(tables, samples):
    """{name: Figure} from the tables by name and the samples of the repeated detection by variant."""
    medians = {r["Variant"]: r["Median (s)"] for r in records(tables["T3-change-detection"])}
    return dict(zip(NAMES, (
        bars_figure("Time of a delivered change, by stage", time_bars(tables["T2-deployment-time"]), "From the commit of the change to all Ready; one run per cell."),
        strips_figure("Time until ArgoCD noticed a commit", [(v, s, medians[v]) for v, s in samples.items()], "Repeated measurement; each dot is one of the samples, the line is the median."),
        bars_figure("Correction of an injected drift", drift_bars(tables["T4-drift"]), "From the injection; the wait for a person is the window the run allowed; one run per cell."),
        scale_figure("Deployment of 3, 5 and 10 applications", tables["T7-scale"]),
        grid_figure("Outcome of every scenario and treatment", tables["T1-outcomes"]))))


def render(figure, path):
    from PIL import Image, ImageDraw
    img = Image.new("RGB", (figure.width, figure.height), WHITE)
    d = ImageDraw.Draw(img)
    for kind, at, *rest in figure.shapes:
        if kind == "rect":
            d.rectangle(list(at), fill=rest[0])
        elif kind == "dot":
            radius, colour = rest
            d.ellipse([at[0] - radius, at[1] - radius, at[0] + radius, at[1] + radius], fill=colour)
        elif kind == "line":
            d.line(list(at), fill=rest[0], width=rest[1])
        else:
            string, size, colour = rest
            d.text(at, string, fill=colour, font=plot_samples.font(size))
    img.save(path)
