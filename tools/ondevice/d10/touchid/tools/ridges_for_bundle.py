#!/usr/bin/env python3
# Skeuse - iOS 6.1.4 on iPhone SE (1st gen, A9).
# Copyright (C) 2026  KiwiOnGit
#
# This program is free software: you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation, either version 2 of the License, or
# (at your option) any later version.
#
# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
# GNU General Public License for more details.
#
# You should have received a copy of the GNU General Public License
# along with this program.  If not, see <https://www.gnu.org/licenses/>.

"""ridges.txt (from svg2ridges.py) -> bundle ridge file.
Aligns the edge layer to the inner print, normalises to a 0..1000 box (y down), and sorts each layer
by distance from the print's core so ridges can be lit in order.
Output: first line 'W H'; then '<layer> x0 y0 x1 y1 x2 y2 x3 y3 ...' (start point then cubic triples)."""
import sys, math
EDGE_DX, EDGE_DY = -152.0, 80.0
rows = []
for line in open(sys.argv[1]):
    f = line.split(); L = int(f[0]); n = [float(x) for x in f[1:] if x != 'c']
    pts = [(n[i], n[i+1]) for i in range(0, len(n), 2)]
    if L == 1: pts = [(x + EDGE_DX, y + EDGE_DY) for x, y in pts]
    rows.append((L, pts))
xs = [p[0] for _, ps in rows for p in ps]; ys = [p[1] for _, ps in rows for p in ps]
x0, y0 = min(xs), min(ys); s = 1000.0 / max(max(xs) - x0, max(ys) - y0)
W, H = (max(xs) - x0) * s, (max(ys) - y0) * s
inner = [p for L, ps in rows if L == 0 for p in ps]
cx = (sum(p[0] for p in inner) / len(inner) - x0) * s; cy = (sum(p[1] for p in inner) / len(inner) - y0) * s
out = []
for L, ps in rows:
    q = [((x - x0) * s, (y - y0) * s) for x, y in ps]
    mx = sum(p[0] for p in q) / len(q); my = sum(p[1] for p in q) / len(q)
    out.append((L, math.hypot(mx - cx, (my - cy) * 0.8), q))
out.sort(key=lambda r: (r[0], r[1]))
print('%d %d' % (round(W), round(H)))
for L, _, q in out: print(L, ' '.join('%.1f %.1f' % p for p in q))
