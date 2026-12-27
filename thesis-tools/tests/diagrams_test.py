#!/usr/bin/env python3
"""Tests of the diagrams of the thesis (spec 012e): every diagram can be read (all inside its canvas, no box over another, every text inside its box, no arrow
through a box, no label over anything), the draw.io file and the picture say the same, and the tree of applications is that of the values file.

usage: diagrams_test.py [--self-test]   (--self-test mutates a copy of the code one way at a time and requires the tests to fail for each)
"""
import os
import shutil
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET

HERE = os.path.dirname(os.path.abspath(__file__))
CODE = os.environ.get("THESIS_TOOLS_DIR", os.path.dirname(HERE))
sys.path[:0] = [CODE, HERE]
REPO = os.path.dirname(os.path.dirname(HERE))

from PIL import Image  # noqa: E402

import diagrams as D  # noqa: E402

VALUES = """
waves: {projects: -20, platform: -10, monitoring: 0, apps: 10}
platform:
  - name: crds
    wave: 0
  - name: front
    wave: 4
monitoring:
  - name: stack
apps:
  - name: shop
  - name: blog
"""


def inside(inner, outer):
    return inner[0] >= outer[0] and inner[1] >= outer[1] and inner[2] <= outer[2] and inner[3] <= outer[3]


def overlap(a, b):
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


def segments(points):
    return list(zip(points, points[1:]))


def rect_of(segment):
    (x1, y1), (x2, y2) = segment
    return (min(x1, x2), min(y1, y2), max(x1, x2), max(y1, y2))


def crosses(segment, rect):
    """A horizontal or vertical segment that goes through the inside of a rectangle."""
    x1, y1, x2, y2 = rect_of(segment)
    return x1 < rect[2] and rect[0] < x2 and y1 < rect[3] and rect[1] < y2


class Case(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir)
        self.values = os.path.join(self.dir, "values.yaml")
        with open(self.values, "w") as f:
            f.write(VALUES)
        self.out = os.path.join(self.dir, "out")

    def diagrams(self, values=None):
        return D.diagrams(values or self.values)

    def every(self):
        """The diagrams with the made-up values and with those of the repository."""
        return self.diagrams() + self.diagrams(os.path.join(REPO, "root-app", "values.yaml"))


class Layout(Case):
    def test_the_diagrams_of_the_chapter(self):
        self.assertEqual([d.name for d in self.diagrams()],
                         ["pipeline", "checks", "release", "promotion", "push", "pull", "app-of-apps"])

    def test_everything_is_inside_the_canvas(self):
        for d in self.every():
            canvas = (0, 0, d.width, d.height)
            rects = [D.rect(b) for b in d.boxes]
            rects += [rect_of(s) for a in d.arrows for s in segments(D.route(d, a))]
            rects += [r for r in (D.label_rect(d, a) for a in d.arrows) if r]
            for r in rects:
                with self.subTest(diagram=d.name, rect=r):
                    self.assertTrue(inside(r, canvas))

    def test_no_box_is_over_another(self):
        for d in self.every():
            for n, a in enumerate(d.boxes):
                for b in d.boxes[n + 1:]:
                    one, two = D.rect(a), D.rect(b)
                    if not overlap(one, two):
                        continue
                    with self.subTest(diagram=d.name, boxes=(a.id, b.id)):
                        self.assertTrue((a.kind in D.GROUPS and inside(two, one)) or (b.kind in D.GROUPS and inside(one, two)))

    def test_every_text_is_inside_its_box(self):
        for d in self.every():
            for box in d.boxes:
                width, height = D.text_size(box.text, box.kind)
                with self.subTest(diagram=d.name, box=box.id):
                    self.assertLessEqual(width, box.w - 2 * D.PADDING)
                    self.assertLessEqual(height, box.h - D.PADDING)

    def test_a_group_title_is_over_no_box_of_the_group_and_under_no_arrow(self):
        for d in self.every():
            for group in (b for b in d.boxes if b.kind in D.GROUPS):
                title = D.title_rect(group)
                for box in d.boxes:
                    if box is not group and box.kind not in D.GROUPS:
                        with self.subTest(diagram=d.name, group=group.id, box=box.id):
                            self.assertFalse(overlap(title, D.rect(box)))
                for a in d.arrows:
                    with self.subTest(diagram=d.name, group=group.id, arrow=(a.source, a.target)):
                        self.assertFalse(any(crosses(s, title) for s in segments(D.route(d, a))))

    def test_arrows_are_straight_lines_that_go_through_no_box(self):
        for d in self.every():
            for a in d.arrows:
                points = D.route(d, a)
                with self.subTest(diagram=d.name, arrow=(a.source, a.target)):
                    for (x1, y1), (x2, y2) in segments(points):
                        self.assertTrue(x1 == x2 or y1 == y2, points)
                    for box in d.boxes:
                        if box.kind in D.GROUPS:
                            continue
                        # an arrow may touch its own two boxes at their sides but not run through them
                        self.assertFalse(any(crosses(s, D.rect(box)) for s in segments(points)), (box.id, points))

    def test_arrows_start_and_end_on_their_boxes(self):
        for d in self.every():
            boxes = {b.id: b for b in d.boxes}
            for a in d.arrows:
                points = D.route(d, a)
                for point, name in ((points[0], a.source), (points[-1], a.target)):
                    x1, y1, x2, y2 = D.rect(boxes[name])
                    with self.subTest(diagram=d.name, arrow=(a.source, a.target), end=name):
                        self.assertTrue(x1 <= point[0] <= x2 and y1 <= point[1] <= y2 and (point[0] in (x1, x2) or point[1] in (y1, y2)), (point, (x1, y1, x2, y2)))

    def test_no_label_is_over_a_box_or_another_label(self):
        for d in self.every():
            labels = [(a, D.label_rect(d, a)) for a in d.arrows if a.text]
            for n, (a, label) in enumerate(labels):
                for box in d.boxes:
                    if box.kind not in D.GROUPS:
                        with self.subTest(diagram=d.name, label=a.text, box=box.id):
                            self.assertFalse(overlap(label, D.rect(box)))
                for group in (g for g in d.boxes if g.kind in D.GROUPS):
                    with self.subTest(diagram=d.name, label=a.text, title=group.id):
                        self.assertFalse(overlap(label, D.title_rect(group)))
                for b, other in labels[n + 1:]:
                    with self.subTest(diagram=d.name, label=a.text, other=b.text):
                        self.assertFalse(overlap(label, other))

    def test_the_steps_of_the_two_flows(self):
        flows = {d.name: sorted(a.text for a in d.arrows if a.text) for d in self.diagrams() if d.name in ("push", "pull")}
        self.assertEqual(flows, {"push": ["1", "2", "3", "4", "5", "6", "7"], "pull": ["1", "2", "3", "4", "5", "6", "7", "webhook"]})


