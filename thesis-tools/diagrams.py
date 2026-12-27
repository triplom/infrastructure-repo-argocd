#!/usr/bin/env python3
"""The architecture diagrams of the thesis (spec 012e). Each diagram is described once here and written twice from that: a PNG for the document and a draw.io
file that can be edited. The tree of applications is read from root-app/values.yaml.

The numbers on the arrows of the two delivery flows are the steps that Chapter 4 lists.

usage: diagrams.py [--values root-app/values.yaml] [--out docs/diagrams] [--check]
"""
import argparse
import hashlib
import os
import sys
import xml.etree.ElementTree as ET
from typing import NamedTuple

import yaml
from PIL import Image, ImageDraw, ImageFont, PngImagePlugin

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FONT_DIRS = ("/usr/share/fonts/truetype/dejavu", "/usr/share/fonts/dejavu")
SIZE, LINE_HEIGHT, PADDING = 28, 36, 10
KINDS = {"step": ("#DAE8FC", "#6C8EBF"), "store": ("#FFF2CC", "#D6B656"), "actor": ("#FFFFFF", "#666666"), "target": ("#D5E8D4", "#82B366"),
         "group": ("#F7F7F7", "#999999"), "cluster": ("#EEF6EC", "#82B366")}
GROUPS = ("group", "cluster")
LINE, TEXT = (64, 64, 64), (20, 20, 20)
LAYERS = ("platform", "monitoring", "apps")
TREE_TOP, TREE_STEP = 210, 100


class Box(NamedTuple):
    id: str
    x: int
    y: int
    w: int
    h: int
    text: str
    kind: str = "step"
    title: str = "left"  # where a group has its title


class Arrow(NamedTuple):
    source: str
    target: str
    text: str = ""
    sides: str = "RL"  # of the source and of the target: L, R, T, B
    at: tuple = (0.5, 0.5)  # where on those sides
    bend: int = None  # the coordinate of the middle line
    on: int = None  # the segment that carries the text; the longest one unless given
    dashed: bool = False
    both: bool = False


class Diagram(NamedTuple):
    name: str
    width: int
    height: int
    boxes: tuple
    arrows: tuple


def font(bold=False):
    name = "DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf"
    for directory in FONT_DIRS:
        path = os.path.join(directory, name)
        if os.path.isfile(path):
            return ImageFont.truetype(path, SIZE)
    raise SystemExit(f"diagrams: there is no font {name}")


def rect(box):
    return (box.x, box.y, box.x + box.w, box.y + box.h)


def text_size(text, kind="step"):
    used = font(bold=kind in GROUPS)
    lines = text.split("\n")
    return int(max(used.getlength(line) for line in lines)) + 1, LINE_HEIGHT * len(lines)


def title_rect(group):
    width, height = text_size(group.text, group.kind)
    left = group.x + PADDING if group.title == "left" else group.x + group.w - PADDING - width
    return (left, group.y + PADDING, left + width, group.y + PADDING + height)


def anchor(box, side, at):
    x1, y1, x2, y2 = rect(box)
    x, y = (x1, y1 + round((y2 - y1) * at)) if side == "L" else (x2, y1 + round((y2 - y1) * at)) if side == "R" else (
        x1 + round((x2 - x1) * at), y1 if side == "T" else y2)
    return x, y


def route(d, a):
    """The points of an arrow: horizontal and vertical lines between the two sides."""
    boxes = {b.id: b for b in d.boxes}
    start = anchor(boxes[a.source], a.sides[0], a.at[0])
    end = anchor(boxes[a.target], a.sides[1], a.at[1])
    flat = [side in "LR" for side in a.sides]
    if flat[0] != flat[1]:
        return [start, (end[0], start[1]) if flat[0] else (start[0], end[1]), end]
    if flat[0]:
        if start[1] == end[1] and a.sides == "RL":
            return [start, end]
        middle = a.bend if a.bend is not None else (start[0] + end[0]) // 2
        return [start, (middle, start[1]), (middle, end[1]), end]
    if start[0] == end[0] and a.sides in ("BT", "TB"):
        return [start, end]
    middle = a.bend if a.bend is not None else (start[1] + end[1]) // 2
    return [start, (start[0], middle), (end[0], middle), end]


