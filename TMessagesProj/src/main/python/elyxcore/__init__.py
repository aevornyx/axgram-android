"""AxGram adapter for the public Elyx environment."""
import importlib
from plugin_bundle import Asset, Assets, Strings, Values, AssetNotFoundException, AssetsDirNotFoundException
from .settings import SettingsController
from extera_utils import lifecycle


class LazyDict(Values):
    __setattr__ = dict.__setitem__


def _current():
    scope = lifecycle.capture_scope()
    env = getattr(scope, "ax_environment", None)
    if env is None or scope.stop_event.is_set():
        raise RuntimeError("No active Elyx environment")
    return env


def get_environment():
    api = _current().modules["elyx"]
    return {k:getattr(api,k) for k in ("settings","strings","assets","metainfo","refmap")}


def import_module(name, package=None):
    from ._importer import importer
    return importer.import_module(name, package)


from .utils import gen, gen2

_CALLBACKS = ("OnClickListener", "Runnable", "Callback", "Callback2", "Callback3", "CallbackReturn")


def __getattr__(name):
    if name not in _CALLBACKS:
        raise AttributeError(name)
    if name == "OnClickListener":
        from android.view import View
        return gen(View.OnClickListener, "onClick")
    if name == "Runnable":
        from java.lang import Runnable
        return gen(Runnable, "run")
    from org.telegram.messenger import Utilities
    return gen(getattr(Utilities, name), "run", name == "CallbackReturn")
