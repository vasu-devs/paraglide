"""A small, deterministic vocabulary for fast, unambiguous instructions.

Only the user can enter this grammar. Model output uses the separate, narrower
action schema in planner.py. Keep literal text intact, including 'then' and
punctuation inside a message.
"""
from __future__ import annotations

import re
from dataclasses import dataclass


class Problem(Exception):
    """Something the user can resolve without a traceback."""


@dataclass(frozen=True)
class Command:
    op: str
    target: str = ""
    text: str = ""
    arg: str = ""


COLORS = {
    "white": "#FFFFFF", "black": "#101719", "ice": "#C5E6EB",
    "red": "#FF5263", "blue": "#589DFF", "pink": "#FF91C1",
    "green": "#68DFAD", "yellow": "#FFE273", "orange": "#FFAD61",
    "purple": "#C6A7FF", "cyan": "#4FCFEC", "grey": "#A9BCC0",
    "gray": "#A9BCC0", "teal": "#69DED6", "navy": "#16375C",
}
COLOUR = r"(?:#[a-f0-9]{6}|" + "|".join(COLORS) + ")"
STOP = {"stop", "stop now", "stop that", "stop the task", "stop this task", "cancel",
        "cancel that", "cancel the task", "cancel this task", "cancel it", "cancel that step",
        "wait", "pause", "hold on", "never mind", "nevermind"}
QUIT = {"end session", "end the session", "quit paraglide", "hang up", "end the call", "exit paraglide"}
HEY_GLIDE = re.compile(r"\bhey[\s,.!?–—-]*(?:para[\s-]*)?glide\b[\s,.!?:;–—-]*", re.I)
LOCAL = {
    "help", "hear", "clear", "undo", "answer", "style", "size", "clock",
    "railway", "refine", "suggest", "apply", "diagram", "branch", "geometry",
    "checklist", "check", "export", "faster", "slower", "map_start", "map_end", "grid",
}


def unquote(s: str) -> str:
    s = s.strip()
    if len(s) > 1 and (s[0], s[-1]) in {('"', '"'), ("'", "'"), ("“", "”")}:
        return s[1:-1]
    return s


def strip_intro(s: str) -> str:
    return re.sub(
        r"^(?:(?:hey\s+)?para\s*glide\b[,\s]*|(?:okay|ok|please|actually|now|and then|and|"
        r"could you|can you|would you|will you|(?:what )?i(?:'d|’d| would) like you to(?: do is)?|"
        r"i want you to|let's|just|also|so|alright|all right)\b[,\s]+)+",
        "", s.strip(), flags=re.I,
    ).strip()


def sequence(text: str) -> list[Command]:
    if not text.strip() or len(text) > 4000 or "\x00" in text:
        raise Problem("Give me a task in 1 to 4,000 characters.")
    text = re.sub(r"^\s*(?:and )?then[ ,]+", "", text, flags=re.I)
    # Spoken two-field drafting. Everything after "write" is literal body
    # text, even if the speaker goes on to mention sending or deleting.
    draft = re.fullmatch(
        r'(?:set|make) (?:the |this )?subject (?:to )?([^"“”\n,]{1,120}?),? (?:and|then) write[, ]+(.+)',
        strip_intro(text), re.I | re.S,
    )
    if draft and not draft[1].startswith("'"):
        return [Command("fill", "Subject", draft[1]), Command("fill", "Body", unquote(draft[2]))]
    parts = []
    # Split only a deliberate separator, and never inside quoted payloads.
    start, quote = 0, None
    separators = r'''["“”]|(?<!\w)'|'(?!\w)|[ \t]+(?:and\s+)?then[ \t]+|\n+'''
    for match in re.finditer(separators, text, re.I):
        token = match[0]
        if token in {'"', '“', '”', "'"}:
            if token == quote:
                quote = None
            elif not quote and token != '”':
                quote = '”' if token == '“' else token
        elif not quote:
            before = strip_intro(text[start:match.start()])
            if re.match(r"^(?:type|write|fill|append|say|show text|set|enter|add)\b", before, re.I):
                if not before.endswith(('"', '”', "'")):
                    continue
            parts.append(before)
            start = match.end()
    parts.append(text[start:])
    result = [parse(p) for p in parts if p.strip()]
    if len(result) > 12:
        raise Problem("Try up to twelve steps at a time.")
    if any(c.op in ("stop", "quit") for c in result):
        return [next(c for c in result if c.op in ("stop", "quit"))]
    if len(result) > 1 and any(c.op == "ask" for c in result):
        # Do not execute half of a request where we don't know the rest.
        return [Command("ask", text=text)]
    return result


