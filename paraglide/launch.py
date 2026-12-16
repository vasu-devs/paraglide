"""Resolve explicit user requests to Linux launchers. Never execute model text."""
from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path
import re
import time
from urllib.parse import urlsplit

from .controls import PRIVATE, norm, short
from .intent import Problem, strip_intro, unquote

# The matching vocabulary is deliberately separate from executable names. An
# alias must identify an installed, visible desktop entry, never a command line.
ALIASES = {
    "brave-browser": ("brave browser", "brave web browser"),
    "google-chrome": ("chrome", "chrome browser", "google chrome browser"),
    "firefox": ("firefox browser", "mozilla firefox"),
    "org.gnome.TextEditor": ("gnome text editor",),
    "org.gnome.Calculator": ("gnome calculator", "calculator app"),
    "org.gnome.Nautilus": ("nautilus", "gnome files"),
    "org.kde.dolphin": ("dolphin file manager",),
    "com.microsoft.VSCode": ("vs code", "v s code", "vs code editor"),
    "code": ("vs code", "v s code", "vs code editor"),
    "org.gnome.Terminal": ("gnome terminal",),
    "org.xfce.mousepad": ("mouse pad",),
}
DEFAULTS = {
    "browser": "x-scheme-handler/https", "web browser": "x-scheme-handler/https",
    "internet browser": "x-scheme-handler/https", "file manager": "inode/directory",
    "file explorer": "inode/directory", "file browser": "inode/directory",
    "text editor": "text/plain", "editor": "text/plain", "notepad": "text/plain",
}
APP_WORDS = r"(?:app|application|program)"
START = re.compile(r"^(?:open(?: up)?|launch|start|bring up|pull up|go to) (?:me )?(.+)$", re.I | re.S)
JOIN = re.compile(r"(?:[,.;]\s+|\s+(?:and(?: then)?|then|along with|as well as)\s+)"
                  r"(?:(?:and(?: then)?|then) )?", re.I)
WORK = re.compile(r"^(?:write|type|enter|put|fill|draft|compose|make|create|add|prepare|"
                  r"summari[sz]e|edit|paste|read|copy|select|choose|show|click|press|"
                  r"check|find|calculate|search|look up|use|tell|list|set|scroll|take|"
                  r"append|insert|draw|go to|navigate|visit|save|give)\b", re.I)
COUNTS = {"two": 2, "three": 3, "couple of": 2}
NEW_WINDOW = ("new-window", "new-empty-window")
SITES = {"youtube": "www.youtube.com", "you tube": "www.youtube.com", "google": "www.google.com",
         "gmail": "mail.google.com", "github": "github.com", "wikipedia": "www.wikipedia.org"}


def launch_text(text):
    text = re.sub(r"^(?:i need you to|go ahead and|do me a favou?r and|kindly) ", "", strip_intro(text), flags=re.I)
    match = START.fullmatch(strip_intro(text))
    return match[1].strip() if match else ""


def dictation(work, original, speech):
    """Keep dictated words out of both the model and the launcher parser."""
    match = re.fullmatch(r"(type|enter|append|write)[ ,]+(.+)", work, re.I | re.S)
    if not match:
        return None
    value = match[2].strip()
    quoted = re.fullmatch(r'''(?:"(.+)"|“(.+)”|'(.+)')[.!?]?''', value, re.S)
    if quoted:
        return next(part for part in quoted.groups() if part)
    if match[1].casefold() == "write":
        return None  # “write a welcome message” is a composition request.
    # Whisper often ends the whole request with the punctuation of "Can
    # you ...?". Leave questions in the dictated text itself intact.
    if (speech and re.search(r"\b(?:can|could|will|would) you\b", original[:len(original)-len(work)], re.I)
            and not re.match(r"(?:what|why|where|when|who|which|how|can|could|would|will|should|"
                             r"do|did|does|have|has|are|am|is|was|were)\b", value, re.I)):
        value = value.removesuffix("?")
    return value


def _key(label):
    return re.sub(r"[\s-]+", " ", norm(label))


def _property(app, key, *args, default=None):
    # Newer PyGObject exposes some GioUnix methods only on the type.
    getter = getattr(type(app), "get_" + key, None)
    return getter(app, *args) if getter else default


def _visible():
    from gi.repository import Gio
    return [a for a in Gio.AppInfo.get_all() if a.get_id() and a.should_show()]


def _class(app):
    return _key(_property(app, "startup_wm_class") or "")


