"""Cairo and Pango drawing shared by the actual GTK surface and SVG export."""
from __future__ import annotations

import datetime
import math
from math import cos, sin, pi, tau

import cairo
import gi

gi.require_version("Pango", "1.0")
gi.require_version("PangoCairo", "1.0")
from gi.repository import Pango, PangoCairo
from .scene import tree_spans

INK, PAPER, ICE = "#10242B", "#EEF5F6", "#C5E6EB"
OCEAN, SKY, ROSE = "#087FBB", "#4FCFEC", "#FF777A"


def rgb(col):
    return tuple(int(col[i:i+2], 16)/255 for i in (1, 3, 5))


def color(cr, col, alpha=1):
    cr.set_source_rgba(*rgb(col), alpha)


def box(cr, x, y, w, h, r):
    r = min(r, w/2, h/2)
    cr.new_sub_path()
    cr.arc(x+w-r, y+r, r, -pi/2, 0)
    cr.arc(x+w-r, y+h-r, r, 0, pi/2)
    cr.arc(x+r, y+h-r, r, pi/2, pi)
    cr.arc(x+r, y+r, r, pi, pi*1.5)
    cr.close_path()


def surface(cr, x, y, w, h, r, fill, opacity=1, shadow=True):
    if shadow:
        for spread in (10, 7, 4, 2):
            box(cr, x-spread/2, y+2-spread/4, w+spread, h+spread, r+spread/2)
            color(cr, "#06141B", .035)
            cr.fill()
    box(cr, x, y, w, h, r)
    color(cr, fill, opacity)
    cr.fill()


def layout(cr, value, size, weight=500, width=0, lines=1, center=True):
    label = PangoCairo.create_layout(cr)
    label.set_text(value, -1)
    font = Pango.FontDescription()
    font.set_family("Inter, Cantarell, DejaVu Sans")
    font.set_absolute_size(size * Pango.SCALE)
    font.set_weight(Pango.Weight(weight))
    label.set_font_description(font)
    if center:
        label.set_alignment(Pango.Alignment.CENTER)
    if width and label.get_pixel_size()[0] > width:
        label.set_width(max(1, int(width)) * Pango.SCALE)
        label.set_wrap(Pango.WrapMode.WORD_CHAR)
    if lines:
        label.set_height(-lines)
        label.set_ellipsize(Pango.EllipsizeMode.END)
    label.set_spacing(int(size*.2*Pango.SCALE))
    return label


def write(cr, value, x, y, size=14, fill=INK, **kwargs):
    label = layout(cr, value, size, **kwargs)
    w, h = label.get_pixel_size()
    cr.move_to(round(x-w/2) if kwargs.get("center", True) else round(x), round(y-h/2))
    color(cr, fill)
    PangoCairo.show_layout(cr, label)
    cr.new_path()
    return w, h


def line(cr, x1, y1, x2, y2, col, width=2):
    cr.move_to(x1, y1)
    cr.line_to(x2, y2)
    color(cr, col)
    cr.set_line_width(width)
    cr.stroke()


def dot(cr, x, y, r, col):
    cr.new_sub_path()
    cr.arc(x, y, r, 0, tau)
    color(cr, col)
    cr.fill()


def winning_move(cr, x, y, sign):
    """A small vector drawing in the margin of the scoreboard."""
    cr.save()
    cr.translate(x, y)
    surface(cr, -44, -45, 88, 90, 16, INK, .96, shadow=False)
    cr.set_line_cap(cairo.LINE_CAP_ROUND)
    cr.set_line_join(cairo.LINE_JOIN_ROUND)
    cr.set_line_width(2.5)
    color(cr, ICE)
    if sign == "scissors":
        for side in (-1, 1):
            cr.move_to(17*side, -32)
            cr.line_to(-7*side, -4)
            cr.stroke()
            cr.arc(-12*side, 2, 7.5, 0, tau)
            cr.stroke()
        dot(cr, 0, -12.5, 4, INK)
        dot(cr, 0, -12.5, 2.2, ICE)
    elif sign == "paper":
        cr.move_to(-15, -33)
        for point in ((5,-33), (16,-22), (16,9), (-15,9), (-15,-33)):
            cr.line_to(*point)
        cr.move_to(5, -33)
        cr.line_to(5, -22)
        cr.line_to(16, -22)
        cr.stroke()
        for i, length in enumerate((16, 16, 9)):
            line(cr, -8, -14+i*7, -8+length, -14+i*7, ICE, 2)
    else:
        cr.move_to(-23, -6)
        for point in ((-18,-21), (-4,-29), (13,-25), (23,-9), (15,3), (-7,6), (-20,2)):
            cr.line_to(*point)
        cr.close_path()
        cr.move_to(-18, -21)
        cr.line_to(2, -15)
        cr.line_to(13, -25)
        cr.move_to(2, -15)
        cr.line_to(9, 3)
        cr.stroke()
    write(cr, sign.title(), 0, 26, 14, PAPER, weight=600)
    cr.restore()


