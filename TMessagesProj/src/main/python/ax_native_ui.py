"""Optional ART integration for the experimental Full stage build only."""
import logging
from extera_utils import lifecycle
from method_hooks import MethodHookParam

try:
    from java import jclass
    from java.lang import ClassNotFoundException
    try:
        bridge = jclass("one.axgram.hooks.AxMethodBridge")
    except ClassNotFoundException:
        bridge = None
except (ImportError, ModuleNotFoundError):
    bridge = None


def available():
    return bridge is not None


def supports(method):
    return bridge is not None and bridge.supports(method)


class Param(MethodHookParam):
    def __init__(self, raw):
        super().__init__(raw.method, raw.thisObject, raw.args)
        self._result = raw.getResult()
        self._raw = raw
        self.hasThrowable = raw.hasThrowable
        self.getThrowable = raw.getThrowable


    def getObjectExtra(self, key):
        return bridge.extras(self._raw).get(key)

    def setObjectExtra(self, key, value):
        bridge.extras(self._raw).put(key, value)


def attach(owner, handle, method, priority, before, after, before_filters, after_filters):
    if getattr(owner, "_ax_detached", False):
        raise RuntimeError("Plugin is unloaded")
    def dispatch(binding, raw, finished):
        callback, filters = (after, after_filters) if finished else (before, before_filters)
        if callback is None or getattr(owner, "_ax_detached", False):
            return
        with lifecycle.plugin_context(getattr(owner, "_plugin_id", None)):
            invoke(binding, raw, finished, callback, filters)

    def invoke(binding, raw, finished, callback, filters):
        param = Param(raw)
        configured = getattr(callback, "__hook_filters__", getattr(callback, "_hook_filters", ()))
        if callable(configured):
            configured = configured(getattr(callback, "__self__", None))
        if all(test(param) for test in (*(configured or ()), *(filters or ()))):
            callback(param)
            binding.commit(raw, None if finished else param.args, param.skip_original, param.getResult())
    binding = bridge.register(method, int(priority), dispatch)
    handles = owner.__dict__.setdefault("_ax_native_hooks", {})
    handles[handle] = binding
    if getattr(owner, "_ax_detached", False):
        handles.pop(handle, None)
        binding.detach()
        raise RuntimeError("Plugin unloaded during registration")
    return handle


def close(owner):
    owner._ax_detached = True
    handles = owner.__dict__.pop("_ax_native_hooks", {})
    for binding in handles.values():
        try:
            binding.detach()
        except Exception:
            logging.exception("Could not release UI hook")