def format_command(s: str) -> Command | None:
    """A fixed set of rich-text operations in a labelled WebKit field."""
    def field(value):
        if not value or value.casefold() in ("email", "e-mail", "draft"):
            return "Body"
        return unquote(value)

    target = r"(?: (?:in|of) (?:the )?([^\n]+))?"
    m = re.fullmatch(r'(underline|bold|italici[sz]e) (?:every (?:instance|occurrence) of |all instances of |the word )?'
                     r'("[^"]+"|“[^”]+”|[^\n]+?)'+target, s, re.I)
    if m:
        verb = m[1].casefold()
        return Command("format", field(m[3]), unquote(m[2]), "italic" if verb.startswith("italic") else verb)
    # A brief pause often makes the recogniser punctuate a single request
    # as two questions. Accept only a closed set of style follow-ups.
    m = re.fullmatch(r"(?:make|give) (?:each|every) paragraph (?:its own|a different|a distinct) "
                     r"(font(?:[,.?!]? and (?:a different |its own )?size)?|size)"
                     r"(?: (?:in|of) (?:the )?([^.,!?;\n]+))?"
                     r"(?:[.!?,] (?:really )?(?:go (?:wild|crazy)|have fun|be creative)(?: with it)?)?", s, re.I)
    if m:
        option = m[1].casefold()
        return Command("format", field(m[2]), arg="fonts-sizes" if " and " in option else option+"s")
    m = re.fullmatch(r"(?:(?:can|could|shall) we (?:add|try|use) (?:some )?(?:\w+ )?fonts?[?!.] )?"
                     r"(?:let['’]s )?(?:use|see|add|try) (?:some )?(?:(large|big) )?"
                     r"(comic sans|monospace|sans serif|sans-serif|serif) in (?:the )?([^.,?!;\n]+)"
                     r"(?:[,.!?] (?:some )?(large|big) \2)?", s, re.I)
    if m:
        family = {"comic sans": "comic",
                  "monospace": "mono", "sans serif": "sans", "sans-serif": "sans", "serif": "serif"}
        name = family[m[2].casefold()]
        if m[1] or m[4]:
            name = "large-"+name
        return Command("format", field(m[3]), arg=name)
    return None


