"""
Encoding for structured values kept in the per-task SQLite staging files.

JSON replaces pickle: unpickling runs code from whatever is in the file, and the
files live on a shared volume. The data is plain lists and dicts.
"""

import json


def dumps_blob(value):
    return json.dumps(value, ensure_ascii=False).encode("utf-8")


def loads_blob(raw):
    if raw is None or raw == b"" or raw == "":
        return None
    if isinstance(raw, memoryview):
        raw = raw.tobytes()
    if isinstance(raw, bytes):
        raw = raw.decode("utf-8")
    return json.loads(raw)
