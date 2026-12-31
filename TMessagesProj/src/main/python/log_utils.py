# This is the source code of the exteraGram plugins SDK.
#
# We do not and cannot prevent the use of our code,
# but be respectful and credit the original author.
#
# Copyright @exteraGram, 2022-2026
#
# Licensed under the GNU GPL v. 3 or later, with the additional terms
# in EXTERAGRAM_ADDITIONAL_TERMS.md at the root of the repository.

# AxGram adapter for Python logging and bounded inspection.
import logging
import itertools
import os
import sys
import threading
import time
import traceback
import types
from collections import deque
from collections.abc import Mapping
from enum import Enum, IntEnum
from typing import Any, Callable, Dict, List, Optional, Tuple, Union

from extera_utils.get_caller import ELYX_PLUGIN_NAMESPACE

__all__ = ["LogLevel", "LogRecord", "Logger", "get_logger", "dump"]


class LogLevel(IntEnum):
    VERBOSE = 2
    DEBUG = 3
    INFO = 4
    WARNING = 5
    ERROR = 6
    OFF = 100


_INTERNAL_TAG = "pysdk"
_FALLBACK_TAG = "python"

_MAX_ENTRY_BYTES = 4000

_OPAQUE_PACKAGES = (
    "java.", "javax.", "android.", "androidx.", "kotlin.", "kotlinx.",
    "dalvik.", "libcore.", "sun.", "com.android.", "com.chaquo.",
)
_SPARSE_ARRAYS = frozenset({
    "android.util.SparseArray",
    "android.util.LongSparseArray",
    "android.util.SparseIntArray",
    "android.util.SparseLongArray",
    "android.util.SparseBooleanArray",
    "androidx.collection.SparseArrayCompat",
    "androidx.collection.LongSparseArray",
})
_LEAF_TYPES = (
    type,
    BaseException,
    types.ModuleType,
    types.FunctionType,
    types.BuiltinFunctionType,
    types.MethodType,
)
_INLINE_WIDTH = 100
_LEAF_REPR_LIMIT = 300

_dev_mode = False
_plugin_loggers: Dict[str, "Logger"] = {}
_plugin_loggers_lock = threading.Lock()
_handler_state = threading.local()


def _set_dev_mode(enabled: bool) -> None:
    global _dev_mode
    _dev_mode = bool(enabled)


def _default_level() -> LogLevel:
    return LogLevel.DEBUG if _dev_mode else LogLevel.INFO


def _coerce_level(value: Union[LogLevel, int, str]) -> LogLevel:
    if isinstance(value, LogLevel):
        return value
    try:
        if isinstance(value, str):
            return LogLevel[value.strip().upper()]
        return LogLevel(int(value))
    except (KeyError, ValueError, TypeError):
        raise ValueError(f"Unknown log level: {value!r}") from None


def _split_for_logcat(text: str, limit: int) -> List[str]:
    if len(text) * 4 <= limit:
        return [text]
    data = text.encode("utf-8", "replace")
    if len(data) <= limit:
        return [text]

    chunks = []
    lines = []
    size = 0
    for line in data.split(b"\n"):
        while len(line) > limit:
            if lines:
                chunks.append(b"\n".join(lines))
                lines, size = [], 0
            cut = limit
            while cut > 0 and (line[cut] & 0xC0) == 0x80:
                cut -= 1
            if cut == 0:
                cut = limit
            chunks.append(line[:cut])
            line = line[cut:]
        added = len(line) + (1 if lines else 0)
        if lines and size + added > limit:
            chunks.append(b"\n".join(lines))
            lines, size, added = [], 0, len(line)
        lines.append(line)
        size += added
    if lines:
        chunks.append(b"\n".join(lines))
    return [chunk.decode("utf-8", "replace") for chunk in chunks]