def parse(original: str) -> Command:
    raw = strip_intro(original)
    s = raw.rstrip(" .?!,")
    low = s.casefold()

    def match(pattern):
        return re.fullmatch(pattern, s, re.I | re.S)

    if re.sub(r"[, ]+please$", "", low) in STOP:
        return Command("stop")
    # A negative imperative withdraws the current request. Don't pass it
    # through to a planner that might lose the negation.
    if match(r"(?:(?:no|wait|hold on)[, ]+)?(?:do not|don['’]t|never)\s+.+"):
        return Command("stop")
    if re.sub(r"[, ]+please$", "", low) in QUIT:
        return Command("quit")
    if low in {"help", "?", "what can you do", "examples", "show help"} or raw == "?":
        return Command("help")
    if low in {"hear me", "hear me now", "are you listening", "hello", "hi", "are you there"}:
        return Command("hear")
    if access_question(original):
        return Command("access")
    if low in {"clear", "clear that", "get rid of that", "clear the screen", "clear all",
               "clear annotations", "erase that", "clear the overlay", "clear everything",
               "remove that", "hide that", "dismiss"}:
        return Command("clear")
    if low in {"undo", "undo that", "go back one step", "undo annotation"}:
        return Command("undo")
    if low in {"show grid", "show the grid", "grid", "hide grid", "hide the grid"}:
        return Command("grid", text="hide" if low.startswith("hide") else "show")
    if m := match(r"(find|locate|highlight|circle|point to|click|right click|double click) (?:the )?(?:visible |screen )?text (.+)"):
        return Command("ocr", m[1].casefold(), unquote(m[2]))
    if low in {"go faster", "go even faster", "speed up", "faster", "go as fast as possible"}:
        return Command("faster")
    if low in {"go slower", "slow down", "slower"}:
        return Command("slower")
    if low in {"save drawing", "save the drawing", "save as svg", "export svg", "export", "save it as svg"}:
        return Command("export")
    if match(r"(?:export|save)(?: (?:it|the diagram|the map))?(?: as| to)? (?:an? )?excal[ia]?draw(?: file)?"):
        return Command("export", arg="excalidraw")
    if m := match(r"(?:make|write|change|turn|set|put)\s+(?:(?:the|it|that|this|those|your)\s+)*(?:(background|text|reply|answer|colour|color)\s+)?(?:in |to |color |colour )*(" + COLOUR + ")"):
        name = m[2].lower()
        return Command("style", (m[1] or "").lower(), COLORS.get(name, name))
    if m := match(r"(?:(?:make|set) )?(?:(?:it|that|this|the text|the answer|the clock|even|a little|much|way|really|a lot) )*(bigger|smaller|larger|huge|normal size|twice as big|bolder)"):
        return Command("size", text=m[1].lower(), arg="2" if re.search(r"way|twice|huge|much", low) else "1")
    if match(r"(?:show|draw|create|make|display)(?: me)? (?:a |the |an )?(?:live |analog |analogue |school |railway |swiss |station )*clock(?:.*)?"):
        return Command("clock", text="railway" if "railway" in low or "swiss" in low else "school")
    if match(r".*(?:show|suggest|ideas|how (?:can|could) we).*(?:railway|swiss|improve|refine|polish).*"):
        return Command("suggest")
    if match(r"(?:make|turn|change|switch|convert).*(?:swiss|railway|station clock).*"):
        return Command("railway")
    if match(r"(?:add|draw|move|start|animate|refine|include|use|make|show).*(?:minute ticks|seconds? hand|current time|hand shapes|minute marks|hour hand|minute hand|the numbers).*"):
        return Command("refine", text=low)
    if match(r"(?:(?:apply|implement|do|make) (?:those|them|it|those changes|the changes)|apply|check them off as you (?:go|do))"):
        return Command("apply")
    if match(r"(?:apply|implement) (?:those|them|those changes) (?:in|on) .+"):
        return Command("apply", arg="external")
    if m := match(r"(?:map|diagram) (?:our|this|the) (?:conversation|discussion|meeting) (?:on|about)[ :]+(.+)"):
        return Command("map_start", text=unquote(m[1]), arg="conversation")
    if m := match(r"(?:start|draw|create|make) (?:a )?live (?:diagram|mind map)(?: of| for| about)?[ :]+(.+)"):
        return Command("map_start", text=m[1])
    if match(r"(?:stop|finish|end) (?:the )?(?:live )?(?:diagram|mind map|mapping)"):
        return Command("map_end")
    if m := match(r"(?:draw|make|show|create)\s+(?:me )?(?:a |an )?(?:diagram|flow ?chart|mind map)(?: of| for| about)?[ :]+(.+)"):
        return Command("diagram", text=m[1])
    if m := match(r"(?:add|put) (.+?) (?:under|below|beneath) (.+)"):
        return Command("branch", target=unquote(m[2]), text=m[1])
    if m := match(r"rename (?:the )?(?:branch|node) (.+?) to (.+)"):
        return Command("branch", unquote(m[1]), unquote(m[2]), "rename")
    if m := match(r"move (?:the )?(?:branch|node) (.+?) (?:under|below|beneath) (.+)"):
        return Command("branch", unquote(m[1]), unquote(m[2]), "move")
    if m := match(r"(?:remove|delete) (?:the )?(?:branch|node) (.+)"):
        return Command("branch", unquote(m[1]), arg="remove")
    if m := match(r"(?:(?:draw|make|show|create) (?:a )?)?(?:checklist|to-do list|todo list)(?: of)?[ :]+(.+)"):
        return Command("checklist", text=m[1])
    if m := match(r"(?:check off|tick off|mark done) (.+)"):
        return Command("check", target=unquote(m[1]))
    if m := match(r"(?:draw |show |put )?(?:a |an )?(circle|ring|rectangle|box|arrow|line|label)(?: (.+?))? (?:at|from) (\d{1,3})%?[, ]+(\d{1,3})%?(?: (?:to|size) (\d{1,3})%?[, ]+(\d{1,3})%?)?"):
        return Command("geometry", m[1].lower(), unquote(m[2] or ""), ",".join(v for v in m.groups()[2:] if v))
    if low == "windows" or match(
            r"(?:(?:list|show)(?: me)? (?:all )?(?:my |the )?(?:open |running )?(?:apps|windows|applications)"
            r"|(?:which|what) (?:apps|windows|applications) (?:are (?:open|running)|can you see|do i have open)"
            r"|what(?:'s|’s| is) (?:open|running) on (?:my|the) (?:computer|desktop|laptop))"
            r"(?: (?:on (?:my|the) (?:computer|desktop|laptop)|right now|currently|now|please))*"):
        return Command("windows")
    if match(r"(?:what|which) (?:installed )?(?:apps|applications|programs|windows) "
             r"(?:can you|are you able to) (?:open|launch|start)(?: for me)?"
             r"|(?:list|show)(?: me)? (?:my |the )?(?:installed|available) (?:apps|applications|programs)"):
        return Command("launchers")
    if match(r"use (?:the |a |an )?(?:word|phrase|term|font|color|colour|style|tone)\b.*"):
        return Command("ask", text=original.strip())
    if fmt := format_command(s):
        return fmt
    if m := match(r"sign (?:it|the email|the draft)(?: with|,)? ([^\n]{1,120})"):
        return Command("append", "Body", "\n\n"+unquote(m[1]))
    if m := match(r"(?:use|target|work in|work with|switch to) (.+)"):
        return Command("use", unquote(m[1]))
    if (match(r"(?:show|list) (?:the )?(?:controls|targets|numbers)")
            or low in {"inspect", "number the controls", "what do you see",
                       "what's on my screen", "what is on my screen"}):
        return Command("inspect")
    if m := match(r"(circle|highlight|outline|box|point to|show me|where is|where's|find|locate|mark|read|watch) (?:the )?(.+)"):
        verb = m[1].lower()
        op = {"read": "read", "watch": "watch", "point to": "point"}.get(verb, "mark")
        return Command(op, unquote(re.sub(r" button$", "", m[2], flags=re.I)), arg="box" if verb in {"box", "outline", "highlight"} else "circle")
    if m := match(r"(?:press|hit) (?:the )?(left|right|up|down|enter|return|tab|backspace|escape|space)(?: (?:arrow|key))?"):
        return Command("key", m[1].lower())
    if low in {"left", "right", "up", "down"}:
        return Command("key", low)
    from .actions import direct_input
    if extra := direct_input(s):
        return extra
    if low in {"send it", "send the email", "send the message", "send this email", "send this message"}:
        return Command("click", "Send")
    if low in {"compose", "compose an email", "compose a new email", "new email"}:
        return Command("click", "Compose")
    if m := match(r"(?:click|press|hit|activate|tap|push|choose|select|toggle)(?: on)? (?:the )?(.+?)(?: button)?"):
        return Command("click", unquote(m[1]))
    if m := match(r"scroll (up|down)(?: (?:in|on) (.+))?"):
        return Command("scroll", m[2] or "", arg=m[1].lower())
    if m := match(r"(?:address|write) (?:it|this|the email|the message) to (.+)"):
        return Command("fill", "Recipient", unquote(m[1]))
    if m := re.fullmatch(r"""(?:type|write|enter|append|put) ("[^"]+"|“[^”]+”|'[^']+'|.+?) (?:into|in|to) (?:the )?([^\n]+)""", raw, re.I | re.S):
        if not (raw.endswith(('"', '”')) and not m[1].endswith(('"', '”'))):
            return Command("append" if low.startswith("append ") else "fill", unquote(m[2].rstrip(".?!")), unquote(m[1]))
    if m := re.fullmatch(r"(?:set|fill|make|change|replace) (?:the )?(.+?) (?:to|with|as) (.+)", raw, re.I | re.S):
        if re.search(r"[.?!]\s|\n", m[1]):
            return Command("ask", text=original.strip())
        return Command("fill", unquote(m[1]), unquote(m[2]))
    if m := re.fullmatch(r"(?:make|set) (?:the )?(subject|recipient|title|body|message|to|cc|bcc) (.+)", raw, re.I | re.S):
        return Command("fill", m[1], unquote(m[2]))
    if m := re.fullmatch(r"(type|write|append|enter) (.+)", raw, re.I | re.S):
        return Command("append", "", unquote(m[2]))
    if m := re.fullmatch(r"(?:say|display|show text|caption) (.+)", raw, re.I | re.S):
        return Command("answer", text=unquote(m[1]))
    if m := match(r"(?:open|launch|start|go to) (.+)"):
        return Command("open", unquote(m[1]))
    return Command("ask", text=original.strip())


