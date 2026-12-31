"""Adapters for Java interfaces and the WebView callback classes used by plugins."""
import logging
from functools import lru_cache

__all__ = ["Base", "java_subclass", "joverride", "joverload"]


def joverride():
    def decorate(fn):
        fn._ax_signature = (fn.__name__, None)
        return fn
    return decorate


def joverload(name, parameters):
    def decorate(fn):
        fn._ax_signature = (name, tuple(parameters))
        return fn
    return decorate


class Base:
    @classmethod
    def extends(cls, java_class, *interfaces, **options):
        return java_subclass(java_class, *interfaces, **options)

    @classmethod
    def bind(cls, java_class, *interfaces, **options):
        return cls.extends(java_class, *interfaces, **options)(cls)

    @classmethod
    def new_java_instance(cls, *args):
        return cls.new_instance(init_args=args).java

    @classmethod
    def new_instance(cls, init_args=None, init_kwargs=None):
        instance = cls(*(init_args or ()), **(init_kwargs or {}))
        from extera_utils import lifecycle
        instance._ax_scope = lifecycle.capture_scope(cls)
        instance.java = cls._ax_factory(instance)
        return instance


def _methods(cls):
    result = {}
    for parent in reversed(cls.__mro__):
        for name, method in vars(parent).items():
            sig = getattr(method, "_ax_signature", None)
            if sig:
                result[sig] = name
    return result


_VIEW = "android.webkit.WebView"
_STR = "java.lang.String"
_REQUEST = "android.webkit.WebResourceRequest"
_WEB = {
    "progress": ("onProgressChanged", (_VIEW, "int")),
    "finished": ("onPageFinished", (_VIEW, _STR)),
    "visited": ("doUpdateVisitedHistory", (_VIEW, _STR, "boolean")),
    "navigate": ("shouldOverrideUrlLoading", (_VIEW, _STR)),
    "request": ("shouldOverrideUrlLoading", (_VIEW, _REQUEST)),
}


def _select_method(methods, name, args):
    choices = [(types, attr) for (key, types), attr in methods.items()
               if key == name and types is not None and len(types) == len(args)]
    if len(choices) == 1:
        return choices[0][1]
    if not choices:
        return methods.get((name, None), name)
    ranked = []
    for types, attr in choices:
        scores = [_match_type(t, value) for t, value in zip(types,args)]
        if all(score >= 0 for score in scores):
            ranked.append((sum(scores),attr))
    ranked.sort(reverse=True)
    if ranked and (len(ranked) == 1 or ranked[0][0] > ranked[1][0]):
        return ranked[0][1]
    fallback = methods.get((name, None))
    if fallback:
        return fallback
    raise TypeError("Ambiguous Java interface overload: " + name)


def _match_type(expected, value):
    if isinstance(expected, type):
        return 3 if isinstance(value, expected) else -1
    primitive = {"boolean":bool,"byte":int,"short":int,"int":int,"long":int,
                 "float":float,"double":float,"char":str}
    if expected in primitive:
        return 3 if type(value) is primitive[expected] and (expected!="char" or len(value)==1) else -1
    if value is None or expected == "java.lang.Object":
        return 0
    if isinstance(value,str):
        return {"java.lang.String":4,"java.lang.CharSequence":2}.get(expected,-1)
    if hasattr(value,"getClass") and str(value.getClass().getName()) == expected:
        return 4
    try:
        from java import jclass
        return 2 if isinstance(value,jclass(expected)) else -1
    except (ImportError,TypeError,ValueError):
        return -1


def _dispatch(target, key, args):
    scope = getattr(target, "_ax_scope", None)
    if scope is not None and scope.stop_event.is_set():
        return False
    name, types = _WEB[key]
    methods = target._ax_methods
    method = methods.get((name, types), methods.get((name, None)))
    if not method and key == "request" and args[1] is not None:
        return _dispatch(target, "navigate", (args[0], str(args[1].getUrl())))
    if method:
        try:
            return getattr(target, method)(*args)
        except Exception:
            logging.getLogger("AxGramPlugin").exception("Web callback failed: %s", name)
    return False


@lru_cache(maxsize=1)
def _web_listener():
    from java import dynamic_proxy
    from one.axgram.core.settings import AxWebCallbacks

    class Listener(dynamic_proxy(AxWebCallbacks.Listener)):
        def __init__(self, target):
            super().__init__()
            self.target = target

        def progress(self, view, value):
            _dispatch(self.target, "progress", (view, value))

        def finished(self, view, url):
            _dispatch(self.target, "finished", (view, url))

        def visited(self, view, url, reload):
            _dispatch(self.target, "visited", (view, url, reload))

        def navigate(self, view, url):
            return bool(_dispatch(self.target, "navigate", (view, url)))

        def request(self, view, request):
            return bool(_dispatch(self.target, "request", (view, request)))

    return Listener


def _interface_factory(interfaces, methods):
    from java import dynamic_proxy

    def init(self, target):
        proxy_base.__init__(self)
        self.target = target

    def forward(name):
        def invoke(self, *args):
            scope = getattr(self.target, "_ax_scope", None)
            if scope is not None and scope.stop_event.is_set():
                return None
            attr = _select_method(methods, name, args)
            return getattr(self.target, attr)(*args)
        return invoke

    proxy_base = dynamic_proxy(*interfaces)
    members = {name: forward(name) for name, _ in methods}
    members["__init__"] = init
    members["__module__"] = __name__
    return type("PluginListener", (proxy_base,), members)


def java_subclass(parent, *interfaces, methods=None, constructors=None, custom_name=None):
    if methods or constructors:
        raise NotImplementedError("Explicit Java method or constructor definitions require a bytecode proxy")

    def decorate(cls):
        from java.lang import Object
        from android.webkit import WebViewClient, WebChromeClient
        cls.__jbaseclass__ = parent
        cls.__jinterfaces__ = tuple(interfaces)
        cls.__jproxy_custom_name__ = custom_name or cls.__name__
        cls._ax_methods = _methods(cls)
        if parent in (WebViewClient, WebChromeClient) and not interfaces:
            from one.axgram.core.settings import AxWebCallbacks
            create = AxWebCallbacks.client if parent == WebViewClient else AxWebCallbacks.chrome
            cls._ax_factory = staticmethod(lambda obj: create(_web_listener()(obj)))
        elif parent == Object and interfaces:
            cls._ax_factory = staticmethod(_interface_factory(interfaces, cls._ax_methods))
        else:
            raise NotImplementedError(f"Unsupported Java subclass: {parent}")
        return cls
    return decorate

# Keep the interface bridge for Android 6/7 and host-side tests.
try:
    from android.os import Build as _Build
except ImportError:
    _Build = None
if _Build is not None and _Build.VERSION.SDK_INT >= 26:
    from extera_utils import _class_proxy
    __all__ = ['Base', 'java_subclass', 'joverride', 'joverload', 'jmethod', 'jfield', 'jconstructor', 'jpreconstructor', 'jgetmethod', 'jsetmethod', 'jmvelmethod', 'jmveloverride', 'jMVELmethod', 'jMVELoverride', 'jclassbuilder', 'PyObj', 'JHelper', 'JField', 'JMvelMethod', 'ClassInterceptor', 'class_proxy', 'release_plugin', 'collect_peers']
    globals().update({name: getattr(_class_proxy, name) for name in __all__})