def _write_logcat(priority: LogLevel, tag: str, text: str) -> None:
    limit = max(128, _MAX_ENTRY_BYTES - len(tag.encode("utf-8", "replace")))
    for chunk in _split_for_logcat(text, limit):
        logging.getLogger(tag).log({2: 10, 3: 10, 4: 20, 5: 30, 6: 40, 7: 50}.get(int(priority), 20), "%s", chunk)


def _report_internal_error(message: str) -> None:
    try:
        _write_logcat(LogLevel.ERROR, _INTERNAL_TAG, f"{message}\n{traceback.format_exc()}")
    except Exception:
        pass


def _caller_frame(stacklevel: int = 1):
    try:
        frame = sys._getframe(0)
    except ValueError:
        return None
    while frame is not None and frame.f_globals.get("__name__") == __name__:
        frame = frame.f_back
    for _ in range(stacklevel - 1):
        if frame is None:
            break
        frame = frame.f_back
    return frame


def _format_location(frame) -> str:
    code = frame.f_code
    return f"{os.path.basename(code.co_filename)}:{code.co_name}:{frame.f_lineno}"


def _plugin_id_from_frame(frame) -> Optional[str]:
    module_parts = str(frame.f_globals.get("__name__", "")).split(".")
    if len(module_parts) > 1 and module_parts[0] == ELYX_PLUGIN_NAMESPACE:
        return module_parts[1]

    path_parts = str(frame.f_code.co_filename).replace("\\", "/").split("/")
    if ELYX_PLUGIN_NAMESPACE in path_parts:
        index = path_parts.index(ELYX_PLUGIN_NAMESPACE)
        if index + 1 < len(path_parts) - 1:
            return path_parts[index + 1]
    if len(path_parts) >= 2 and path_parts[-2] == "plugins":
        return os.path.splitext(path_parts[-1])[0]
    return None


def _strip_plugin_prefix(name: str, plugin_id: str) -> str:
    for prefix in (f"{ELYX_PLUGIN_NAMESPACE}.{plugin_id}", plugin_id):
        if name == prefix:
            return ""
        if name.startswith(prefix + "."):
            return name[len(prefix) + 1:]
    return name


def _format_message(msg: Any, args: tuple) -> str:
    text = str(msg)
    if not args:
        return text
    values = args[0] if len(args) == 1 and isinstance(args[0], Mapping) and args[0] else args
    try:
        return text % values
    except Exception as e:
        return f"{text} {values!r} (formatting failed: {type(e).__name__}: {e})"


def _format_exc_info(exc_info: Any) -> Optional[str]:
    if isinstance(exc_info, BaseException):
        exc_info = (type(exc_info), exc_info, exc_info.__traceback__)
    elif not isinstance(exc_info, tuple):
        exc_info = sys.exc_info()
    if len(exc_info) != 3 or exc_info[0] is None:
        return None
    return "".join(traceback.format_exception(*exc_info)).rstrip()


def _compose(message: str, location: Optional[str], tb: Optional[str]) -> str:
    text = message if location is None else f"[{location}] {message}"
    return text if tb is None else f"{text}\n{tb}"


class LogRecord:
    __slots__ = ("level", "tag", "message", "location", "traceback", "created")

    def __init__(self, level: LogLevel, tag: str, message: str, location: Optional[str],
                 tb: Optional[str], created: float):
        self.level = level
        self.tag = tag
        self.message = message
        self.location = location
        self.traceback = tb
        self.created = created

    @property
    def text(self) -> str:
        return _compose(self.message, self.location, self.traceback)

    def __repr__(self):
        return f"<LogRecord {self.level.name} {self.tag}: {self.message!r}>"


class _Timer:
    __slots__ = ("_logger", "_label", "_level", "_start")

    def __init__(self, logger: "Logger", label: str, level: LogLevel):
        self._logger = logger
        self._label = label
        self._level = level
        self._start = 0.0

    def __enter__(self):
        self._start = time.perf_counter()
        return self

    def __exit__(self, exc_type, exc, tb):
        elapsed = (time.perf_counter() - self._start) * 1000
        status = " (failed)" if exc_type is not None else ""
        self._logger.log(self._level, "%s took %.1f ms%s", self._label, elapsed, status)
        return False