def _app_names(app):
    return {_key(app.get_name()), _key(app.get_display_name())}


def _default(kind, apps):
    from gi.repository import Gio
    app = Gio.AppInfo.get_default_for_type(kind, False)
    if not app:
        return []
    exact = [a for a in apps if a.get_id() == app.get_id()]
    # A desktop may use a hidden URL router. Match the visible browser by its
    # registered window class instead of running the router without a URL.
    wm = _class(app)
    return exact or [a for a in apps if wm and _class(a) == wm]


def installed_apps(name, apps=None):
    """Prefer exact menu names. Ambiguous results must be resolved by the user."""
    apps = _visible() if apps is None else apps
    key = _key(name)
    exact = [a for a in apps if key in _app_names(a)]
    if exact:
        return exact
    if key in DEFAULTS:
        default = _default(DEFAULTS[key], apps)
        if default:
            return default
    if key in {"terminal", "terminal emulator"}:
        choices = [a for a in apps if "TerminalEmulator" in
                   (_property(a, "categories") or "").split(";")]
        preferred = os.environ.get("TERMINAL", "")
        return [a for a in choices if preferred and a.get_executable() == preferred] or choices
    return [a for a in apps if key in ALIASES.get(a.get_id().removesuffix(".desktop"), ())
            or any(len(n) >= 5 and n.replace(" ", "") == key.replace(" ", "")
                   for n in _app_names(a))]


def _identity_names(app):
    """A document title alone must never make an unrelated window writable."""
    app_id = app.get_id().removesuffix(".desktop")
    names = {_key(app_id), *_app_names(app), _class(app)}
    program = Path(app.get_executable() or "").name
    if program not in {"sh", "bash", "env", "python", "python3", "flatpak", "snap", "electron"}:
        names.add(_key(program))
    return names - {""}


def _new_window_action(app):
    actions = type(app).list_actions(app) if hasattr(type(app), "list_actions") else ()
    return next((name for name in NEW_WINDOW if name in (actions or ())), None)


def _active_app(desktop, apps):
    """Resolve an unnamed new window only when the active app advertises one."""
    from .desktop import hypr_window
    active = hypr_window()
    name = active.get("class")
    if not active:
        try:
            target, _, _ = desktop.choose()
            name = target.app
        except Problem:
            return None
    matches = [a for a in apps if name and _key(name) in _identity_names(a)
               and _new_window_action(a) and not _property(a, "boolean", "Terminal")]
    return matches[0] if len(matches) == 1 else None


def menu_examples():
    """Return only launchable menu names. This does not authorise an action."""
    apps = [a for a in _visible() if not _property(a, "boolean", "Terminal")]
    choices = []
    for name in ("Calculator", "Text Editor", "browser", "file manager", "Files", "VS Code",
                 "Firefox", "Chrome", "LibreOffice Writer", "Mousepad", "Settings", "Terminal"):
        matches = installed_apps(name, apps)
        if len(matches) == 1:
            choices.append(short(matches[0].get_name(), 32))
    if not choices:
        choices = sorted(short(a.get_name(), 32) for a in apps)
    if not choices:
        return "I couldn't find any graphical apps in the Linux application menu."
    return ("Some apps I can open with your approval are " + ", ".join(list(dict.fromkeys(choices))[:8]) +
            f". Try “Open {choices[0]}”.")


@dataclass(frozen=True)
class Launch:
    app: object
    new: bool = False

    @property
    def name(self):
        return short(self.app.get_display_name())

    def start(self):
        from gi.repository import GLib
        app = self.app
        try:
            if self.new and (action := _new_window_action(app)):
                type(app).launch_action(app, action, None)
                return
            if not app.launch([], None):
                raise Problem(f"Linux declined to open {self.name}.")
        except GLib.Error:
            raise Problem(f"Linux couldn't launch {self.name}. Check its application menu entry.") from None


