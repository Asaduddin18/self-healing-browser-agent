"""Detect consecutive actions that leave the observed browser state unchanged."""

from hashlib import blake2s


class StallDetected(RuntimeError):
    pass


def state_hash(url, index_text):
    return blake2s(f"{url}\0{index_text}".encode("utf-8"), digest_size=16).hexdigest()


class StallDetector:
    def __init__(self, limit=2):
        if limit < 2:
            raise ValueError("A stall requires at least two consecutive unchanged actions")
        self.limit = limit
        self.reset()

    def reset(self):
        self.last_state = None
        self.unchanged_steps = 0

    def record(self, before, after):
        if before != self.last_state or before != after:
            self.unchanged_steps = 0
        if before == after:
            self.unchanged_steps += 1
        self.last_state = after
        return self.unchanged_steps

    def raise_if_stalled(self):
        if self.unchanged_steps >= self.limit:
            raise StallDetected(f"{self.unchanged_steps} consecutive actions left the URL and index unchanged")