def label_rect(d, a):
    if not a.text:
        return None
    points = route(d, a)
    parts = list(zip(points, points[1:]))
    (x1, y1), (x2, y2) = parts[a.on] if a.on is not None else max(parts, key=lambda s: abs(s[1][0] - s[0][0]) + abs(s[1][1] - s[0][1]))
    width, height = text_size(a.text)
    width, x, y = max(width + 12, height), (x1 + x2) // 2, (y1 + y2) // 2
    return (x - width // 2, y - height // 2, x - width // 2 + width, y - height // 2 + height)


def pipeline():
    steps = ("Source", "Build", "Test", "Release", "Deploy")
    boxes = [Box("developer", 40, 40, 220, 90, "Developer", "actor"), Box("repository", 430, 30, 420, 110, "Git repository:\ncode and manifests", "store"),
             Box("server", 20, 200, 1360, 210, "CI/CD server", "group", "right"),
             *[Box(name.lower(), 50 + 268 * n, 280, 220, 90, name) for n, name in enumerate(steps)],
             Box("registry", 834, 490, 260, 100, "Container\nregistry", "store"), Box("cluster", 1132, 490, 200, 100, "Kubernetes\ncluster", "target")]
    arrows = [Arrow("developer", "repository", "commit"), Arrow("repository", "source", sides="BT", bend=175),
              *[Arrow(a.lower(), b.lower()) for a, b in zip(steps, steps[1:])],
              Arrow("release", "registry", "push", sides="BT"), Arrow("deploy", "cluster", "apply", sides="BT"), Arrow("registry", "cluster")]
    return Diagram("pipeline", 1400, 610, tuple(boxes), tuple(arrows))


def checks():
    gates = ("Lint of scripts, YAML\nand workflows", "Secret scan", "Render and validate\nthe manifests", "Repository rules\nand script tests",
             "Dry run on a\nthrow-away cluster")
    boxes = [Box("developer", 30, 265, 200, 90, "Developer", "actor"), Box("request", 300, 255, 270, 110, "Pull request\non GitHub", "store"),
             Box("gates", 640, 30, 490, 560, "Quality gates", "group"),
             *[Box(f"gate-{n}", 660, 100 + 96 * n, 450, 84, text) for n, text in enumerate(gates)],
             Box("main", 1190, 255, 190, 110, "main\nbranch", "store")]
    arrows = [Arrow("developer", "request"), Arrow("request", "gates"), Arrow("gates", "main")]
    return Diagram("checks", 1400, 610, tuple(boxes), tuple(arrows))


def release():
    steps = ("Tag from the\nsource tree", "Build the image\nif the tag is new", "Smoke test\nthe image", "Publish the\nimage")
    boxes = [Box("repository", 45, 30, 300, 110, "Git repository,\nmain branch", "store"),
             Box("runner", 30, 190, 1340, 200, "GitHub-hosted runner", "group", "right"),
             *[Box(f"step-{n}", 45 + 330 * n, 260, 300, 100, text) for n, text in enumerate(steps)],
             Box("commit", 450, 470, 500, 100, "Commit the new tag to\nthe dev overlay"),
             Box("registry", 1035, 470, 300, 100, "Container\nregistry", "store")]
    arrows = [Arrow("repository", "step-0", sides="BT"), *[Arrow(f"step-{n}", f"step-{n + 1}") for n in range(3)],
              Arrow("step-3", "registry", sides="BT"), Arrow("runner", "commit", sides="BT"),
              Arrow("commit", "repository", "new commit", sides="LL", bend=15, on=0)]
    return Diagram("release", 1400, 600, tuple(boxes), tuple(arrows))


def promotion():
    environments = ("dev", "qa", "prod")
    boxes = [Box("repository", 20, 30, 1360, 210, "Git repository, main branch", "group"),
             *[Box(f"overlay-{e}", 50 + 500 * n, 110, 300, 100, f"{e} overlay", "store") for n, e in enumerate(environments)],
             *[Box(f"cluster-{e}", 50 + 500 * n, 370, 300, 100, f"{e} cluster", "target") for n, e in enumerate(environments)]]
    arrows = [Arrow("overlay-dev", "overlay-qa", "promote"), Arrow("overlay-qa", "overlay-prod", "promote"),
              *[Arrow(f"overlay-{e}", f"cluster-{e}", "deliver", sides="BT", on=0) for e in environments]]
    return Diagram("promotion", 1400, 500, tuple(boxes), tuple(arrows))


def build_stage():
    """What both flows share: the commit, the build on GitHub and the registry."""
    boxes = [Box("developer", 20, 110, 200, 90, "Developer", "actor"), Box("github", 360, 20, 1020, 330, "GitHub", "group"),
             Box("repository", 390, 100, 280, 110, "Repository:\nsource, overlays", "store"),
             Box("hosted", 750, 90, 330, 130, "GitHub-hosted\nrunner: build,\ncommit the tag"),
             Box("registry", 1150, 90, 210, 130, "Container\nregistry", "store"), Box("host", 20, 420, 1360, 360, "Experiment host", "group")]
    arrows = [Arrow("developer", "repository", "1"), Arrow("repository", "hosted", "2"), Arrow("hosted", "registry", "3"),
              Arrow("hosted", "repository", "4", sides="BB", at=(0.5, 0.8), bend=270)]
    return boxes, arrows


def push():
    boxes, arrows = build_stage()
    boxes += [Box("runner", 60, 500, 360, 230, "Self-hosted runner:\nrender overlays,\nkubectl apply,\nwait for rollout"),
              Box("cluster", 640, 480, 720, 270, "KIND cluster", "cluster"), Box("api", 690, 570, 230, 90, "API server"),
              Box("pods", 1090, 570, 240, 90, "Application\npods", "target")]
    arrows += [Arrow("repository", "runner", "5", sides="BT", at=(0.2, 0.9), bend=385), Arrow("runner", "api", "6"), Arrow("api", "pods"),
               Arrow("registry", "pods", "7", sides="BT", bend=385)]
    return Diagram("push", 1400, 800, tuple(boxes), tuple(arrows))


def pull():
    boxes, arrows = build_stage()
    boxes += [Box("cluster", 60, 480, 1300, 270, "KIND cluster", "cluster"), Box("relay", 140, 590, 250, 100, "Webhook\nrelay"),
              Box("argocd", 450, 580, 300, 120, "ArgoCD:\ncompare with Git,\nsynchronise"), Box("api", 840, 595, 210, 90, "API server"),
              Box("pods", 1120, 595, 210, 90, "Application\npods", "target")]
    arrows += [Arrow("argocd", "repository", "5", sides="TB", at=(0.4, 0.2), bend=385),
               Arrow("repository", "relay", "webhook", sides="BT", at=(0.07, 0.92), bend=340, dashed=True), Arrow("relay", "argocd", dashed=True),
               Arrow("argocd", "api", "6", both=True), Arrow("api", "pods"), Arrow("registry", "pods", "7", sides="BT", bend=385)]
    return Diagram("pull", 1400, 800, tuple(boxes), tuple(arrows))


def app_of_apps(path):
    with open(path) as f:
        values = yaml.safe_load(f)
    waves = values["waves"]
    longest = max(len(values[layer]) for layer in LAYERS)
    height = TREE_TOP + 70 + longest * TREE_STEP + 30
    boxes = [Box("root", 500, 20, 600, 100, f"root application (app of apps)\nprojects first: wave {waves['projects']}", "store")]
    arrows = []
    for column, layer in enumerate(LAYERS):
        left = 20 + 530 * column
        boxes.append(Box(f"layer-{layer}", left, TREE_TOP, 500, height - TREE_TOP - 20, f"{layer} (AppProject)", "group"))
        arrows.append(Arrow("root", f"layer-{layer}", sides="BT", at=(0.5, 0.93), bend=165))
        for row, entry in enumerate(values[layer]):
            wave = waves[layer] + entry.get("wave", 0)
            boxes.append(Box(f"app-{entry['name']}", left + 15, TREE_TOP + 70 + row * TREE_STEP, 470, 86, f"{entry['name']}-<env>\nwave {wave}"))
    return Diagram("app-of-apps", 1600, height, tuple(boxes), tuple(arrows))


def diagrams(values):
    return [pipeline(), checks(), release(), promotion(), push(), pull(), app_of_apps(values)]


def drawio(d):
    root = ET.Element("mxfile")
    model = ET.SubElement(ET.SubElement(root, "diagram", name=d.name, id=d.name), "mxGraphModel", grid="0", page="1",
                          pageWidth=str(d.width), pageHeight=str(d.height))
    cells = ET.SubElement(model, "root")
    ET.SubElement(cells, "mxCell", id="0")
    ET.SubElement(cells, "mxCell", id="1", parent="0")
    for b in d.boxes:
        fill, line = KINDS[b.kind]
        style = f"rounded=1;arcSize=10;html=0;fontSize={SIZE};fillColor={fill};strokeColor={line};fontColor=#141414;"
        if b.kind in GROUPS:
            style += f"verticalAlign=top;align={b.title};fontStyle=1;spacing={PADDING};"
        cell = ET.SubElement(cells, "mxCell", id=b.id, value=b.text, style=style, vertex="1", parent="1")
        ET.SubElement(cell, "mxGeometry", {"x": str(b.x), "y": str(b.y), "width": str(b.w), "height": str(b.h), "as": "geometry"})
    for n, a in enumerate(d.arrows):
        points = route(d, a)
        ends = ""
        for end, side, at in (("exit", a.sides[0], a.at[0]), ("entry", a.sides[1], a.at[1])):
            x, y = {"L": (0, at), "R": (1, at), "T": (at, 0), "B": (at, 1)}[side]
            ends += f"{end}X={x};{end}Y={y};{end}Dx=0;{end}Dy=0;"
        style = (f"edgeStyle=orthogonalEdgeStyle;rounded=0;html=0;fontSize={SIZE};endArrow=block;"
                 + ("startArrow=block;" if a.both else "") + ("dashed=1;" if a.dashed else "") + ends)
        cell = ET.SubElement(cells, "mxCell", id=f"arrow-{n}", value=a.text, style=style, edge="1", parent="1", source=a.source, target=a.target)
        geometry = ET.SubElement(cell, "mxGeometry", {"relative": "1", "as": "geometry"})
        corners = ET.SubElement(geometry, "Array", {"as": "points"})
        for x, y in points[1:-1]:
            ET.SubElement(corners, "mxPoint", x=str(x), y=str(y))
    ET.indent(root)
    return ET.tostring(root, encoding="unicode") + "\n"


def draw_line(pen, points, dashed):
    for (x1, y1), (x2, y2) in zip(points, points[1:]):
        if not dashed:
            pen.line([x1, y1, x2, y2], fill=LINE, width=3)
            continue
        length = abs(x2 - x1) + abs(y2 - y1)
        for start in range(0, length, 20):
            ends = [(x1 + (x2 - x1) * at // length, y1 + (y2 - y1) * at // length) for at in (start, min(start + 12, length))]
            pen.line(ends, fill=LINE, width=3)


def head(pen, before, tip):
    dx, dy = [0 if a == b else 1 if b > a else -1 for a, b in zip(before, tip)]
    back = (tip[0] - 16 * dx, tip[1] - 16 * dy)
    pen.polygon([tip, (back[0] + 8 * dy, back[1] + 8 * dx), (back[0] - 8 * dy, back[1] - 8 * dx)], fill=LINE)


def write_lines(pen, text, middle, top, bold=False):
    for n, line in enumerate(text.split("\n")):
        pen.text((middle, top + n * LINE_HEIGHT + LINE_HEIGHT // 2), line, fill=TEXT, font=font(bold), anchor="mm")


def draw(d):
    image = Image.new("RGB", (d.width, d.height), (255, 255, 255))
    pen = ImageDraw.Draw(image)
    for b in sorted(d.boxes, key=lambda b: b.kind not in GROUPS):  # the groups lie below
        fill, line = KINDS[b.kind]
        pen.rounded_rectangle(rect(b), radius=12, fill=fill, outline=line, width=3)
        if b.kind in GROUPS:
            left, top, right, _ = title_rect(b)
            write_lines(pen, b.text, (left + right) // 2, top, bold=True)
        else:
            write_lines(pen, b.text, b.x + b.w // 2, b.y + (b.h - text_size(b.text)[1]) // 2)
    for a in d.arrows:
        points = route(d, a)
        draw_line(pen, points, a.dashed)
        head(pen, points[-2], points[-1])
        if a.both:
            head(pen, points[1], points[0])
    for a in d.arrows:
        if a.text:
            box = label_rect(d, a)
            pen.rounded_rectangle(box, radius=8, fill=(255, 255, 255), outline=LINE, width=2)
            write_lines(pen, a.text, (box[0] + box[2]) // 2, box[1])
    return image


def digest(text):
    return hashlib.sha256(text.encode()).hexdigest()


def write(out, values):
    os.makedirs(out, exist_ok=True)
    for d in diagrams(values):
        xml = drawio(d)
        with open(os.path.join(out, d.name + ".drawio"), "w") as f:
            f.write(xml)
        kept = PngImagePlugin.PngInfo()
        kept.add_text("drawio", digest(xml))  # says which description the picture was drawn from
        draw(d).save(os.path.join(out, d.name + ".png"), pnginfo=kept)


def stale(out, d):
    """Whether the files of a diagram are not those of its description. Pictures are not compared pixel by pixel: the fonts of two hosts may differ."""
    xml = drawio(d)
    path = os.path.join(out, d.name + ".drawio")
    if not os.path.isfile(path):
        return True
    with open(path) as f:
        if f.read() != xml:
            return True
    picture = os.path.join(out, d.name + ".png")
    if not os.path.isfile(picture):
        return True
    with Image.open(picture) as image:
        return image.text.get("drawio") != digest(xml)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--values", default=os.path.join(ROOT, "root-app", "values.yaml"))
    parser.add_argument("--out", default=os.path.join(ROOT, "docs", "diagrams"))
    parser.add_argument("--check", action="store_true", help="only say whether the files are up to date")
    args = parser.parse_args(argv)
    if args.check:
        old = [d.name for d in diagrams(args.values) if stale(args.out, d)]
        if old:
            print(f"not up to date, run thesis-tools/diagrams.py: {', '.join(old)}", file=sys.stderr)
        return 1 if old else 0
    write(args.out, args.values)
    print(f"written to {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