def canopy(cr, x, y, size, level=0):
    """A translucent air pocket and three curved fabric panels."""
    cr.save()
    cr.translate(x, y)
    cr.scale(size/64, size/64)
    cr.rotate(-.13)
    gradient = cairo.RadialGradient(6, 10, 2, -1, 0, 32)
    for stop, col, a in [
        (0, "#0365B6", .99), (.47, "#119DD7", .99),
        (.77, "#5FE4F2", .94), (1, "#DCF9FF", .94),
    ]:
        gradient.add_color_stop_rgba(stop, *rgb(col), a)
    for i in range(161):
        angle = tau*i/160
        radius = 27.6 + (1.65+level*2.2)*cos(angle*6+.45) + 1.05*sin(angle*3)
        cr.line_to(cos(angle)*radius, sin(angle)*radius)
    cr.close_path()
    cr.set_source(gradient)
    cr.fill_preserve()
    color(cr, "#CBF5FF", .58)
    cr.set_line_width(1.1)
    cr.stroke()
    # The negative space at the bottom forms the two suspension lines.
    for a, b, c, d, shade in [
        (-16, -14, -7, -6, "#174D69"),
        (-7, -6, 7, -7, "#0B344F"),
        (7, -7, 16, -12, "#145675"),
    ]:
        cr.move_to(a, b+9)
        cr.curve_to(a+1, b+1, c-2, d+1, c, d+9)
        cr.line_to(c*.38, 10.25)
        cr.line_to(a*.38, 10.25)
        cr.close_path()
        color(cr, shade)
        cr.fill()
    cr.move_to(-17, -1)
    cr.curve_to(-14, -17, 10, -20, 17, -4)
    cr.curve_to(7, -10, -9, -9, -17, -1)
    color(cr, "#073450")
    cr.fill()
    cr.restore()


def bubble(cr, text, x, y, maxwidth, ink, paper, scale=1., maxlines=6):
    size = round(18*scale)
    # Pango's negative line limit applies per paragraph, so bound newlines too.
    display = "\n".join(text.splitlines()[:maxlines])
    if len(text.splitlines()) > maxlines:
        display += "…"
    label = layout(cr, display, size, width=maxwidth-38, lines=maxlines)
    # A centred, wrapped layout can have an inset before its widest
    # line. Centre the logical text rectangle, including that origin.
    _, logical = label.get_pixel_extents()
    w, h = logical.width, logical.height
    pad = round(10*min(1.65, scale))
    surface(cr, x-w/2-17, y, w+34, h+pad*2, min(30, 18*scale+3), paper, .97)
    cr.move_to(round(x-w/2)-logical.x, y+pad-logical.y)
    color(cr, ink)
    PangoCairo.show_layout(cr, label)
    cr.new_path()
    return y+h+2*pad


def arrow(cr, ax, ay, bx, by, col, width=3):
    theta = math.atan2(by-ay, bx-ax)
    for stroke, thickness in (("#123744", width+2.5), (col, width)):
        line(cr, ax, ay, bx, by, stroke, thickness)
        for delta in (-.56, .56):
            line(cr, bx, by, bx-14*cos(theta+delta), by-14*sin(theta+delta), stroke, thickness)


def label_position(cx, cy, label_w, width, height, header=None):
    """Keep an automatic label readable without moving the outlined control."""
    margin = label_w/2 + 6
    cx = min(width-margin, max(margin, cx))
    cy = max(22, min(height-22, cy))
    if header:
        half, bottom = header
        distance = half + label_w/2 + 12
        if cy-17 < bottom+8 and abs(cx-width/2) < distance:
            if distance + margin <= width/2:
                cx = width/2 + (distance if cx >= width/2 else -distance)
            else:
                cy = min(height-22, bottom+28)
    return cx, cy


