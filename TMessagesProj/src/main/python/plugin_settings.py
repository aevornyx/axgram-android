"""Bridge the SDK settings controller to the current AxGram plugin instance."""
from copy import deepcopy
from extera_utils import lifecycle


def _owner(plugin_id):
    scope = lifecycle.capture_scope()
    if scope is None or scope.plugin_id != plugin_id or scope.stop_event.is_set():
        raise PermissionError("Settings belong to a different or stopped plugin")
    owner = getattr(scope, "ax_instance", lambda: None)()
    if owner is None:
        raise RuntimeError("Settings are available starting with on_plugin_load")
    return owner


def get_all_settings(plugin_id):
    return deepcopy(_owner(plugin_id).export_settings())


def get_setting(plugin_id, key, default=None):
    return get_all_settings(plugin_id).get(key, default)


def set_setting(plugin_id, key, value):
    _owner(plugin_id).set_setting(key, deepcopy(value))


def set_all_settings(plugin_id, settings):
    _owner(plugin_id).import_settings(deepcopy(settings), False)


def clear_settings(plugin_id):
    set_all_settings(plugin_id, {})


def refresh_settings(plugin_id):
    _owner(plugin_id)._refresh_settings()
