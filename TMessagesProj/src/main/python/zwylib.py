"""Persistent JSON cache used by the transcription plugin."""
from copy import deepcopy
import json
from pathlib import Path
import re
from file_utils import get_plugins_dir, write_file

__all__ = ["JsonCacheFile"]


class JsonCacheFile:
    def __init__(self, name, default):
        if not re.fullmatch(r"[a-zA-Z0-9_-]{1,128}", name):
            raise ValueError("Invalid cache name")
        self.path = Path(get_plugins_dir()) / "json-cache" / (name + ".json")
        try:
            self.content = json.loads(self.path.read_text(encoding="utf-8"))
        except (FileNotFoundError, UnicodeError, json.JSONDecodeError):
            self.content = deepcopy(default)

    def write(self):
        write_file(self.path, json.dumps(self.content, ensure_ascii=False, allow_nan=False))
