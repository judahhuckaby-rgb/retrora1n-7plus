"""The fingerprint drawing of the enrollment screen, from BiometricKitUI's own SVGs in the iOS 10 image.

Result: a line "WIDTH HEIGHT", then one line per ridge: layer (0 = print, 1 = its edges), start point and cubic curves,
in a box 1000 units high or wide, sorted from the core outwards so the ridges can light up in that order."""
import math
import re
import xml.etree.ElementTree as ET

EDGES = (-152.0, 80.0)   # where the edge drawing sits relative to the print

def _matrix(text):
    if not text:
        return 1, 0, 0, 1, 0, 0
    kind, numbers = re.match(r"(\w+)\(([^)]*)\)", text).groups()
    n = [float(x) for x in re.split(r"[ ,]+", numbers.strip())]
    if kind == "translate":
        return 1, 0, 0, 1, n[0], n[1] if len(n) > 1 else 0
    if kind == "scale":
        return n[0], 0, 0, n[-1], 0, 0
    if kind == "matrix":
        return tuple(n)
    raise ValueError(f"unexpected SVG transform: {text}")

def _apply(m, point):
    x, y = point
    return m[0] * x + m[2] * y + m[4], m[1] * x + m[3] * y + m[5]

def _combine(m, n):
    (a, b), (c, d), (e, f) = (_apply((*m[:4], 0, 0), n[:2]), _apply((*m[:4], 0, 0), n[2:4]), _apply(m, n[4:]))
    return a, b, c, d, e, f

def _curves(data):
    """SVG path data as lists of points: the start, then three points per cubic curve."""
    tokens = re.findall(r"[MmCcLlZz]|-?(?:\d+\.?\d*|\.\d+)(?:e-?\d+)?", data)
    paths, at, start, command, i = [], (0, 0), (0, 0), None, 0
    while i < len(tokens):
        if tokens[i].isalpha():
            command, i = tokens[i], i + 1
        if command in "Zz":
            at = start
            continue
        count = {"M": 2, "L": 2, "C": 6}[command.upper()]
        n = [float(x) for x in tokens[i:i + count]]
        i += count
        dx, dy = at if command.islower() else (0, 0)
        points = [(x + dx, y + dy) for x, y in zip(n[::2], n[1::2])]
        if command in "Mm":
            start = points[0]
            paths.append([start])
            command = "l" if command == "m" else "L"   # further pairs are lines
        else:
            paths[-1] += points if count == 6 else [at, *points, *points]
        at = points[-1]
    return [path for path in paths if len(path) > 1]

def _walk(element, matrix):
    matrix = _combine(matrix, _matrix(element.get("transform")))
    if element.tag.endswith("}path"):
        for path in _curves(element.get("d")):
            yield [_apply(matrix, point) for point in path]
    for child in element:
        yield from _walk(child, matrix)

def ridges(drawing, extended):
    identity = (1, 0, 0, 1, 0, 0)
    rows = [(0, path) for path in _walk(ET.parse(drawing).getroot(), identity)]
    rows += [(1, [(x + EDGES[0], y + EDGES[1]) for x, y in path]) for path in _walk(ET.parse(extended).getroot(), identity)]
    xs, ys = zip(*(point for _, path in rows for point in path))
    left, top, scale = min(xs), min(ys), 1000 / max(max(xs) - min(xs), max(ys) - min(ys))
    rows = [(layer, [((x - left) * scale, (y - top) * scale) for x, y in path]) for layer, path in rows]

    def middle(points):
        return sum(x for x, _ in points) / len(points), sum(y for _, y in points) / len(points)

    core = middle([point for layer, path in rows if layer == 0 for point in path])
    rows.sort(key=lambda row: (row[0], math.hypot(middle(row[1])[0] - core[0], (middle(row[1])[1] - core[1]) * 0.8)))
    lines = [f"{(max(xs) - left) * scale:.0f} {(max(ys) - top) * scale:.0f}"]
    lines += [f"{layer} " + " ".join(f"{x:.1f} {y:.1f}" for x, y in path) for layer, path in rows]
    return "\n".join(lines) + "\n"
