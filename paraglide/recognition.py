"""Opt-in visual targets inside the user's private app display.

OCR uses local, in-memory images. Visual model output can propose a single
reviewed click or drag. Both paths recheck the app and the pixels at the
proposed locations, including changes during recognition and review.
"""
from __future__ import annotations

from collections import defaultdict
from io import BytesIO
import os
import subprocess

from .actions import operate
from .controls import Rect, norm, short
from .helpers import environment, helper
from .intent import Command, Problem
from .planner import window_pixels


def match_words(tsv, query):
    """Return one whole phrase on a single OCR line, in source pixels."""
    words = norm(query).split()
    if not words or len(words) > 12 or len(query) > 120:
        raise Problem("Use up to twelve words of visible text.")
    rows = defaultdict(list)
    for line in tsv.splitlines():
        cells = line.split("\t", 11)
        if len(cells) != 12 or cells[0] != "5":
            continue
        try:
            x, y, w, h = (int(i) for i in cells[6:10])
            confidence = float(cells[10])
        except ValueError:
            continue
        if w > 0 and h > 0 and min(x, y) >= 0 and cells[11].strip():
            rows[tuple(cells[1:5])].append((norm(cells[11]), x, y, x+w, y+h, confidence))
    matches = []
    for row in rows.values():
        for index in range(len(row)-len(words)+1):
            section = row[index:index+len(words)]
            if [word[0] for word in section] != words:
                continue
            left = min(n[1] for n in section)
            top = min(n[2] for n in section)
            right = max(n[3] for n in section)
            bottom = max(n[4] for n in section)
            matches.append((Rect(left, top, right-left, bottom-top), min(n[5] for n in section)))
    if not matches:
        raise Problem(f"Couldn't find “{short(query)}”. Check the spelling or use the grid.")
    if len(matches) > 1:
        raise Problem("Those words appear more than once. Use a longer label or the grid.")
    result, confidence = matches[0]
    if not 65 <= confidence <= 100:
        raise Problem("The label is unclear. Check the text or use the grid.")
    return result


