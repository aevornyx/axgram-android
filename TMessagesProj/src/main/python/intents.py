"""Before-handlers for public tg navigation. No private Intent fields are shared."""
from contextlib import contextmanager
from contextvars import ContextVar
from method_hooks import MethodHookParam

_loading = ContextVar("loading_plugin", default=None)
__all__ = ["IntentsManager"]


@contextmanager
def loading_plugin(plugin):
    token = _loading.set(plugin)
    try:
        yield
    finally:
        _loading.reset(token)


from dataclasses import dataclass
import inspect
import uuid
from urllib.parse import urlsplit


@dataclass
class HandlerInfo:
    callback: object
    scheme: str = None
    host: str = None
    path: str = None
    required_path_args_names: list = None
    priority: int = 0
    action: str = None
    whitelist_flags: list = None
    blacklist_flags: list = None
    type: str = None
    categories: list = None


def _call(info, intent):
    uri = urlsplit(str(intent.getData()))
    if uri.scheme != "tg" or uri.netloc.lower() not in ("ayu", "axgram", "settings"):
        return
    if uri.query or uri.fragment or (info.host and info.host.lower() != uri.netloc.lower()):
        return
    action = "android.intent.action.VIEW"
    if (info.action and info.action != action) or info.categories or info.type or info.whitelist_flags:
        return
    params = {}
    if info.path:
        pattern = info.path.lstrip("/").split("/")
        segments = uri.path.lstrip("/").split("/")
        if len(pattern) != len(segments):
            return
        for expected, value in zip(pattern, segments):
            if expected.startswith("{") and expected.endswith("}") and value and expected[1:-1].isidentifier():
                params[expected[1:-1]] = value
            elif expected != value:
                return
    if not set(info.required_path_args_names or ()).issubset(params):
        return
    values = dict(params, intent=intent, scheme="tg", host=uri.netloc, path=uri.path,
                  query_args={}, action=action, flags=0, type=None, categories=[])
    signature = inspect.signature(info.callback)
    if any(p.kind == p.VAR_KEYWORD for p in signature.parameters.values()):
        return info.callback(**values)
    kwargs = {key: values[key] for key in signature.parameters if key in values}
    try:
        signature.bind(**kwargs)
    except TypeError:
        return info.callback(intent)
    return info.callback(**kwargs)


class _Handle:
    def __init__(self, plugin):
        self.plugin = plugin
        self.handler_id = uuid.uuid4().hex

    def unhandle(self):
        if self.plugin is not None:
            self.plugin.unhook_method(self)
            self.plugin = None


class IntentsManager:
    HandlerInfo = HandlerInfo
    HandlerHandle = _Handle

    @staticmethod
    def parse(url):
        uri = urlsplit(url)
        if not uri.scheme or not uri.netloc:
            raise ValueError("Invalid URI")
        result = dict(scheme=uri.scheme, host=uri.netloc)
        if uri.path:
            result["path"] = uri.path.lstrip("/")
        return result

    @staticmethod
    def new_global_before_handler(callback=None, scheme="tg", priority=0, *, info=None):
        return IntentsManager._register(info if info is not None else callback, scheme, priority, False)

    @staticmethod
    def new_global_after_handler(info):
        return IntentsManager._register(info, "tg", 0, True)

    @staticmethod
    def _register(callback, scheme, priority, after):
        plugin = _loading.get()
        info = callback if isinstance(callback, HandlerInfo) else HandlerInfo(callback, scheme, priority=priority)
        if plugin is None or info.scheme not in ("tg", None) or not callable(info.callback):
            raise ValueError("Register a public tg handler during plugin load")

        def invoke(param):
            from android.content import Intent
            if _call(info, Intent(param.args[0])) is True and not after:
                param.setResult(True)

        handle = _Handle(plugin)
        if not hasattr(plugin, "_method_hooks"):
            plugin._method_hooks = {}
        plugin._method_hooks[handle] = ("publicTgIntent", int(info.priority or 0), None,
                                        None if after else invoke, invoke if after else None, (), ())
        plugin._refresh_hooks()
        return handle

    @staticmethod
    def unhandle(handler_id):
        plugin = _loading.get()
        if plugin is None:
            raise ValueError("Use plugin.remove_intent_hook outside plugin load")
        plugin.remove_intent_hook(handler_id)


def dispatch_link(event, intent, handlers, active, invoke):
    from android.content import Intent
    reached = []
    for plugin, handle, entry in sorted(handlers, key=lambda row: -row[2][1]):
        if not active(plugin, handle):
            continue
        _, _, method, before, after, filters, after_filters = entry
        if after is not None:
            reached.append((plugin, handle, method, after, after_filters))
        args = ([Intent(intent), False, False, False, None, False, False]
                if event == "publicTgIntent" else
                [None, intent.getData(), False, False, False, None, None, False, False, False])
        param = MethodHookParam(method, None, args)
        invoke(plugin, param, method, before, filters)
        if param.skip_original:
            return [(param, reached), True, True, intent]
    if reached:
        return [(MethodHookParam(None, None, [intent]), reached), False, None, intent]
    return None