def paint_mark(cr, mark, width, height, header=None):
    x, y, w, h = (v*factor for v, factor in zip(mark.box, (width, height, width, height)))
    cr.save()
    cr.set_line_join(cairo.LINE_JOIN_ROUND)
    cr.set_line_cap(cairo.LINE_CAP_ROUND)
    col = mark.color
    if mark.kind == "number":
        x = min(width-16, max(16, x+3))
        y = min(height-16, max(16, y+3))
        dot(cr, x, y, 14, INK)
        dot(cr, x, y, 12, ICE)
        write(cr, mark.text, x, y, 11, weight=700)
    elif mark.kind in ("arrow", "line"):
        if mark.kind == "line":
            line(cr, x, y, x+w, y+h, col, 3)
        else:
            arrow(cr, x, y, x+w, y+h, col)
    else:
        if mark.kind not in {"label", "point"}:
            if mark.kind == "box":
                box(cr, x-5, y-5, w+10, h+10, 9)
            else:
                cr.save()
                cr.translate(x+w/2, y+h/2)
                cr.scale(max(10, w*.57+6), max(10, h*.58+6))
                cr.arc(0, 0, 1, 0, tau)
                cr.restore()
            color(cr, INK, .72)
            cr.set_line_width(6)
            cr.stroke_preserve()
            color(cr, col)
            cr.set_line_width(3)
            cr.stroke()
        if mark.text:
            size = layout(cr, mark.text, 14, 600, width=210).get_pixel_size()
            label_w = size[0]+26
            cx = x+w/2
            cy = y-40 if y > 85 else y+h+40
            if mark.kind == "label":
                cy = y+h/2
            if mark.kind == "point":
                right = x+w+label_w+90 < width
                cx = x+w+65+label_w/2 if right else x-65-label_w/2
                cy = y+h/2 + (-54 if y > 105 else 54)
            cx, cy = label_position(cx, cy, label_w, width, height,
                                    None if mark.kind == "label" else header)
            if mark.kind == "point":
                arrow(cr, cx, cy, x+w+5 if right else x-5, y+h/2, col)
            surface(cr, cx-label_w/2, cy-17, label_w, 34, 17, INK)
            write(cr, mark.text, cx, cy, 14, PAPER, width=210, weight=600)
    cr.restore()