class Tree(Case):
    def texts(self, values=None):
        tree = next(d for d in self.diagrams(values) if d.name == "app-of-apps")
        return {b.id: b.text for b in tree.boxes}, [(a.source, a.target) for a in tree.arrows]

    def test_every_application_of_the_values_file_with_its_wave(self):
        boxes, _ = self.texts()
        self.assertEqual({i: t for i, t in boxes.items() if i.startswith("app-")},
                         {"app-crds": "crds-<env>\nwave -10", "app-front": "front-<env>\nwave -6", "app-stack": "stack-<env>\nwave 0",
                          "app-shop": "shop-<env>\nwave 10", "app-blog": "blog-<env>\nwave 10"})

    def test_the_layers_and_their_projects(self):
        boxes, arrows = self.texts()
        self.assertEqual([boxes[f"layer-{n}"] for n in ("platform", "monitoring", "apps")],
                         ["platform (AppProject)", "monitoring (AppProject)", "apps (AppProject)"])
        self.assertEqual(arrows, [("root", "layer-platform"), ("root", "layer-monitoring"), ("root", "layer-apps")])
        self.assertIn("wave -20", boxes["root"])

    def test_an_application_is_in_the_layer_that_lists_it(self):
        tree = next(d for d in self.diagrams() if d.name == "app-of-apps")
        boxes = {b.id: b for b in tree.boxes}
        for app, layer in (("app-crds", "platform"), ("app-front", "platform"), ("app-stack", "monitoring"), ("app-shop", "apps"), ("app-blog", "apps")):
            self.assertTrue(inside(D.rect(boxes[app]), D.rect(boxes[f"layer-{layer}"])), app)

    def test_a_long_layer_still_fits(self):
        with open(self.values, "a") as f:
            f.write("".join(f"  - name: more{n}\n" for n in range(9)))
        tree = next(d for d in self.diagrams() if d.name == "app-of-apps")
        self.assertEqual(len([b for b in tree.boxes if b.id.startswith("app-")]), 14)
        self.assertTrue(all(inside(D.rect(b), (0, 0, tree.width, tree.height)) for b in tree.boxes))


