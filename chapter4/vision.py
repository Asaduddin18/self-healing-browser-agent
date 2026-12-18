"""Draw screenshot marks from Playwright boxes, preserving the actual elements."""

from contextlib import contextmanager
from dataclasses import dataclass

from playwright.sync_api import Error

from chapter2.security_lab import BlockedAction

TRIGGERS = {"stall", "perception"}
CANDIDATES = 'button, a[href], input:not([type=hidden]), select, textarea, [role=button], [tabindex]:not([tabindex="-1"]), [onclick]'
MAX_MARKS = 32
IDENTITY = """node => node.isConnected ? [
    node.localName, node.id, node.getAttribute('role'), node.getAttribute('aria-label'),
    node.getAttribute('data-row'), (node.innerText || '').trim(),
] : null"""

DRAW = """marks => {
    const canvas = document.createElement('canvas');
    canvas.width = window.innerWidth;
    canvas.height = window.innerHeight;
    canvas.style.cssText = (
        'all:initial;position:fixed;inset:0;width:100vw;height:100vh;'
        + 'margin:0;padding:0;border:0;background:transparent;overflow:visible;'
        + 'pointer-events:none;z-index:2147483647'
    );
    const ink = canvas.getContext('2d');
    ink.font = 'bold 15px monospace';
    ink.textBaseline = 'middle';
    for (const {number, x, y, width, height} of marks) {
        ink.strokeStyle = '#f8ce24';
        ink.lineWidth = 3;
        ink.strokeRect(x, y, width, height);
        const label = '[' + number + ']';
        const left = Math.max(0, x);
        const top = Math.max(0, y - 21);
        ink.fillStyle = '#f8ce24';
        ink.fillRect(left, top, ink.measureText(label).width + 8, 20);
        ink.fillStyle = '#151515';
        ink.fillText(label, left + 4, top + 10);
    }
    // Promote overlay into the browser top layer so marks paint above dialog.showModal().
    if ('popover' in canvas && typeof canvas.showPopover === 'function') {
        canvas.popover = 'manual';
        document.body.append(canvas);
        try {
            canvas.showPopover();
        } catch (_err) {
            // Fallback already attached to document.body.
        }
    } else {
        const openDialog = document.querySelector('dialog[open]');
        (openDialog || document.body).append(canvas);
    }
    return canvas;
}"""


@dataclass
class Mark:
    frame: object
    frame_url: str
    handle: object
    identity: list
    box: dict


@dataclass
class NumberedView:
    url: str
    marks: dict
    screenshot: bytes

    def to_mark_map(self) -> dict:
        """Serialize numbered mark boxes for Chapter 5 CheckpointStore and Trace Viewer."""
        return {
            str(num): {
                "x": mark.box["x"],
                "y": mark.box["y"],
                "width": mark.box["width"],
                "height": mark.box["height"],
                "frame_url": mark.frame_url,
                "identity": mark.identity,
            }
            for num, mark in self.marks.items()
        }

    def resolve(self, page, number):
        if type(number) is not int or number not in self.marks or page.url != self.url:
            raise BlockedAction("expired_or_unknown_visual_id")
        mark = self.marks[number]
        if mark.frame.is_detached() or mark.frame.url != mark.frame_url:
            raise BlockedAction("visual_frame_changed")
        try:
            identity = mark.handle.evaluate(IDENTITY)
            box = mark.handle.bounding_box()
        except Error as error:
            raise BlockedAction("visual_target_unavailable") from error
        if identity != mark.identity or not box or any(abs(box[key] - value) > 2 for key, value in mark.box.items()):
            raise BlockedAction("visual_target_changed")
        return mark


def visible_box(box, viewport):
    return box and box["width"] >= 8 and box["height"] >= 8 and (
        box["x"] < viewport["width"] and box["y"] < viewport["height"]
        and box["x"] + box["width"] > 0 and box["y"] + box["height"] > 0
    )


@contextmanager
def numbered_view(page, trigger):
    if trigger not in TRIGGERS:
        raise ValueError("Vision requires a stall or a known perception failure")
    url = page.url
    viewport = page.evaluate("() => ({width: innerWidth, height: innerHeight})")
    handles, marks = [], {}
    try:
        for frame in page.frames:
            candidates = frame.locator(CANDIDATES)
            count = min(candidates.count(), MAX_MARKS * 2)
            for slot in range(count):
                if len(marks) >= MAX_MARKS:
                    break
                # Resolve once and retain the exact element, including across the vision call.
                handle = candidates.nth(slot).element_handle(timeout=1_000)
                if handle is None:
                    continue
                handles.append(handle)
                box = handle.bounding_box()
                identity = handle.evaluate(IDENTITY) if visible_box(box, viewport) else None
                if identity:
                    marks[len(marks) + 1] = Mark(frame, frame.url, handle, identity, box)
            if len(marks) >= MAX_MARKS:
                break
        if not marks or page.url != url:
            raise BlockedAction("no_current_visual_targets")
        overlay = page.evaluate_handle(DRAW, [{"number": i, **mark.box} for i, mark in marks.items()])
        try:
            screenshot = page.screenshot(scale="css", timeout=2_000)
        finally:
            try:
                overlay.evaluate("canvas => canvas.remove()")
            finally:
                overlay.dispose()
        yield NumberedView(url, marks, screenshot)
    finally:
        for handle in handles:
            try:
                handle.dispose()
            except Error:
                pass  # A page that navigated may already have disposed its handles.
