"""Arm browser event waits before the click that produces each event."""

from .runner import ACTION_TIMEOUT_MS


def open_tab(context, link):
    with context.expect_page(timeout=ACTION_TIMEOUT_MS) as tab:
        link.click()
    return tab.value


def choose_file(page, button, name, content):
    with page.expect_file_chooser(timeout=ACTION_TIMEOUT_MS) as chooser:
        button.click()
    chooser.value.set_files({"name": name, "mimeType": "text/plain", "buffer": content})


def read_download(page, link):
    with page.expect_download(timeout=ACTION_TIMEOUT_MS) as event:
        link.click()
    download = event.value
    return download.suggested_filename, download.path().read_bytes()