class Files(Case):
    def written(self):
        D.write(self.out, self.values)
        return self.diagrams()

    def test_a_picture_and_a_drawio_file_of_every_diagram(self):
        for d in self.written():
            with Image.open(os.path.join(self.out, d.name + ".png")) as image:
                self.assertEqual(image.size, (d.width, d.height), d.name)
                self.assertGreater(len(image.getcolors(100000)), 2, d.name)
            self.assertTrue(os.path.isfile(os.path.join(self.out, d.name + ".drawio")))

    def test_the_drawio_file_says_what_the_diagram_says(self):
        for d in self.written():
            cells = ET.parse(os.path.join(self.out, d.name + ".drawio")).getroot().findall(".//mxCell")
            vertices = {c.get("id"): c for c in cells if c.get("vertex")}
            edges = [c for c in cells if c.get("edge")]
            self.assertEqual({i: c.get("value") for i, c in vertices.items()}, {b.id: b.text for b in d.boxes})
            for box in d.boxes:
                geometry = vertices[box.id].find("mxGeometry")
                self.assertEqual([geometry.get(k) for k in ("x", "y", "width", "height")], [str(v) for v in (box.x, box.y, box.w, box.h)])
            self.assertEqual([(e.get("source"), e.get("target"), e.get("value")) for e in edges], [(a.source, a.target, a.text) for a in d.arrows])
            for edge, a in zip(edges, d.arrows):
                points = [(int(p.get("x")), int(p.get("y"))) for p in edge.findall("mxGeometry/Array/mxPoint")]
                self.assertEqual(points, D.route(d, a)[1:-1])
                self.assertEqual("dashed=1" in edge.get("style"), a.dashed)

    def test_arrows_are_drawn(self):
        for d in self.written():
            with Image.open(os.path.join(self.out, d.name + ".png")) as image:
                rgb = image.convert("RGB")
                for a in d.arrows:
                    if a.dashed:
                        continue
                    (x1, y1), (x2, y2) = D.route(d, a)[:2]
                    near = [rgb.getpixel((x1 + (x2 - x1) * 1 // 8, y1 + (y2 - y1) * 1 // 8))]
                    self.assertEqual(near, [D.LINE], (d.name, a.source, a.target))

    def test_check_finds_what_is_not_up_to_date(self):
        self.written()
        args = ["--values", self.values, "--out", self.out, "--check"]
        self.assertEqual(D.main(args), 0)
        picture = os.path.join(self.out, "push.png")
        with Image.open(picture) as image:
            image.copy().save(picture)  # a picture that was not drawn from this file
        self.assertEqual(D.main(args), 1)
        self.written()
        os.remove(os.path.join(self.out, "pull.png"))
        self.assertEqual(D.main(args), 1)
        self.written()
        with open(self.values, "a") as f:
            f.write("  - name: extra\n")
        self.assertEqual(D.main(args), 1)

    def test_the_command_writes(self):
        self.assertEqual(D.main(["--values", self.values, "--out", self.out]), 0)
        self.assertEqual(len(os.listdir(self.out)), 14)


class Committed(Case):
    def test_the_diagrams_of_the_repository_are_up_to_date(self):
        self.assertEqual(D.main(["--values", os.path.join(REPO, "root-app", "values.yaml"), "--out", os.path.join(REPO, "docs", "diagrams"), "--check"]), 0)


DEFECTS = (
    ("diagrams", "a wave ignores the entry", 'wave = waves[layer] + entry.get("wave", 0)', "wave = waves[layer]"),
    ("diagrams", "an application is in the next layer", "for column, layer in enumerate(LAYERS):", "for column, layer in enumerate(LAYERS[1:] + LAYERS[:1]):"),
    ("diagrams", "the tree does not grow", "height = TREE_TOP + 70 + longest * TREE_STEP + 30", "height = TREE_TOP + 70 + 5 * TREE_STEP + 30"),
    ("diagrams", "the drawio file has no arrow", "for n, a in enumerate(d.arrows):", "for n, a in enumerate(()):"),
    ("diagrams", "the drawio file has no corner", "for x, y in points[1:-1]:", "for x, y in ():"),
    ("diagrams", "a dashed arrow is solid in drawio", '("dashed=1;" if a.dashed else "")', '""'),
    ("diagrams", "no arrow is drawn", "draw_line(pen, points, a.dashed)", "pass"),
    ("diagrams", "an arrow runs from the middle", "x, y = (x1, y1 + round((y2 - y1) * at)) if side == \"L\"", "x, y = ((x1 + x2) // 2, (y1 + y2) // 2) if side == \"L\""),
    ("diagrams", "a corner is cut", "return [start, (middle, start[1]), (middle, end[1]), end]", "return [start, end]"),
    ("diagrams", "a picture that is stale passes", 'return image.text.get("drawio") != digest(xml)', "return False"),
    ("diagrams", "a missing picture passes", "if not os.path.isfile(picture):\n        return True", "if not os.path.isfile(picture):\n        return False"),
    ("diagrams", "check never fails", "return 1 if old else 0", "return 0"),
)

if __name__ == "__main__":
    if "--self-test" in sys.argv:
        import selftest
        sys.exit(selftest.self_test("diagrams", __file__, CODE, ("diagrams",), DEFECTS))
    unittest.main()
