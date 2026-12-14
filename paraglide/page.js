// Runs in an isolated WebKit script world, inside the optional private window.
// The caller supplies data as a JSON value. No task can provide a selector,
// URL, script, arbitrary keystroke or screen coordinate.
(request => {
    "use strict";
    const error = message => ({error: message});
    const cache = globalThis.__paraglide ??= {
        nodes: new WeakMap(), revisions: new WeakMap(), counter: 0,
        page: Array.from(crypto.getRandomValues(new Uint32Array(4))).join("-"),
    };
    const keyFor = node => {
        if (!cache.nodes.has(node)) cache.nodes.set(node, String(++cache.counter));
        return cache.nodes.get(node);
    };
    const clean = s => (s || "").replace(/\s+/g, " ").trim().slice(0, 256);
    // Keep markup inside this isolated world. Two visually different drafts
    // can have exactly the same text. Only a revision token crosses the pipe.
    const revisionFor = el => {
        const markup = el.innerHTML;
        if (markup.length > 32768) return String(++cache.counter);
        let entry = cache.revisions.get(el);
        if (!entry || entry.markup !== markup) {
            entry = {markup, key: String(++cache.counter)};
            cache.revisions.set(el, entry);
        }
        return entry.key;
    };
    const simpleDraft = el => {
        if (el === document.body || el === document.documentElement ||
            el.getAttribute("contenteditable") === "plaintext-only" || el.innerHTML.length > 16384)
            return false;
        const parts = el.querySelectorAll("*");
        if (parts.length > 180) return false;
        for (const part of parts) {
            if (!part.matches("div,p,span,br,u,em,strong,b,i") ||
                part.matches("[contenteditable],[inert],[hidden],[aria-hidden=true],[role]"))
                return false;
            const style = getComputedStyle(part);
            if (style.display === "none" || style.visibility !== "visible" || Number(style.opacity) === 0)
                return false;
        }
        return true;
    };
    const controls = [];
    const elements = new Map();
    let protectedContent = false, partial = false;
    const selector = [
        "input:not([type=hidden])", "button", "a[href]", "textarea", "select",
        "[role=button]", "[role=checkbox]", "[role=switch]", "[role=link]",
        "[contenteditable=true]", "[contenteditable='']", "[contenteditable=plaintext-only]", "h1", "h2", "h3",
        "[role=status]", "output", "p", "li", "iframe",
    ].join(",");
    const isPrivate = /\b(password|passcode|passphrase|secret|pin|otp|one.time|verification code|credit card|security code|card number|cvv|cvc|access token|api key|private key|seed phrase|cc-number|cc-csc|cc-exp)\b/i;
    const candidates = document.querySelectorAll(selector);
    for (let i = 0; i < candidates.length; i++) {
        if (controls.length >= 150 || i >= 1200) { partial = true; break; }
        const el = candidates[i];
        if (el.closest('[hidden],[inert],[aria-hidden=true]')) continue;
        const r = el.getBoundingClientRect();
        const style = getComputedStyle(el);
        if (style.visibility !== "visible" || Number(style.opacity) === 0 ||
            !r.width || !r.height || r.top >= innerHeight || r.left >= innerWidth ||
            r.bottom <= 0 || r.right <= 0) continue;
        if (el.tagName === "IFRAME") { partial = true; continue; }
        const type = (el.getAttribute("type") || "").toLowerCase();
        const editable = el.matches('input,textarea') || el.isContentEditable;
        const toggle = el.matches('input[type=checkbox],input[type=radio],[role=checkbox],[role=switch]');
        const clickable = el.matches('button,a[href],input[type=button],input[type=submit],[role=button],[role=link]') || toggle;
        const disabled = el.matches(':disabled,[aria-disabled=true]');
        const labels = Array.from(el.labels || [], n => n.innerText).join(" ");
        const labelled = (el.getAttribute("aria-labelledby") || "").split(/\s+/)
            .map(id => document.getElementById(id)?.innerText || "").join(" ").trim();
        let name = clean(el.getAttribute("aria-label") || labelled || labels || el.placeholder || el.title);
        const attributes = [name, el.name, el.id, el.autocomplete].join(" ").replace(/_/g, " ");
        if (type === "password" || type === "file" || isPrivate.test(attributes)) {
            protectedContent = true;
            continue;
        }
        if (el.parentElement?.closest("[contenteditable]")) continue;
        if (el.isContentEditable && el.querySelector("input,textarea,select,iframe,[contenteditable]")) {
            protectedContent = true;
            continue;
        }
        if (!clickable && !editable && el.querySelector("input,textarea,[contenteditable],button,a[href]")) continue;
        let role = "label", value = "", state = disabled ? "disabled" : "", revision = "";
        const ops = [];
        if (clickable) {
            role = toggle ? "check box" : el.matches("a") ? "link" : "button";
            name ||= clean(el.innerText || el.value);
            if (toggle && !disabled) state = el.checked || el.getAttribute("aria-checked") === "true" ? "checked" : "unchecked";
            if (!disabled && name) ops.push("click");
        } else if (editable) {
            role = "entry";
            value = el.isContentEditable ? el.innerText : el.value;
            const plain = el.isContentEditable ? !el.childElementCount || el.innerHTML === "<br>" :
                el.matches("textarea") || ["", "text", "email", "search", "tel", "url"].includes(type);
            if (el.isContentEditable) revision = revisionFor(el);
            if (!disabled && !el.readOnly && el.getAttribute("aria-readonly") !== "true" &&
                value.length <= 4096) {
                if (plain) ops.push("fill", "append");
                if (el.isContentEditable && simpleDraft(el)) {
                    if (!plain) ops.push("append");
                    if (value.trim()) ops.push("format");
                }
            }
        } else {
            value = el.matches("select") ? el.selectedOptions[0]?.text || "" : el.innerText;
            name ||= clean(value);
        }
        if (!name && !value && !ops.length) continue;
        const key = keyFor(el);
        elements.set(key, el);
        const x = Math.max(0, r.x), y = Math.max(0, r.y);
        controls.push({key, role, name, state, revision, ops, value: String(value || "").slice(0, 4096),
                       focused: el === document.activeElement,
                       box: [x, y, Math.min(innerWidth, r.right)-x, Math.min(innerHeight, r.bottom)-y].map(Math.round)});
    }
    const page = cache.page;
    // Keep the visible wrappers alive only until the next observation.
    cache.visible = elements;
    const visible = {page, controls, partial, protected: protectedContent, width: innerWidth, height: innerHeight};
    if (request.op === "observe") return visible;
    if (request.page !== page) return error("The page changed. Check the new page first.");
    if (request.op === "scroll") {
        if (!["up", "down"].includes(request.arg)) return error("Choose up or down.");
        const old = scrollY;
        window.scrollBy({top: Math.round(innerHeight*.72) * (request.arg === "down" ? 1 : -1), behavior: "instant"});
        return {ok: true, moved: scrollY !== old};
    }
    if (request.op === "key") {
        const arrows = {left: "ArrowLeft", up: "ArrowUp", right: "ArrowRight", down: "ArrowDown"};
        if (!Object.hasOwn(arrows, request.key)) return error("Only arrow keys are supported here.");
        const target = document.activeElement || document.body;
        if (target.isContentEditable || target.matches("input,textarea,select,iframe"))
            return error("Leave the field before giving directions.");
        const key = arrows[request.key];
        const n = {ArrowLeft: 37, ArrowUp: 38, ArrowRight: 39, ArrowDown: 40}[key];
        for (const type of ["keydown", "keyup"])
            target.dispatchEvent(new KeyboardEvent(type, {key, code: key, keyCode: n, which: n, bubbles: true, cancelable: true}));
        return {ok: true};
    }
    const row = controls.find(c => c.key === request.key);
    const el = elements.get(request.key);
    if (!el || !row || !row.ops.includes(request.op) || row.name !== request.name ||
        row.state !== request.state || row.value !== request.before || row.role !== request.role ||
        row.revision !== request.revision)
        return error("That web control changed. Try again.");
    if (request.op === "click") {
        const fields = controls.filter(r => ["entry", "check box"].includes(r.role))
            .map(r => [r.key, r.value, r.state, r.revision]);
        if (JSON.stringify(fields) !== JSON.stringify(request.fields))
            return error("The web form changed. Review it again.");
        el.click();
        return {ok: true};
    }
    if (request.op === "format") {
        // Operate on text nodes only. No content from the request becomes
        // markup, a selector, a tag name or a CSS expression.
        const families = {serif: "serif", sans: "sans-serif", mono: "monospace",
                          comic: '"Comic Sans MS", "Comic Sans", cursive'};
        const verbs = {underline: "u", bold: "strong", italic: "em"};
        const mode = request.arg;
        const family = mode.replace(/^large-/, "");
        const word = Object.hasOwn(verbs, mode);
        if (!simpleDraft(el) || typeof request.text !== "string" ||
            (word && (!request.text.trim() || [...request.text].length > 120)) ||
            (!word && (!Object.hasOwn(families, family) && !["fonts","sizes","fonts-sizes"].includes(mode))))
            return error("Choose a supported format for a simple rich-text field.");
        const lines = [[]];
        const newline = () => { if (lines.at(-1).length) lines.push([]); };
        function readNodes(parent) {
            for (const node of parent.childNodes) {
                if (node.nodeType === Node.TEXT_NODE && node.length) lines.at(-1).push(node);
                if (node.nodeType !== Node.ELEMENT_NODE) continue;
                const block = node.matches("br,p,div");
                if (block) newline();
                readNodes(node);
                if (block) newline();
            }
        }
        readNodes(el);
        const changes = [];
        const needle = request.text.replace(/[.*+?^$()|[\]{}\\]/g, "\\$&");
        const term = word ? new RegExp("(?<![\\p{L}\\p{N}_])" + needle + "(?![\\p{L}\\p{N}_])", "giu") : null;
        let paragraph = 0;
        for (const line of lines) {
            const text = line.map(n => n.data).join("");
            if (!text.trim()) continue;
            const spans = term ? Array.from(text.matchAll(term), m => [m.index, m.index + m[0].length]) :
                                 [[0, text.length]];
            let offset = 0;
            for (const node of line) {
                for (const [a,b] of spans) {
                    const start = Math.max(a-offset, 0), end = Math.min(b-offset, node.length);
                    if (start < end) changes.push({node, start, end, paragraph});
                }
                offset += node.length;
            }
            paragraph++;
        }
        if (!changes.length) return error("That phrase wasn't found in the draft.");
        if (changes.length > 96) return error("Format a shorter passage at a time.");
        for (const {node, start, end, paragraph} of changes.reverse()) {
            if (end !== node.length) node.splitText(end);
            const section = start ? node.splitText(start) : node;
            const wrapper = document.createElement(word ? verbs[mode] : "span");
            if (Object.hasOwn(families, family)) wrapper.style.fontFamily = families[family];
            if (mode.startsWith("large-")) wrapper.style.fontSize = "24px";
            if (mode === "fonts" || mode === "fonts-sizes")
                wrapper.style.fontFamily = ["serif", "sans-serif", "monospace", "cursive"][paragraph % 4];
            if (mode === "sizes" || mode === "fonts-sizes")
                wrapper.style.fontSize = ["22px", "16px", "19px", "25px"][paragraph % 4];
            section.replaceWith(wrapper);
            wrapper.append(section);
        }
        const styled = el.innerHTML;
        el.dispatchEvent(new Event("input", {bubbles: true}));
        if (!el.isConnected || el.innerHTML !== styled || el.innerText !== row.value)
            return error("The page changed the formatted draft. Inspect it before continuing.");
        return {ok: true};
    }
    if (!["fill", "append"].includes(request.op) || typeof request.text !== "string")
        return error("Unsupported web action.");
    const next = (request.op === "append" ? row.value : "") + request.text;
    if (next.length > 4096 || (el.maxLength >= 0 && next.length > el.maxLength) ||
        (el.tagName === "INPUT" && /[\r\n]/.test(next))) return error("That text won't fit in this field.");
    if (el.isContentEditable && request.op === "append" && row.value && el.childElementCount) {
        // Preserve existing emphasis when adding another paragraph.
        const last = el.lastElementChild;
        const parent = last?.matches("p,div") && last === el.lastChild ? last : el;
        request.text.split("\n").forEach((line, index) => {
            if (index) parent.append(document.createElement("br"));
            if (line) parent.append(document.createTextNode(line));
        });
    } else if (el.isContentEditable) el.innerText = next;
    else el.value = next;
    el.dispatchEvent(new Event("input", {bubbles: true}));
    el.dispatchEvent(new Event("change", {bubbles: true}));
    if ((el.isContentEditable ? el.innerText : el.value) !== next)
        return error("The page did not keep the text. Check before retrying.");
    return {ok: true};
})
