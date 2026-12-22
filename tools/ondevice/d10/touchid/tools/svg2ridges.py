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

"""Flatten the stroked ridge paths in BiometricKitUI's drawing.svg / extended.svg (from the user's own
iOS 10 IPSW) into a plain list of cubic segments in one shared coordinate frame.
Output lines:  <layer> <x0> <y0> (c x1 y1 x2 y2 x3 y3)*   layer 0 = inner print, 1 = edges."""
import re, sys, xml.etree.ElementTree as ET
NS = '{http://www.w3.org/2000/svg}'

def mat(t):
    if not t: return (1,0,0,1,0,0)
    m = re.match(r'(\w+)\(([^)]*)\)', t); k, a = m.group(1), [float(x) for x in re.split(r'[ ,]+', m.group(2).strip())]
    if k == 'translate': return (1,0,0,1,a[0],a[1] if len(a) > 1 else 0)
    if k == 'matrix': return tuple(a)
    if k == 'scale': return (a[0],0,0,a[1] if len(a) > 1 else a[0],0,0)
    raise ValueError(t)
def mul(A, B):  # A then... returns A*B (apply B first)
    a,b,c,d,e,f = A; g,h,i,j,k,l = B
    return (a*g+c*h, b*g+d*h, a*i+c*j, b*i+d*j, a*k+c*l+e, b*k+d*l+f)
def ap(M, p): a,b,c,d,e,f = M; return (a*p[0]+c*p[1]+e, b*p[0]+d*p[1]+f)

def parse_d(d):
    toks = re.findall(r'[MmCcLlZz]|-?(?:\d+\.?\d*|\.\d+)(?:e-?\d+)?', d)
    i, cmd, cur, start, subs = 0, None, (0,0), (0,0), []
    seg = None
    while i < len(toks):
        if re.match(r'[A-Za-z]', toks[i]): cmd = toks[i]; i += 1
        if cmd in 'Zz': cur = start; continue
        rel = cmd.islower(); C = cmd.upper()
        n = {'M':2,'L':2,'C':6}[C]
        v = [float(x) for x in toks[i:i+n]]; i += n
        pts = [(v[k] + (cur[0] if rel else 0), v[k+1] + (cur[1] if rel else 0)) for k in range(0, n, 2)]
        if C == 'M':
            seg = [pts[0], []]; subs.append(seg); cur = start = pts[0]
            cmd = 'l' if rel else 'L'          # implicit lineto after moveto
        elif C == 'L':
            seg[1].append((cur, pts[0], pts[0])); cur = pts[0]   # line as degenerate cubic
        else:
            seg[1].append(tuple(pts)); cur = pts[2]
    return subs

def walk(el, M, out):
    M = mul(M, mat(el.get('transform')))
    if el.tag == NS + 'path':
        for s0, cs in parse_d(el.get('d')):
            if cs: out.append((ap(M, s0), [tuple(ap(M, p) for p in c) for c in cs]))
    for ch in el: walk(ch, M, out)

layers = []
for f in sys.argv[1:3]:
    out = []; walk(ET.parse(f).getroot(), (1,0,0,1,0,0), out); layers.append(out)
for li, out in enumerate(layers):
    for s0, cs in out:
        print(li, '%.2f %.2f' % s0, ' '.join('c ' + ' '.join('%.2f %.2f' % p for p in c) for c in cs))