class Logger:
    __slots__ = ("_tag", "_parent", "_level", "_children", "_handlers", "_show_location")

    def __init__(self, tag: str, *, show_location: bool = True):
        if not isinstance(tag, str) or not tag:
            raise ValueError("tag must be a non-empty string")
        self._tag = tag
        self._parent = None
        self._level = None
        self._children = {}
        self._handlers = ()
        self._show_location = show_location

    @property
    def tag(self) -> str:
        return self._tag

    @property
    def level(self) -> Optional[LogLevel]:
        return self._level

    @level.setter
    def level(self, value: Union[LogLevel, int, str, None]):
        self._level = None if value is None else _coerce_level(value)

    @property
    def effective_level(self) -> LogLevel:
        logger = self
        while logger is not None:
            if logger._level is not None:
                return logger._level
            logger = logger._parent
        return _default_level()

    def is_enabled_for(self, level: Union[LogLevel, int, str]) -> bool:
        level = _coerce_level(level)
        return level < LogLevel.OFF and level >= self.effective_level

    def child(self, name: str) -> "Logger":
        logger = self
        for part in str(name).split("."):
            if part:
                logger = logger._child(part)
        return logger

    def verbose(self, msg: Any, *args, exc_info: Any = None, stacklevel: int = 1) -> None:
        if LogLevel.VERBOSE >= self.effective_level:
            self._emit(LogLevel.VERBOSE, msg, args, exc_info, stacklevel)

    def debug(self, msg: Any, *args, exc_info: Any = None, stacklevel: int = 1) -> None:
        if LogLevel.DEBUG >= self.effective_level:
            self._emit(LogLevel.DEBUG, msg, args, exc_info, stacklevel)

    def info(self, msg: Any, *args, exc_info: Any = None, stacklevel: int = 1) -> None:
        if LogLevel.INFO >= self.effective_level:
            self._emit(LogLevel.INFO, msg, args, exc_info, stacklevel)

    def warning(self, msg: Any, *args, exc_info: Any = None, stacklevel: int = 1) -> None:
        if LogLevel.WARNING >= self.effective_level:
            self._emit(LogLevel.WARNING, msg, args, exc_info, stacklevel)

    def error(self, msg: Any, *args, exc_info: Any = None, stacklevel: int = 1) -> None:
        if LogLevel.ERROR >= self.effective_level:
            self._emit(LogLevel.ERROR, msg, args, exc_info, stacklevel)

    def exception(self, msg: Any, *args, stacklevel: int = 1) -> None:
        if LogLevel.ERROR >= self.effective_level:
            self._emit(LogLevel.ERROR, msg, args, True, stacklevel)

    def log(self, level: Union[LogLevel, int, str], msg: Any, *args, exc_info: Any = None,
            stacklevel: int = 1) -> None:
        level = _coerce_level(level)
        if LogLevel.OFF > level >= self.effective_level:
            self._emit(level, msg, args, exc_info, stacklevel)

    def dump(self, obj: Any, label: Optional[str] = None, *, level: Union[LogLevel, int, str] = LogLevel.DEBUG,
             depth: int = 2, max_items: int = 20, stacklevel: int = 1) -> None:
        level = _coerce_level(level)
        if LogLevel.OFF > level >= self.effective_level:
            text = dump(obj, depth=depth, max_items=max_items)
            self._emit(level, text if label is None else f"{label}: {text}", (), None, stacklevel)

    def timed(self, label: str, level: Union[LogLevel, int, str] = LogLevel.DEBUG) -> _Timer:
        return _Timer(self, label, _coerce_level(level))

    def add_handler(self, handler: Callable[[LogRecord], Any]) -> None:
        if not callable(handler):
            raise TypeError("handler must be callable")
        if handler not in self._handlers:
            self._handlers = self._handlers + (handler,)

    def remove_handler(self, handler: Callable[[LogRecord], Any]) -> bool:
        if handler not in self._handlers:
            return False
        self._handlers = tuple(h for h in self._handlers if h != handler)
        return True

    def _child(self, part: str) -> "Logger":
        child = self._children.get(part)
        if child is None:
            child = Logger(f"{self._tag}.{part}", show_location=self._show_location)
            child._parent = self
            child = self._children.setdefault(part, child)
        return child

    def _reset(self) -> None:
        self._level = None
        self._handlers = ()
        for child in list(self._children.values()):
            child._reset()

    def _emit(self, level: LogLevel, msg: Any, args: tuple, exc_info: Any, stacklevel: int) -> None:
        try:
            message = _format_message(msg, args)
            tb = _format_exc_info(exc_info) if exc_info else None
            location = None
            if self._show_location:
                frame = _caller_frame(stacklevel)
                if frame is not None:
                    location = _format_location(frame)
                del frame
            _write_logcat(level, self._tag, _compose(message, location, tb))
            self._dispatch(level, message, location, tb)
        except Exception:
            _report_internal_error(f"Failed to write a log entry for {self._tag}")

    def _dispatch(self, level: LogLevel, message: str, location: Optional[str], tb: Optional[str]) -> None:
        handlers = ()
        logger = self
        while logger is not None:
            handlers += logger._handlers
            logger = logger._parent
        if not handlers or getattr(_handler_state, "active", False):
            return

        record = LogRecord(level, self._tag, message, location, tb, time.time())
        _handler_state.active = True
        try:
            for handler in handlers:
                try:
                    handler(record)
                except Exception:
                    _report_internal_error(f"Log handler {handler!r} failed")
        finally:
            _handler_state.active = False

    def __repr__(self):
        return f"<Logger {self._tag} level={self.effective_level.name}>"