def access_question(text: str) -> bool:
    """Check the running session instead of asking a model to guess its permissions."""
    value = re.sub(r"[^\w'’]+", " ", text.casefold()).strip()
    return bool(re.fullmatch(
        r"(?:(?:hi|hello|hey|okay|ok|so|please|(?:para ?)?glide) )*"
        r"(?:(?:(?:can|could|do) you|are you able to) (?:see|use|control|read|interact with) "
        r"(?:my|the|this|your|my current|the current|the active) "
        r"(?:screen|desktop|computer|laptop|browser|app|application|window|page)"
        r"|do you have (?:full )?access to (?:my|this|the) (?:screen|desktop|computer|laptop|app|window)"
        r"|what can you (?:see|click|control)(?: here| on (?:my|the) screen| in this (?:app|window))?)"
        r"(?: (?:right now|now|please))?", value))


def mic_question(text: str) -> bool:
    """Only direct questions about this assistant's audio input."""
    value = re.sub(r"[^\w'’]+", " ", text.casefold()).strip().replace("’", "'")
    return bool(re.fullmatch(
        r"(?:(?:hi|hello|hey|okay|ok|so|please|(?:para ?)?glide) )*"
        r"(?:(?:(?:can|could|do) you|are you able to|why (?:can't|don't) you) "
        r"(?:hear|listen to|understand|recognize|recognise|pick up) (?:me|my voice|my audio|what i'm saying)"
        r"|(?:are you|why (?:aren't you|are you not)) listening(?: to (?:me|my voice))?"
        r"|(?:is (?:my|the) (?:mic|microphone|voice input|voice wake) (?:working|on|muted|off))"
        r"|do i (?:need|have) to say (?:hey (?:para ?)?glide|the wake (?:word|phrase)) every time"
        r"|(?:mic|microphone) (?:check|test))(?: (?:right now|now|clearly|properly|at all|please))?", value))