def locate(pixels, label):
    program = helper("tesseract")
    if not program:
        raise Problem("Install Tesseract with English data to recognise visible words.")
    buf = BytesIO()
    scale = 2 if pixels.width <= 1440 else 1
    image = pixels.convert("L")
    if scale > 1:
        image = image.resize((image.width*scale, image.height*scale))
    image.save(buf, "PNG")
    try:
        out = subprocess.run([program, "stdin", "stdout", "-l", "eng", "--psm", "11", "tsv"],
                             input=buf.getvalue(), stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                             env={**environment("tesseract", os.environ), "OMP_THREAD_LIMIT": "2"},
                             check=True, timeout=9)
    except (OSError, subprocess.SubprocessError):
        raise Problem("Text recognition failed. Check Tesseract's English data.") from None
    r = match_words(out.stdout.decode("utf-8", "replace"), label)
    if r.x+r.w > image.width or r.y+r.h > image.height:
        raise Problem("The recognised area is outside the window.")
    return Rect(r.x//scale, r.y//scale, max(1, r.w//scale), max(1, r.h//scale))


def check_pixels(task, snap, pixels, boxes):
    fresh = task.observe()
    if fresh.target != snap.target or fresh.bounds != snap.bounds or fresh.form_state() != snap.form_state():
        raise Problem("That app changed. Check the target before trying again.")
    current = window_pixels(fresh, task.screen)
    for b in boxes:
        crop = (b.x, b.y, b.x+b.w, b.y+b.h)
        if pixels.crop(crop).tobytes() != current.crop(crop).tobytes():
            raise Problem("The image changed. Check the target before trying again.")


def region_pixels(region, bounds):
    """Round an entire predicted region out to client pixels."""
    x, y = region.x*bounds.w//1000, region.y*bounds.h//1000
    right = ((region.x+region.w)*bounds.w+999)//1000
    bottom = ((region.y+region.h)*bounds.h+999)//1000
    return Rect(x, y, right-x, bottom-y)


def solid_target(pixels, guess):
    """Tighten a close prediction around one isolated, flat-colour shape.

    Return both the target and the entire area that must stay unchanged.
    A busy background, label, hole, clipped edge or large shift keeps the
    original prediction. This never searches the rest of the image.
    """
    from PIL import Image, ImageChops
    original = guess, guess
    if min(guess.w, guess.h) < 10 or max(guess.w, guess.h) > 320:
        return original
    dx, dy = max(5, guess.w//3), max(5, guess.h//3)
    area = Rect(guess.x-dx, guess.y-dy, guess.w+2*dx, guess.h+2*dy)
    if area.intersect(Rect(0, 0, *pixels.size)) != area:
        return original
    sample = pixels.crop((area.x, area.y, area.x+area.w, area.y+area.h)).convert("RGB")
    bg = sample.getpixel((0, 0))
    fg = sample.getpixel((area.w//2, area.h//2))
    if max(abs(a-b) for a, b in zip(fg, bg)) < 48:
        return original

    def distance(color):
        red, green, blue = ImageChops.difference(sample, Image.new("RGB", sample.size, color)).split()
        return ImageChops.lighter(ImageChops.lighter(red, green), blue)

    # Only allow a thin antialiased boundary between the fill and background.
    solid = distance(fg).point(lambda d: 255 if d <= 6 else 0)
    inside = solid.getbbox()
    edge = distance(bg).point(lambda d: 255 if d > 6 else 0).getbbox()
    if not inside or not edge or max(abs(i-j) for i, j in zip(inside, edge)) > 2:
        return original
    a, b, c, d = edge
    if min(a, b, area.w-c, area.h-d) < 2:
        return original
    box = Rect(area.x+a, area.y+b, c-a, d-b)
    for old, new, size, span in ((guess.x, box.x, guess.w, box.w), (guess.y, box.y, guess.h, box.h)):
        if abs(span-size) > size*.3 or abs(new+span//2-old-size//2) > min(16, size*.18):
            return original
    mask = solid.crop(inside)
    if mask.histogram()[255] < box.w*box.h*.45:
        return original
    # Require a single unbroken run on every row and column.
    for view in (mask, mask.transpose(Image.Transpose.TRANSPOSE)):
        raw = view.tobytes()
        previous = 0, view.width
        for offset in range(0, len(raw), view.width):
            row = raw[offset:offset+view.width]
            start, end = row.find(b"\xff"), row.rfind(b"\xff")+1
            if start < 0 or b"\x00" in row[start:end] or start >= previous[1] or end <= previous[0]:
                return original
            previous = start, end
    if not solid.getpixel(((a+c)//2, (b+d)//2)):
        return original
    return box, area


def apply_visual(task, snap, pixels, cmd, boxes, description):
    if not task.opts.get("control"):
        raise Problem("Image input requires a private desktop.")
    r = snap.bounds
    expected = [snap.target.pid, snap.target.title, r.x, r.y, r.w, r.h]

    def verify():
        check_pixels(task, snap, pixels, boxes)

    verify()
    # Visual targets always need one approval, including in hands-free mode.
    operate(task, cmd, "model", window=expected, verify=verify, description=description)


def handle_text(task, snap, cmd):
    pixels = window_pixels(snap, task.screen)
    b = locate(pixels, cmd.text)
    r = snap.bounds
    label = Rect(b.x+r.x, b.y+r.y, b.w, b.h)
    if cmd.target not in {"click", "right click", "double click"}:
        mark = dict(kind="box", box=label.relative(task.screen), text=short(cmd.text))
        task.send("marks", marks=[mark], text="")
        return
    gesture = Command("gesture", cmd.target, "px", f"{label.x+label.w//2},{label.y+label.h//2}")
    apply_visual(task, snap, pixels, gesture, [b], f"Recognised text · {short(cmd.text)}\n")


def image_gesture(cmd, bounds, pixels=None, regions=()):
    """Translate model coordinates relative to a verified client area."""
    coords = [int(v) for v in cmd.text.split(",")]
    points, boxes = [], []
    if regions and len(coords) != 2*len(regions):
        raise Problem("The visual target count changed. Try the instruction again.")
    for i, (u, v) in enumerate(zip(coords[::2], coords[1::2])):
        x = round(u*(bounds.w-1)/1000)
        y = round(v*(bounds.h-1)/1000)
        if regions:
            guess = region_pixels(regions[i], bounds)
            box, guard = solid_target(pixels, guess)
            if guard != guess:
                x, y = box.x+box.w//2, box.y+box.h//2
            boxes.append(guard)
        points += [bounds.x+x, bounds.y+y]
        boxes.append(Rect(x-15, y-15, 31, 31).intersect(Rect(0, 0, bounds.w, bounds.h)))
    if len(points) == 4 and points[:2] == points[2:]:
        raise Problem("I couldn't separate the start and end of the drag.")
    return Command("gesture", "click" if cmd.op == "tap_at" else "drag", "px",
                   ",".join(map(str, points))), boxes


def handle_model(task, snap, cmd):
    if not (task.opts.get("vision") and task.opts.get("control") and task.planner.pixels):
        raise Problem("Image actions require vision on a private desktop.")
    gesture, boxes = image_gesture(cmd, snap.bounds, task.planner.pixels, task.planner.regions)
    apply_visual(task, snap, task.planner.pixels, gesture, boxes, "Suggested by the local vision model\n")
