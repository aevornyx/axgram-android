"""Elyx interface factories. Bind instances to the scope that created them."""
from functools import lru_cache
import logging
from extera_utils import lifecycle
from . import LazyDict

__all__ = ["gen", "gen2", "LazyDict"]


def _invoke(name, returns, default):
    def invoke(self, *args):
        try:
            callback = self._callbacks[name]
            if callback.scope is not None and callback.scope.stop_event.is_set():
                return default if returns else None
            value = callback(*args, *self._args, **self._kwargs)
            if returns:
                return value
        except Exception:
            logging.getLogger(__name__).exception("Elyx callback failed")
            if returns:
                return default
    return invoke


def _proxy(interface, methods, returns, default, single=None):
    from java import dynamic_proxy
    parent = dynamic_proxy(interface)

    def init(self, *args, **kwargs):
        parent.__init__(self)
        callbacks = methods
        if single:
            if args:
                callbacks, args = {single: args[0]}, args[1:]
            else:
                callbacks = {single: kwargs.pop("fn")}
        self._callbacks = {name: lifecycle.bind(fn) for name, fn in callbacks.items()}
        self._args, self._kwargs = args, kwargs

    attrs = {name: _invoke(name, returns, default) for name in methods}
    attrs["__init__"] = init
    return type("AxElyx_" + interface.__name__, (parent,), attrs)


@lru_cache(maxsize=64)
def gen(java_class, method_name, return_value=False, default_value=None):
    return _proxy(java_class, {method_name: None}, return_value, default_value, method_name)


def gen2(java_class, return_value=False, **methods):
    return _proxy(java_class, methods, return_value, None)


def safe_func(fn):
    """Stop forwarding callbacks after the owning plugin unloads."""
    from functools import wraps
    bound = lifecycle.bind(fn)

    @wraps(fn)
    def protected(*args, **kwargs):
        try:
            return bound(*args, **kwargs)
        except Exception:
            logging.getLogger("AxGramPlugin").exception("Elyx callback failed")
    return protected


def safe_run_on_queue(fn):
    from client_utils import run_on_queue
    return run_on_queue(safe_func(fn))


def hash_map(dict_):
    from java.util import HashMap
    result = HashMap()
    for key, value in dict_.items():
        result.put(key, value)
    return result


def resize_image(image, width, height):
    import io
    from PIL import Image
    if not all(type(n) is int and 0 < n <= 4096 for n in (width, height)):
        raise ValueError("Invalid image dimensions")
    with Image.open(io.BytesIO(image)) as src:
        if src.width * src.height > 16_777_216:
            raise ValueError("Source image too large")
        with src.convert("RGBA") as rgba, rgba.resize((width, height), Image.Resampling.LANCZOS) as scaled:
            out = io.BytesIO()
            scaled.save(out, format="PNG")
            return out.getvalue()


__all__ += ["safe_func", "safe_run_on_queue", "hash_map", "resize_image"]


def mvel_execute(script, data, to_type=None, java_instance=None):
    from org.mvel2 import MVEL
    from java.util import HashMap
    compiled = MVEL.compileExpression(script)
    if isinstance(data, dict):
        hashmap = HashMap()
        for k, v in data.items():
            hashmap.put(k, v)
    elif isinstance(data, HashMap):
        hashmap = data
    else:
        raise ValueError("data must be an instance of dict or java.util.HashMap")

    args = []
    if java_instance:
        args.append(java_instance)
    args.append(hashmap)
    if to_type:
        args.append(to_type)

    return MVEL.executeExpression(compiled, *args)


__all__.append("mvel_execute")
