"""A diagram-only Excalidraw v2 file. No app state, screenshots or transcript."""
from __future__ import annotations

import secrets
import string
import textwrap
import time
import unicodedata

from .intent import Problem
from .scene import tree_spans, validate_tree

INK, ICE, PAPER = "#10242B", "#C5E6EB", "#EEF5F6"
INDICES = string.digits + string.ascii_uppercase + string.ascii_lowercase


def label_lines(label):
    """Allow space for non-Latin glyphs even when fonts differ on import."""
    wide = any(unicodedata.east_asian_width(ch) in ("W", "F") for ch in label)
    lines = textwrap.wrap(label, 14 if wide else 22, break_on_hyphens=False)
    if not lines:
        raise Problem("A diagram label is empty.")
    return lines


def document(tree):
    if not tree:
        raise Problem("Draw a diagram first. Other drawings can be saved as SVG.")
    tree = validate_tree(tree)
    depths, spans, _ = tree_spans(tree)
    lines = [label_lines(name) for name, _ in tree]
    height = max(80, 36+24*max(map(len, lines)))
    width = max(224, 48+max(
        sum(20 if unicodedata.east_asian_width(ch) in ("W", "F") else
            17 if ch in "MW@%&#" else 12 for ch in line)
        for rows in lines for line in rows
    ))
    # Every shape and label remains independently editable. Bind the arrows
    # to both boxes so that the editor can move them with either endpoint.
    elements = []
    boxes = []
    prefix = secrets.token_hex(7)
    now = int(time.time()*1000)

    def element(kind, x, y, w, h, ink=INK, background="transparent", **attrs):
        n = len(elements)
        obj = dict(id=f"{prefix}-{n}", type=kind, x=x, y=y, width=w, height=h,
                   angle=0, strokeColor=ink, backgroundColor=background, fillStyle="solid",
                   strokeWidth=2, strokeStyle="solid", roughness=0, opacity=100,
                   groupIds=[], frameId=None, index="a"+INDICES[n], roundness=None,
                   seed=secrets.randbits(30)+1, version=1, versionNonce=secrets.randbits(30)+1,
                   isDeleted=False, boundElements=[], updated=now, link=None, locked=False)
        obj.update(attrs)
        elements.append(obj)
        return obj

    for i, (label, _) in enumerate(tree):
        start, end = spans[i]
        x = 48+(start+end-1)*(width+54)/2
        y = 48+depths[i]*(height+106)
        box = element("rectangle", x, y, width, height, background=ICE if i else INK,
                      roundness={"type": 3})
        boxes.append(box)
        text_height = 18*1.15*len(lines[i])
        text = element("text", x+10, y+(height-text_height)/2, width-20, text_height,
                       ink=INK if i else PAPER, text="\n".join(lines[i]), originalText=label,
                       fontSize=18, fontFamily=2, lineHeight=1.15, autoResize=True,
                       textAlign="center", verticalAlign="middle", containerId=box["id"])
        box["boundElements"].append({"id": text["id"], "type": "text"})

    for i, (_, parent) in enumerate(tree):
        if parent < 0:
            continue
        source, dest = boxes[parent], boxes[i]
        dx = dest["x"]-source["x"]
        dy = dest["y"]-source["y"]-height-12
        edge = element("arrow", source["x"]+width/2, source["y"]+height+6,
                       abs(dx), dy, ink="#24738C", points=[[0, 0], [dx, dy]],
                       startBinding=dict(elementId=source["id"], focus=0, gap=6),
                       endBinding=dict(elementId=dest["id"], focus=0, gap=6),
                       startArrowhead=None, endArrowhead="arrow", lastCommittedPoint=None,
                       elbowed=False)
        for endpoint in (source, dest):
            endpoint["boundElements"].append({"id": edge["id"], "type": "arrow"})

    return {"type": "excalidraw", "version": 2, "source": "https://github.com/vasu-devs/paraglide",
            "elements": elements, "appState": {"viewBackgroundColor": "#FFFFFF"}, "files": {}}
