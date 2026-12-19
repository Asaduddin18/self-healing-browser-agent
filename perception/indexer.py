"""Flat Chromium accessibility/DOM index with snapshot-scoped node IDs."""

import json
from dataclasses import dataclass

from playwright.sync_api import Error

ACTION_ROLES = {
    "button", "link", "textbox", "searchbox", "checkbox", "radio", "combobox",
    "listbox", "option", "menuitem", "menuitemcheckbox", "menuitemradio",
    "switch", "slider", "spinbutton", "tab", "treeitem",
}
STATES = {"checked", "disabled", "expanded", "pressed", "selected", "readonly"}
DESCRIBE_ELEMENT = """function () {
    if (!this.isConnected) return null;
    const icon = this.querySelector('.fa-cog, .fa-clone');
    return {
        id: this.id, tag: this.localName,
        visible: this.checkVisibility({opacityProperty: true, visibilityProperty: true}),
        cursor: getComputedStyle(this).cursor,
        text: this.innerText || '',
        editable: this.isContentEditable || this.ownerDocument.designMode === 'on',
        icon: icon ? (icon.classList.contains('fa-cog') ? 'gear icon' : 'copy icon') : '',
        submit: this.matches('button[type="submit"], input[type="submit"]') && Boolean(this.form),
    };
}"""


def live_element(session, backend_id):
    remote = session.send("DOM.resolveNode", {"backendNodeId": backend_id})["object"]
    object_id = remote["objectId"]
    try:
        result = session.send("Runtime.callFunctionOn", {
            "objectId": object_id, "functionDeclaration": DESCRIBE_ELEMENT, "returnByValue": True,
        })
        if "exceptionDetails" in result:
            raise RuntimeError("Chromium could not inspect the DOM node")
        return result["result"].get("value")
    finally:
        session.send("Runtime.releaseObject", {"objectId": object_id})


def dom_nodes(root, frame_id):
    pending = [(root, frame_id, None)]
    while pending:
        node, frame, parent = pending.pop()
        yield node, frame, parent
        key = (frame, node["backendNodeId"])
        children = [(child, frame, key) for child in node.get("children", [])]
        children.extend(
            (shadow, frame, key) for shadow in node.get("shadowRoots", [])
            if shadow.get("shadowRootType") == "open"
        )
        if "contentDocument" in node:
            children.append((node["contentDocument"], node["frameId"], None))
        pending.extend(reversed(children))


@dataclass
class Entry:
    session: object
    backend_id: int
    frame_id: str
    role: str
    label: str
    source: str
    state: tuple[str, ...]
    preview: str = ""


class Snapshot:
    def __init__(self):
        self.entries = {}
        self.sessions = []
        self.active = True
        self.warnings = []

    @property
    def text(self):
        return "\n".join(
            f"[{index}] {entry.role} {json.dumps(entry.label, ensure_ascii=False)}"
            + (" " + " ".join(entry.state) if entry.state else "")
            + (f" text={json.dumps(entry.preview, ensure_ascii=False)}" if entry.preview else "")
            for index, entry in self.entries.items()
        )

    def resolve(self, index):
        if not self.active:
            raise RuntimeError("Snapshot is stale. Capture a new index.")
        entry = self.entries[index]
        try:
            node = live_element(entry.session, entry.backend_id)
        except Error as error:
            raise RuntimeError("Indexed node is no longer available") from error
        if node is None:
            raise RuntimeError("Indexed node is detached")
        return node

    def close(self):
        self.active = False
        for session in self.sessions:
            try:
                session.detach()
            except Error:
                pass  # Chromium already closed this target.
        self.sessions.clear()


def duplicate_delegates(entries, parents):
    by_node = {(entry.frame_id, entry.backend_id): entry for entry in entries}
    duplicates = set()
    for entry in entries:
        if entry.source != "pointer-cursor":
            continue
        ancestor = parents[(entry.frame_id, entry.backend_id)]
        while ancestor is not None:
            parent = by_node.get(ancestor)
            if parent and parent.source == "inline-click" and parent.label == entry.label:
                duplicates.add(ancestor)
            ancestor = parents[ancestor]
    return duplicates