def wake_control(text: str) -> str:
    """Match a complete microphone instruction, never a substring of a draft."""
    value = strip_intro(text).casefold().rstrip(" !?,.")
    value = re.sub(r"[, ]+please$", "", value)
    if value in {"turn on", "wake up", "listen", "start listening", "turn on voice",
                 "turn on the microphone", "turn on the mic", "turn the mic on", "turn the microphone on"}:
        return "arm"
    if value in {"mute", "mute yourself", "mute the microphone", "mute microphone",
                 "mute the mic", "mute mic", "stop listening", "turn off the microphone",
                 "turn off the mic", "turn off voice", "turn off"}:
        return "mute"
    if value in {"go to sleep", "go back to sleep", "stand by", "standby"}:
        return "standby"
    if value in {"stay with me", "keep listening", "start a conversation", "start conversation mode"}:
        return "talk"
    if value in {"read my lips", "read lips", "switch to lip reading", "start lip reading"}:
        return "lips"
    return ""


def voice_text(text: str, wake: str = "") -> str:
    value = text.strip()
    interrupt = strip_intro(value).casefold().rstrip(" .!?,")
    if re.sub(r"[, ]+please$", "", interrupt) in STOP | QUIT:
        return value
    if wake:
        m = re.match(r"^(?:hey[, ]+)?"+re.escape(wake)+r"(?:\b[, .!?]*)", value, re.I)
        if not m:
            return ""
        value = value[m.end():]
    value = re.sub(r"^(?:(?:um|uh|oh|yeah|cool|great|okay|ok|that's great)\b[, .!]+)+", "", value, flags=re.I)
    # Continuous listening bypasses the wake detector, so Whisper may
    # include the name, or a mic check and the request in one transcript.
    # Only unwrap a leading address/check before an explicit launch. Never
    # search the middle of dictation for an action or bypass a required wake.
    request = value
    while address := HEY_GLIDE.match(request):
        request = request[address.end():]
    request = re.sub(r"^(?:para[\s-]*)?glide\b[\s,.!?:;–—-]+", "", request, flags=re.I)
    check = re.match(r"^(.{1,96}?)(?:[,.!?;]+\s*|\s+and\s+)(.+)$", request, re.I)
    if check and mic_question(check[1]):
        request = check[2]
    if request != value:
        from .launch import launch_text
        if launch_text(request):
            return request
    return value


def spoken(text: str, wake: str = "") -> list[Command]:
    """Isolate safe visual follow-ups in conversation. Never mine sentences
    for actions in other apps. A wake phrase, when set, gates every new turn.
    """
    value = voice_text(text, wake)
    if not value:
        return []
    if re.fullmatch(r"(?:hey\b[^?!.]{0,35}[, ]+)?(?:can|could) you hear me(?: now)?[.? !]*", value, re.I):
        return [Command("hear")]
    # Fast navigation can arrive as a sequence or several one-word turns.
    # Require a *whole* directional utterance. "Is that right?" is not a move.
    tokens = [t for t in re.split(r"[\s,.!?;]+", value.lower()) if t]
    if tokens and tokens[-1] in {"okay", "thanks", "please"}:
        tokens.pop()
    if tokens and all(t in {"up", "down", "left", "right", "then", "and"} for t in tokens):
        moves = [Command("key", t) for t in tokens if t not in {"then", "and"}]
        if 1 <= len(moves) <= 12:
            return moves
    result = sequence(value)
    if len(result) == 1 and result[0].op == "ask":
        for sentence in re.split(r"(?<=[.!?])\s+", value):
            op = parse(sentence)
            if op.op in {"clear", "size", "style", "hear", "clock", "suggest", "refine", "apply"}:
                return [op]
    return result
