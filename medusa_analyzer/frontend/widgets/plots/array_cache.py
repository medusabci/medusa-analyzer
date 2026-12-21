"""Per-dataset LRU cache for numerical plot data."""

from collections import OrderedDict
from dataclasses import fields
from threading import Lock

import numpy as np


class ArrayCache:
    """Bound retained NumPy buffers. File I/O stays outside the lock."""

    def __init__(self, max_bytes: int):
        self.max_bytes = max_bytes
        self._entries = OrderedDict()
        self._bytes = 0
        self._lock = Lock()

    def __len__(self):
        return len(self._entries)

    def get_or_load(self, key, load):
        with self._lock:
            if key in self._entries:
                self._entries.move_to_end(key)
                return self._entries[key][0]

        value = load()
        if value is None:
            return None
        size = sum(array.nbytes for field in fields(value)
                   if isinstance(array := getattr(value, field.name), np.ndarray))
        if size > self.max_bytes:
            return value
        with self._lock:
            if key not in self._entries:
                while self._entries and self._bytes + size > self.max_bytes:
                    _, (_, removed) = self._entries.popitem(last=False)
                    self._bytes -= removed
                self._entries[key] = (value, size)
                self._bytes += size
            return self._entries[key][0]