def _plugin_logger(plugin_id: str) -> Logger:
    logger = _plugin_loggers.get(plugin_id)
    if logger is None:
        with _plugin_loggers_lock:
            logger = _plugin_loggers.get(plugin_id)
            if logger is None:
                logger = _plugin_loggers[plugin_id] = Logger(f"plugin.{plugin_id}")
    return logger


def _reset_plugin_logger(plugin_id: str) -> None:
    logger = _plugin_loggers.get(plugin_id)
    if logger is not None:
        logger._reset()


def get_logger(name: Optional[str] = None) -> Logger:
    frame = _caller_frame()
    plugin_id = _plugin_id_from_frame(frame) if frame is not None else None
    del frame

    if plugin_id is None:
        return Logger(name or _FALLBACK_TAG)

    logger = _plugin_logger(plugin_id)
    name = _strip_plugin_prefix(name, plugin_id) if name else ""
    return logger.child(name) if name else logger



def dump(obj, depth=2, max_items=20):
    import re
    budget = 128
    limit = min(50, max(0, int(max_items)))

    def visit(value, remaining):
        nonlocal budget
        budget -= 1
        if budget < 0:
            return "..."
        if type(value) is str:
            return repr(value[:256])
        if value is None or type(value) in (float, bool, int):
            return repr(value)
        if remaining <= 0 or type(value) not in (dict, list, tuple):
            return "<" + type(value).__name__ + ">"
        parts = []
        for key in itertools.islice(value, limit):
            if budget <= 0:
                break
            if type(value) is dict:
                private = type(key) is str and re.search("token|password|secret|auth|cookie|session|api.?key", key, re.I)
                parts.append(visit(key, 0) + ": " + ("***" if private else visit(value[key], remaining - 1)))
            else:
                parts.append(visit(key, remaining - 1))
        if len(parts) < len(value):
            parts.append("...")
        left, right = ("{", "}") if type(value) is dict else ("[", "]")
        return left + ", ".join(parts) + right

    return visit(obj, min(6, int(depth)))[:4096]