def _request(piece, apps, desktop):
    piece = re.sub(r"(?:[ ,]+(?:for me|please|thanks|right now))+$", "", piece.strip(" .?!,"), flags=re.I)
    name = re.sub(r"^(?:(?:both|the|an?|my|our|default|one|me) )+", "", piece, flags=re.I)
    new = bool(re.match(r"^(?:new|another|separate) ", name, re.I))
    name = re.sub(r"^(?:new|another|separate) ", "", name, flags=re.I)
    count = 1
    if match := re.fullmatch(r"(\d{1,4}|two|three|four|five|couple of) "
                             r"(?:new |separate )?(.+? )?windows?(?: (?:in|for|of) (.+))?", name, re.I):
        number = match[1].casefold()
        count = int(number) if number.isdecimal() else COUNTS.get(number, 4)
        if not 1 <= count <= 3:
            raise Problem("Ask for one to three windows at a time.")
        name = (match[2] or match[3] or "").strip()
        new = True
    if match := re.fullmatch(r"window (?:of|in|for) (.+)|(.+?) window", name, re.I):
        name, new = match[1] or match[2], True
    name = unquote(re.sub(rf"^{APP_WORDS} (?:called|named) ", "", name, flags=re.I))
    if new and desktop and name.casefold() in {"", "window"}:
        if app := _active_app(desktop, apps):
            return [Launch(app, True)] * count
    if not name or re.fullmatch(rf"(?:(?:some|a few|multiple|several|two|three|\d+) )?"
                                rf"(?:windows?|{APP_WORDS}s?)", name, re.I):
        raise Problem("Which apps should I open? Say “Open Calculator and Text Editor” or “Open two Brave windows”.")
    matches = installed_apps(name, apps)
    if not matches and (suffix := re.fullmatch(rf"(.+) {APP_WORDS}", name, re.I)):
        matches = installed_apps(suffix[1], apps)
    if len(matches) > 1:
        choices = ", ".join(dict.fromkeys(short(a.get_name(), 28) for a in matches[:5]))
        raise Problem(f"Several launchers match “{short(name, 36)}”. Which one? {choices}.")
    if not matches:
        raise Problem(f"I couldn't find “{short(name, 44)}” in the app menu. Say “Which apps can you open?”")
    app, = matches
    if _property(app, "boolean", "Terminal"):
        raise Problem("Choose a graphical app. I can't run command-line tools for you.")
    return [Launch(app, new)] * count


def plan(value, apps=None, *, desktop=None):
    """Resolve the entire app list before opening anything. Preserve the task verbatim."""
    apps = _visible() if apps is None else apps
    value = value.strip()
    value = re.sub(r"^(?:both )?(?:these |the following )?(?:two|three|2|3) "
                   r"(?:apps|applications|windows)\s*[:,.-]\s*", "", value, flags=re.I)
    # Never split text after a dictation/task verb. A trailing “and open …”
    # there is data for the task, not another launch.
    steps, start, work = [], 0, ""
    for match in JOIN.finditer(value):
        piece = value[start:match.start()]
        rest = strip_intro(value[match.end():])
        if not rest:
            break
        if re.fullmatch(r"(?:please|thanks|for me)", rest.strip(" .!?"), re.I):
            break
        steps.extend(_request(launch_text(piece) or piece, apps, desktop))
        start = match.end()
        if WORK.match(rest) or (re.match(r"^open ", rest, re.I) and site_address(rest[5:])):
            work = rest
            break
    if not work:
        piece = strip_intro(value[start:])
        steps.extend(_request(launch_text(piece) or piece, apps, desktop))
    if len(steps) > 3:
        raise Problem("Ask for up to three windows at a time.")
    return steps, work


def _windows(desktop, names):
    try:
        return {(t.pid, t.path): t for t, _, _ in desktop.windows()
                if _key(t.app) in names and not PRIVATE.search(t.title)}
    except Problem:
        return {}


def _mapped(names):
    from .desktop import hypr_clients
    return {(pid, address) for pid, address, wm in hypr_clients() if _key(wm) in names}


