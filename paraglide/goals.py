"""User-only routing for agent requests. Never parse a model reply as a command."""
from __future__ import annotations

import re

from .intent import Command, strip_intro

# A correction can replace an unapproved plan. A transcript cannot approve it.
CORRECTION = re.compile(
    r"^(?:(?:hey )?(?:para ?)?glide[, .!]+)?(?:please[ ,]+)?"
    r"(?:(?:actually|instead|wait|no|sorry|on second thought|one more thing|"
    r"correction|i meant|change that|scratch that)[,.! ]+|"
    r"(?:make (?:it|that|this)|revise|replace|reword|shorten|change|omit|"
    r"keep|remove|only include|leave out|add|include|use .+ instead)\b)",
    re.I,
)

NOTE = r"(?:text (?:file|document)|note|document|txt file)"
NEW_NOTE = re.compile(
    rf"^(?:create|make|save|take) (?:me )?a (?:new )?{NOTE}"
    r"(?:[.!?]*$| (?:about|with|of|for|from|on|containing|listing|explaining|using|based on|"
    r"including|summari[sz]ing|that|reminding|saying|titled|describing)\b)", re.I)
SAVE = re.compile(
    rf"^(?:save|export|write) (?:this|it|that|the result|the draft|the list|the answer)"
    rf" (?:as|to|in|into) a (?:new )?{NOTE}[.!?]*$", re.I)
COMPOSE = re.compile(r"^(?:make|create|draft|write|prepare|compose|summari[sz]e|turn|list|"
                     r"give me|generate|use|read|collect|organize|organise|plan|extract)\b", re.I)
NEGATIVE = re.compile(r"\b(?:never|without|don['’]?t|do not|no need to|avoid|not|no|if|unless)\b", re.I)
LITERAL = re.compile(r"^(?:type|enter|append|say|show text|fill|set)\b|^(?:write|put) [\"“']", re.I)
REFERENCE = r"(?:that|it|those|the (?:previous |last )?(?:result|answer|draft|list|summary))"


def capability_question(text):
    """Match questions about the running agent, never quoted work or a named launch."""
    value = re.sub(r"[^\w'’]+", " ", text.casefold()).strip().replace("’", "'")
    value = re.sub(r"^(?:(?:hi|hello|hey|okay|ok|so|please|(?:para ?)?glide) )+", "", value)
    return bool(re.fullmatch(
        r"(?:(?:tell me )?what (?:all )?(?:(?:can|could|do) you|you can) (?:actually |really )?do"
        r"|what (?:kind(?:s)? of )?(?:work|tasks|things|actions) can you (?:do|perform|handle)"
        r"|what are (?:your (?:abilities|capabilities|limitations|features|functions)|you capable of)"
        r"|(?:can you|could you|are you able to|do you) (?:actually |really |directly )?"
        r"(?:do (?:anything|things|stuff|everything|(?:some )?(?:work|tasks))"
        r"|(?:open|launch|start|use|control|operate|interact with) (?:any |other |my |some |different )?"
        r"(?:apps|applications|programs|windows)(?: and (?:do (?:things|work|tasks)|use them))?"
        r"|(?:execute|run) (?:system |shell |terminal )?commands))"
        r"(?: (?:for me|here|right now|on (?:my|the|this) (?:laptop|computer|desktop|pc)|in linux))*", value))


def transfer_previous(user):
    return bool(re.match(rf"^(?:put|paste|place|copy|insert|use) {REFERENCE} (?:in|into|to|as|on)\b",
                         strip_intro(user), re.I))


def uses_previous(user):
    """Only carry content across tasks when the user explicitly refers to it."""
    value = strip_intro(user)
    return (transfer_previous(value) or save_previous(value)
            or bool(re.match(rf"^(?:(?:turn|convert|transform) {REFERENCE} (?:into|to)\b|"
                             rf"(?:using|based on|from) {REFERENCE}\b|"
                             rf"(?:what|how) about\b)", value, re.I)))


def wants_document(user):
    """Recognise a requested side effect, never a phrase inside quoted copy."""
    value = strip_intro(user)
    if (NEGATIVE.search(value) or LITERAL.match(value)
            or re.search(r"\b(?:overwrite|replace|send|publish|upload|quote|repeat|dictate|"
                         r"desktop|downloads|folder|directory|path|filename|named|called)\b"
                         r"|[\"“”‘/\\]|(?:^|\s)'|\.txt\b", value, re.I)):
        return False
    if NEW_NOTE.match(value) or SAVE.fullmatch(value):
        return True
    if not COMPOSE.match(value) or re.match(r"^write (?:the )?(?:words?|phrase|sentence|message)\b", value, re.I):
        return False
    parts = re.split(r"(?:\s+|[,.!;]\s+)(?:(?:and )?then |and )|[,.!;]\s+", value, flags=re.I)
    return len(parts) > 1 and bool(SAVE.fullmatch(strip_intro(parts[-1])))


