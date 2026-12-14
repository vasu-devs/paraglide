// Runs entirely in a disconnected, ephemeral WebKit instance.
import { loadFromBlob, serializeAsJSON, newElementWith, exportToSvg } from "@excalidraw/excalidraw";

const read = data => loadFromBlob(new Blob([data], { type: "application/json" }), null, null);

function check(condition, message) {
    if (!condition) throw new Error(message);
}

function verify(expected, actual) {
    const byId = new Map(actual.map(el => [el.id, el]));
    check(byId.size === expected.length && actual.length === expected.length, "Element count changed");
    for (const original of expected) {
        const el = byId.get(original.id);
        check(el && !el.locked && !el.isDeleted && el.type === original.type, "Uneditable element");
        if (el.type === "text") {
            const box = byId.get(el.containerId);
            check(el.originalText === original.originalText, "Label changed");
            check(box?.type === "rectangle" && el.containerId === original.containerId &&
                box.boundElements?.some(link => link.type === "text" && link.id === el.id), "Detached label");
            check(el.height <= box.height && el.width <= box.width, "Label overflow");
        } else if (el.type === "arrow") {
            for (const name of ["startBinding", "endBinding"]) {
                const box = byId.get(el[name]?.elementId);
                check(box?.type === "rectangle" && box.id === original[name].elementId &&
                    box.boundElements?.some(link => link.type === "arrow" && link.id === el.id), "Detached edge");
            }
        }
    }
}

async function roundTrip(raw) {
    const expected = JSON.parse(raw).elements;
    const scene = await read(raw);
    verify(expected, scene.elements);
    const label = scene.elements.find(el => el.type === "text");
    const rename = { text: "Revised", originalText: "Revised" };
    const revised = scene.elements.map(el => el === label ? newElementWith(el, rename) : el);
    const saved = serializeAsJSON(revised, scene.appState, scene.files, "local");
    const reopened = await read(saved);
    verify(expected.map(el => el.id === label.id ? { ...el, ...rename } : el), reopened.elements);
    const svg = await exportToSvg({ elements: reopened.elements, appState: reopened.appState, files: reopened.files });
    check(svg.textContent.includes("Revised") && svg.querySelector("path"), "Edited scene failed to render");
    return { ok: true, labels: reopened.elements.filter(el => el.type === "text").length,
        edges: reopened.elements.filter(el => el.type === "arrow").length };
}

roundTrip(window.diagram).then(window.report, error => window.report({ error: String(error) }));
