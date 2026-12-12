"""Explain why the browser cannot click a target in the overlay fixture."""


def click_feedback(target):
    point = target.evaluate("""element => {
        const rect = element.getBoundingClientRect();
        const top = element.ownerDocument.elementFromPoint(
            rect.left + rect.width / 2, rect.top + rect.height / 2
        );
        return {
            label: element.innerText.trim(),
            blocker: top && !element.contains(top) ? (top.id || top.localName) : null,
            inside_viewport: Boolean(top)
        };
    }""")
    if not point["inside_viewport"]:
        return {"code": "outside_viewport", "message": f'{point["label"]} has no visible click point.'}
    if point["blocker"] is None:
        return None
    return {
        "code": "obscured",
        "target": point["label"],
        "blocker": point["blocker"],
        "message": f'{point["label"]} is covered by #{point["blocker"]}. The click was not sent.',
    }