def collect_target(snapshot, session, requested_cell):
    root_frame = session.send("Page.getFrameTree")["frameTree"]["frame"]["id"]
    root = session.send("DOM.getDocument", {"depth": -1, "pierce": True})["root"]
    dom = list(dom_nodes(root, root_frame))
    parents = {(frame, node["backendNodeId"]): parent for node, frame, parent in dom}
    entries = []
    ax_by_frame = {}
    for frame in dict.fromkeys(frame for _, frame, _ in dom):
        nodes = session.send("Accessibility.getFullAXTree", {"frameId": frame})["nodes"]
        ax_by_frame[frame] = {
            node["backendDOMNodeId"]: node for node in nodes
            if not node.get("ignored") and "backendDOMNodeId" in node
        }
    for node, frame, _ in dom:
        if node["nodeType"] != 1:
            continue
        attributes = node.get("attributes", [])
        attrs = dict(zip(attributes[::2], attributes[1::2]))
        backend_id = node["backendNodeId"]
        ax = ax_by_frame[frame].get(backend_id, {})
        role = ax.get("role", {}).get("value")
        inline_click = "onclick" in attrs
        editable = attrs.get("contenteditable") in ("", "true", "plaintext-only")
        tag = node["nodeName"]
        leaf_text_container = tag in {"DIV", "SPAN"} and not node.get("shadowRoots") and not any(
            child["nodeType"] == 1 for child in node.get("children", [])
        )
        option_candidate = tag == "LI" or "data-option" in attrs or leaf_text_container
        cell = requested_cell is not None and tag in {"TD", "TH"} and any(
            child["nodeType"] == 3 and child.get("nodeValue", "").strip() == requested_cell
            for child in node.get("children", [])
        )
        if role not in ACTION_ROLES and not (inline_click or editable or option_candidate or cell or tag == "BODY"):
            continue
        element = live_element(session, backend_id)
        if not element or not element["visible"]:
            continue
        if cell:
            role, source = "cell", "requested-text"
        elif role in ACTION_ROLES:
            source = "ax"
        elif inline_click:
            role, source = "clickable", "inline-click"
        elif element["editable"] and (editable or tag == "BODY"):
            role, source = "textbox", "contenteditable"
        elif option_candidate and element["cursor"] == "pointer" and element["text"].strip():
            role, source = "click-candidate", "pointer-cursor"
        else:
            continue
        label = requested_cell if cell else (
            ax.get("name", {}).get("value") or element["text"].strip() or attrs.get("title") or element["icon"]
        )
        state = tuple(
            prop["name"] + "=" + str(prop["value"]["value"]).lower()
            for prop in ax.get("properties", [])
            if prop["name"] in STATES and "value" in prop["value"]
        )
        label = " ".join(label.split())[:160]
        text = " ".join(element["text"].split())[:160] if element["editable"] else ""
        entries.append(Entry(session, backend_id, frame, role, label, source, state, text if text != label else ""))
    duplicates = duplicate_delegates(entries, parents)
    for entry in entries:
        if (entry.frame_id, entry.backend_id) not in duplicates:
            snapshot.entries[len(snapshot.entries) + 1] = entry


class Indexer:
    def __init__(self, page):
        self.page = page
        self.current = None

    def __enter__(self):
        for event in ("framenavigated", "framedetached", "close"):
            self.page.on(event, self.invalidate)
        return self

    def invalidate(self, *_):
        if self.current is not None:
            self.current.active = False

    def __exit__(self, *_):
        for event in ("framenavigated", "framedetached", "close"):
            self.page.remove_listener(event, self.invalidate)
        if self.current is not None:
            self.current.close()

    def capture(self, *, requested_cell=None):
        if self.current is not None:
            self.current.close()
        snapshot = self.current = Snapshot()
        main_session = self.page.context.new_cdp_session(self.page)
        snapshot.sessions.append(main_session)
        collect_target(snapshot, main_session, requested_cell)
        for frame in self.page.frames:
            if frame == self.page.main_frame:
                continue
            try:
                session = self.page.context.new_cdp_session(frame)
            except Error as error:
                if "does not have a separate CDP session" not in str(error):
                    snapshot.warnings.append(str(error))
                continue
            snapshot.sessions.append(session)
            collect_target(snapshot, session, requested_cell)
        if not snapshot.active:
            raise RuntimeError("A frame changed during collection. Capture a new index.")
        return snapshot