def save_previous(user):
    return bool(SAVE.fullmatch(strip_intro(user)))


def retracts(user):
    value = strip_intro(user).casefold().strip(".?! ,")
    if re.fullmatch(r"(?:(?:no|wait)[,.! ]+)?(?:not yet|i changed my mind|"
                    r"i(?: am|['’]m) not sure|(?:wait|hold on|hang on|pause)"
                    r"(?: for)? (?:a|one) (?:sec|second|minute|moment))(?: please)?", value):
        return True
    return (value in {"no", "no thanks", "skip it", "forget it", "scratch that", "stop working",
                      "leave it", "leave it alone", "cancel the change", "don't do that"}
            or bool(re.search(r"\b(?:do not|don['’]t|never|no need to|stop|without) "
                              r"(?:save|saving|apply|applying|edit|editing|write|writing|make changes)\b", value)))


def revision(text, *, reviewing=False):
    value = text.strip()
    match = CORRECTION.match(value)
    # During review, accept a clear editing imperative after a hesitation
    # or a mistranscribed introductory adverb. Keep the full instruction.
    # This can only replace the proposal with another review.
    if not match and reviewing:
        lead = re.match(r"^(?:\w+ly|um+|uh+|well|okay|ok|please)[,!. ]+"
                        r"(?=make (?:it|that|this)\b|revise\b|reword\b|shorten\b|change (?:it|that|this)\b)",
                        value, re.I)
        if lead and not NEGATIVE.search(lead[0]):
            value = value[lead.end():]
            match = CORRECTION.match(value)
    if not match or len(value.split()) < 2:
        return False
    # "Actually, what time is the meeting?" supersedes the task. A question
    # must not inherit permission to create a file from the previous goal.
    return not read_only(value) and not read_only(value[match.end():])


def read_only(text):
    """A question or request for explanation never grants editing tools."""
    value = strip_intro(text).casefold()
    if re.match(r"^(?:read|find|summari[sz]e|show|check)\b", value) and re.search(
            r"\b(?:and|then|to)\s+(?:please )?(?:put|write|edit|draft|update|change|"
            r"fill|copy|create|compose|enter|add|place|paste|set|make|complete)\b", value):
        return False
    return bool(re.match(r"^(?:what|who|when|whose|where|why|which|how|is|are|am|was|were|did|does|"
                         r"has|have|would it|should|could i|can i|can we|do (?:i|you|we)|"
                         r"explain|teach|show|guide|tell|describe|summari[sz]e|read|find|locate|"
                         r"check whether|help me understand|compare)\b", value)
                or re.search(r"\b(?:do not|don['’]?t|never|without) (?:change|edit|modify|write|touch|click)\b", value))


def route(text, commands, revising=False):
    """Preserve literal dictation and direct controls, including their review rules."""
    if not commands or commands[0].op in {"stop", "quit"}:
        return commands
    value = strip_intro(text)
    if not value:
        return commands
    agent = [Command("agent", text=text)]
    # Resolve every app before starting the first one. In particular “open
    # X then type …” must never send input to whatever happens to be active.
    from .launch import launch_text
    if launch_text(value) and (commands[0].op in {"ask", "open"}):
        return agent
    if revising or uses_previous(text) or any(c.op == "ask" for c in commands):
        return agent
    if (re.match(r"^(?:set|fill)\b", value, re.I) and not re.search(r'["“”]', value)
            and re.search(r"\b(?:from the|from my|based on|using|according to)\b", value, re.I)):
        return agent
    if LITERAL.match(value):
        return commands
    if wants_document(value):
        return agent
    if len(commands) != 1:
        return commands
    cmd = commands[0]
    # The literal grammar is deliberately permissive. Distinguish requests
    # for new writing and multi-part work from "use Mousepad" or "read Status".
    if cmd.op in {"use", "read", "watch", "open", "mark", "point", "click", "fill", "append"}:
        if (re.search(r"\b(?:and|then|using|based on|from|into|so that|about|to (?:write|draft|"
                      r"make|fill|create|find|put|update|summari[zs]e|extract|complete|prepare|"
                      r"get|compare|check|read|add|copy|change|decide|choose))\b", value, re.I)
                or re.match(r"^write\b", value, re.I)):
            return agent
    if cmd.op == "checklist" and re.search(r"\b(?:for|from|based on|using|about)\b", value, re.I):
        return agent
    return commands