def clock(cr, x, y, radius, now, railway, ticks, phase=0, seconds=False):
    cr.save()
    cr.translate(x, y)
    cr.scale(radius/200, radius/200)
    cr.set_line_cap(cairo.LINE_CAP_BUTT)
    dot(cr, 1, 4, 204, "#24363B")
    dot(cr, 0, 0, 202, "#12262B")
    dot(cr, 0, 0, 197, "#FAFBF9")
    for minute in range(60):
        a = tau*minute/60-pi/2
        major = minute % 5 == 0
        if major and not railway and not phase:
            write(cr, str(minute//5 or 12), 159*cos(a), 159*sin(a), 24, INK, weight=500)
        elif major or ticks:
            start = 151 if major else 171
            line(cr, start*cos(a), start*sin(a), 186*cos(a), 186*sin(a), INK, 11 if major else 3)
    minutes = now.minute + now.second/60
    hours = now.hour % 12 + minutes/60
    bold = railway or phase >= 2
    for a, length, thick in [(tau*hours/12, 107, 17 if bold else 7),
                              (tau*minutes/60, 152, 12 if bold else 5)]:
        line(cr, -17*sin(a), 17*cos(a), length*sin(a), -length*cos(a), INK, thick)
    dot(cr, 0, 0, 11, INK)
    if railway or phase == 3 or seconds:
        sec = tau*now.second/60
        line(cr, -40*sin(sec), 40*cos(sec), 147*sin(sec), -147*cos(sec), "#DF2244", 4)
        dot(cr, 139*sin(sec), -139*cos(sec), 12, "#DF2244")
        dot(cr, 0, 0, 5, "#DF2244")
    cr.restore()


def paint_clock(cr, s, w, h, top, now):
    side = s.suggestions and w >= 820
    room_h = h-top-40-(160 if s.suggestions and not side else 0)
    radius = min((w-340 if side else w)*.39, room_h*.435, 215*s.scale)
    radius = max(45, radius)
    x, y = w/2 - (128 if side else 0), top + 14 + room_h*.5
    clock(cr, x, y, radius, now, s.clock == "railway", s.ticks, s.progress, s.seconds)
    if s.suggestions:
        cx, cy = (x+radius+150, y) if side else (x, y+radius+92)
        surface(cr, cx-128, cy-78, 256, 156, 21, INK, .96)
        write(cr, "Railway clock", cx-105, cy-49, 18, PAPER, center=False, weight=600)
        for i, title in enumerate(("Replace numerals with bars", "Thicken both hands", "Add a red seconds hand")):
            yy = cy-12+i*30
            if i < s.progress:
                line(cr, cx-104, yy, cx-100, yy+4, "#76DCB8", 2)
                line(cr, cx-100, yy+4, cx-92, yy-5, "#76DCB8", 2)
            else:
                cr.arc(cx-98, yy, 5, 0, tau)
                color(cr, ICE, .6)
                cr.set_line_width(1.5)
                cr.stroke()
            write(cr, title, cx-82, yy, 14, PAPER, center=False, width=201)


def paint_tree(cr, tree, w, h, top):
    depths, spans, leaves = tree_spans(tree)
    points = []
    slot = min(236, (w-24)/leaves)
    rows = max(depths)+1
    step = min(126, (h-top-26)/rows)
    center = top + (h-top)/2
    for i, (label, parent) in enumerate(tree):
        depth = depths[i]
        start, end = spans[i]
        gap = slot*(end-start)
        x, y = w/2+slot*((start+end-leaves)/2), center+(depth-(rows-1)/2)*step
        points.append((x, y, gap))
        if parent >= 0:
            px, py, _ = points[parent]
            cr.move_to(px, py)
            cr.curve_to(px, py+step*.65, x, y-step*.65, x, y)
            color(cr, INK, .80)
            cr.set_line_width(5)
            cr.stroke_preserve()
            color(cr, ICE)
            cr.set_line_width(2)
            cr.stroke()
    for i, ((name, _), (x, y, gap)) in enumerate(zip(tree, points)):
        bw = min(212, gap-10)
        bh = min(64, step*.77)
        surface(cr, x-bw/2, y-bh/2, bw, bh, min(17,bh/3), INK if not i else ICE, .98)
        write(cr, name, x, y, min(16, max(11, bw/8)), PAPER if not i else INK,
              weight=600, width=bw-17, lines=2 if bh >= 46 else 1)


def paint_scene(cr, state, w, h, top=128, now=None, *, header=None):
    now = now or datetime.datetime.now()
    if state.grid:
        cr.save()
        cr.set_dash([3, 5])
        for n in range(1, 10):
            x, y = w*n/10, h*n/10
            for col, size in ((INK, 2.5), (ICE, 1)):
                line(cr, x, 0, x, h, col, size)
                line(cr, 0, y, w, y, col, size)
        cr.set_dash([])
        for n in range(1, 10):
            for x, y in ((w*n/10, h-19), (19, h*n/10)):
                dot(cr, x, y, 14, INK)
                write(cr, str(n*10), x, y, 12, PAPER, weight=600)
        cr.restore()
    if state.clock:
        paint_clock(cr, state, w, h, top, now)
    if state.diagram:
        paint_tree(cr, state.diagram, w, h, top)
    if state.checklist:
        count = len(state.checklist)
        step = min(42, max(25, (h-top-42)/count))
        panel_w = min(345, w-30)
        bx = w/2-panel_w/2
        surface(cr, bx, top, panel_w, step*count+24, 21, INK, .97)
        for i, (name, done) in enumerate(state.checklist):
            y = top + 12 + step*(i+.5)
            dot(cr, bx+28, y, 8, ICE)
            if done:
                line(cr, bx+24, y, bx+27, y+3, INK)
                line(cr, bx+27, y+3, bx+33, y-3, INK)
            else:
                dot(cr, bx+28, y, 6.5, INK)
            write(cr, name, bx+49, y, 15, ICE if done else PAPER, center=False, width=panel_w-62)
    for mark in state.marks:
        paint_mark(cr, mark, w, h, header)
    if state.text:
        bubble(cr, state.text, w/2, top, min(w-28, max(520, w*.60)), state.ink, state.paper, state.scale)