def _start_one(task, step, index, total, needs_target):
    """A launch request is not evidence of a new or accessible window."""
    names = _identity_names(step.app)
    before = _windows(task.desktop, names)
    if needs_target and not step.new and len(before) == 1:
        return next(iter(before.values())), f"Using the open {step.name} window."
    position = f"{index} of {total} · " if total > 1 else ""
    label = f"a new {step.name} window" if step.new else step.name
    task.approve(f"{position}Open {label}?\n{step.app.get_id()}")
    task.send("working", text="Opening " + short(step.name, 24))
    before = _windows(task.desktop, names)
    clients = _mapped(names)
    step.start()
    start = time.monotonic()
    deadline = start + (6 if needs_target else 3)
    mapped_at = None
    while True:
        windows = _windows(task.desktop, names)
        fresh = windows.keys() - before.keys()
        if len(fresh) == 1:
            target = windows[next(iter(fresh))]
            return target, f"Opened {step.name}."
        if len(fresh) > 1:
            return None, f"Several {step.name} windows appeared. Choose one by title."
        mapped = _mapped(names)
        now = time.monotonic()
        if mapped - clients:
            # Hyprland can report a surface before GTK registers it with
            # AT-SPI. A mapped window alone can never receive an edit.
            if mapped_at is None:
                mapped_at = now
            if not needs_target and now-mapped_at >= .7:
                return None, f"Opened {step.name}. I can't see its controls yet."
        elif not step.new and (windows or mapped) and now-start >= .7:
            if len(windows) == 1:
                return next(iter(windows.values())), f"{step.name} is open."
            if not needs_target or len(windows) > 1:
                return None, f"{step.name} is open."
        if now >= deadline:
            if mapped - clients:
                return None, f"Opened {step.name}, but I can't see its controls."
            return None, f"Requested {step.name}. I couldn't verify {'a new' if step.new else 'a'} window."
        time.sleep(.12)


def site_address(value):
    """A complete user-supplied address, spoken domain or common site name. No model guesses."""
    value = value.strip()
    if value.startswith(("https://", "http://")):
        return value
    label = norm(value.strip(" .!,?"))
    host = SITES.get(label, re.sub(r" dot ", ".", label))
    if re.fullmatch(r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+"
                    r"(?:com|org|net|edu|gov|dev|io|in|co|uk|app|ai|me|us|de|fr|au|ca)", host):
        return "https://" + host
    return ""


def open_address(address, approve, browser=None):
    from gi.repository import Gio
    try:
        url = urlsplit(address)
        valid = (url.scheme in {"https", "http"} and url.hostname and url.username is None
                 and url.password is None and address.isprintable() and "\\" not in address
                 and not any(c.isspace() for c in address))
    except ValueError:
        valid = False
    if not valid:
        raise Problem("Use a full web address without credentials.")
    if browser:
        app = browser.app
        if (not app.supports_uris() or "x-scheme-handler/"+url.scheme not in (app.get_supported_types() or ())
                or browser.new):
            raise Problem("Name a web browser without a window count, or say “Open” and a full web address.")
        approve(f"Open this address in {browser.name}?\n{app.get_id()}\n{address}")
        if not app.launch_uris([address], None):
            raise Problem(f"{browser.name} declined that address.")
        return f"Asked {browser.name} to open {url.hostname}. I couldn't verify the page."
    approve("Open this address in your default browser?\n" + address)
    if not Gio.AppInfo.launch_default_for_uri(address, None):
        raise Problem("Your browser declined that address.")
    return "Asked the default browser to open the address."


def open_apps(task, value, *, allow_work=False):
    """Only called with original user words, never proposed actions or app contents."""
    if task.opts.get("control"):
        raise Problem("Open files from inside the private app. Use ParaGlide Wake to launch other apps.")
    if task.opts.get("web"):
        raise Problem("This session is restricted to its own web window. Use ParaGlide Wake to launch other apps.")
    if task.opts.get("pinned"):
        raise Problem("This session is limited to the selected app. Use ParaGlide Wake to launch other apps.")
    # Don't let an old answer reappear after a failed or cancelled launch.
    task.send("say", text="")
    address = site_address(value)
    steps, work = ([], "") if address else plan(value, desktop=task.desktop)
    if work and (url := re.fullmatch(r"(?:go to|visit|navigate to|open) (.+)", work, re.I)):
        address = site_address(url[1])
        if not address or len(steps) != 1:
            raise Problem("Name one browser and a web address, for example “Open Brave and go to example dot org”.")
    if address:
        task.send("say", text=open_address(address, task.approve, steps[0] if steps else None))
        task.target = None
        task.numbers = {}
        task.send("numbers", value={})
        task.send("target", target=None)
        return ""
    if work and not allow_work:
        raise Problem("Open the app first, then ask for the next step.")
    receipts = []
    for index, step in enumerate(steps, 1):
        final = index == len(steps)
        target, message = _start_one(task, step, index, len(steps), bool(work and final))
        receipts.append(message)
        task.send("say", text=" ".join(receipts))
        task.numbers = {}
        task.send("numbers", value={})
        task.target = None
        task.send("target", target=None)
        if work and final:
            if not target:
                raise Problem("I stopped before the next step. Choose an accessible window with “List windows”.")
            task.target = target
    return work
