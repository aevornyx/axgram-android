# This is the source code of the exteraGram plugins SDK.
#
# We do not and cannot prevent the use of our code,
# but be respectful and credit the original author.
#
# Copyright @exteraGram, 2022-2026
#
# Licensed under the GNU GPL v. 3 or later, with the additional terms
# in EXTERAGRAM_ADDITIONAL_TERMS.md at the root of the repository.
# AxGram lifecycle adapter
from extera_utils import lifecycle
from extera_utils.keywords import sdk_keywords
from typing import Optional, List
from dataclasses import dataclass
from enum import Enum
import logging
import ax_native_ui
from contextvars import ContextVar
from copy import deepcopy
from threading import RLock
from method_hooks import XposedHook, HookFilter, HookFilterData, MethodHook, MethodReplacement, UI_METHODS, adapt_custom_saved_messages, hook_filters


hook_account = ContextVar("axgram_hook_account", default=None)


@dataclass
class PluginMetadata:
    id: str
    name: str
    description: str
    author: str
    version: str
    icon: str
    min_version: str
    requirements: List[str]


class IntentHookType(Enum):
    BEFORE = 0
    AFTER = 1



def fn_hook_filters(field_name):
    def decorate(func):
        func.__hook_filters__ = lambda instance: tuple(getattr(instance, field_name, None) or ())
        return func
    return decorate


class BaseHook(MethodHook):
    def __init__(self, plugin=None, *, before=None, after=None, before_filters=None, after_filters=None):
        self.plugin = plugin
        self.before, self.after = before, after
        self.before_filters, self.after_filters = before_filters, after_filters

    @fn_hook_filters("before_filters")
    def before_hooked_method(self, param):
        if self.before:
            return self.before(param)

    @fn_hook_filters("after_filters")
    def after_hooked_method(self, param):
        if self.after:
            return self.after(param)


def _argument(name, original, alias):
    if original is not None and alias is not None:
        raise TypeError("Duplicate argument: " + name)
    return original if original is not None else alias


class PartialChain:
    """Return-value interception at the method boundary."""
    def __init__(self, param):
        self._param = param
        self.caller = self.this_object = param.thisObject
        self.threw = False

    @property
    def args(self):
        return [self._param.getResult()]

    def arg(self, index):
        return self.args[index]

    def proceed(self, *args):
        if len(args) > 1:
            raise TypeError("Expected one return value")
        return args[0] if args else self._param.getResult()


class _Registration:
    def __init__(self, plugin, method):
        import weakref
        self.owner = weakref.ref(plugin)
        self.method = method

    def getHookedMethod(self):
        return self.method

    def unhook(self):
        plugin = self.owner()
        if plugin is not None:
            plugin.unhook_method(self)


class HookStrategy(Enum):
    DEFAULT = "default"
    CANCEL = "cancel"
    MODIFY = "modify"
    MODIFY_FINAL = "modify_final"


@dataclass
class HookResult:
    strategy: HookStrategy = HookStrategy.DEFAULT
    request: object = None
    response: object = None
    update: object = None
    updates: object = None
    error: object = None
    params: object = None


class MenuItemType(Enum):
    MAIN_MENU = "main_menu"
    DRAWER_MENU = "drawer_menu"
    CHAT_ACTION_MENU = "chat_action_menu"
    MESSAGE_CONTEXT_MENU = "message_context_menu"
    PROFILE_ACTION_MENU = "profile_action_menu"


class AppEvent(Enum):
    START = "START"
    STOP = "STOP"
    PAUSE = "PAUSE"
    RESUME = "RESUME"


@dataclass
class MenuItemData:
    menu_type: MenuItemType
    text: str
    on_click: object
    item_id: str = None
    icon: str = None
    subtext: str = None
    condition: Optional[str] = None
    priority: int = 0
    on_long_click: object = None

    def __post_init__(self):
        # Older AxGram builds accepted priority before condition.
        if isinstance(self.condition, int) and (self.priority == 0 or isinstance(self.priority, str)):
            self.condition, self.priority = self.priority or None, self.condition


class PluginError(Exception):
    plugin_id: Optional[str]

    def __init__(self, message: str, plugin_id: Optional[str] = None):
        super().__init__(message)
        self.plugin_id = plugin_id


class BasePlugin:
    def __init__(self):

        self._lifecycle = lifecycle.capture_scope(type(self))
        self.id: str = ""
        self.name: str = ""
        self.description: str = ""
        self.author: str = ""
        self.min_version: str = ""
        self.version: str = ""
        self.requirements: List[str] = []
        self.icon: Optional[str] = None
        self.error_message: Optional[str] = None
        self.enabled: bool = False
        self.initialized: bool = False

    @property
    def stop_event(self):
        return self._lifecycle.stop_event if self._lifecycle is not None else None

    def register_cleanup(self, cleanup):
        if self._lifecycle is None:
            raise RuntimeError("Plugin lifecycle is not initialized")
        return self._lifecycle.register_cleanup(cleanup)

    def client(self, account=None):
        from client_utils import get_client
        return get_client(account)

    def hook_method(self, method=None, hook=None, priority=0, *, before=None, after=None,
                    before_filters=(), after_filters=(), method_or_constructor=None, xposed_hook=None):
        method = _argument("method", method, method_or_constructor)
        hook = _argument("hook", hook, xposed_hook)
        priority = 0 if priority is None else int(priority)
        if method is None:
            raise TypeError("Missing method or constructor")
        if getattr(self, "_ax_detached", False):
            raise RuntimeError("Plugin is unloaded")
        owner = str(method.getDeclaringClass().getName())
        name = str(method.getName())
        constructor = name == owner
        signature = (owner, "<init>" if constructor else name,
                     tuple(str(arg.getName()) for arg in method.getParameterTypes()))
        event = UI_METHODS.get(signature)
        disable_web_login = (
            getattr(self, "_plugin_id", None) == "ui_tweaks"
            and type(hook).__name__ == "DisableAutoWebLoginHook"
            and signature == ("org.telegram.messenger.browser.Browser", "openUrl", (
                "android.content.Context", "android.net.Uri", "boolean", "boolean", "boolean",
                "org.telegram.messenger.browser.Browser$Progress", "java.lang.String",
                "boolean", "boolean", "boolean",
            ))
        )
        if disable_web_login:
            event = "disableBrowserAutoLogin"
        if before is None and not (isinstance(hook, BaseHook) and hook.before is None
                                  and type(hook).before_hooked_method is BaseHook.before_hooked_method):
            before = getattr(hook, "before_hooked_method", None)
        after = after or getattr(hook, "after_hooked_method", None)
        if getattr(before, "__func__", None) is MethodHook.before_hooked_method:
            before = None
        if getattr(after, "__func__", None) is MethodHook.after_hooked_method:
            after = None
        if before is None and after is None:
            raise TypeError("A method hook needs a callback")
        if event is None or (constructor and before is not None and ax_native_ui.supports(method)):
            if not ax_native_ui.supports(method):
                raise NotImplementedError("AxGram has no UI hook for " + str(method))
            return ax_native_ui.attach(self, _Registration(self, method), method, priority,
                                       before, after, before_filters, after_filters)
        if disable_web_login:
            # The legacy hook clears the account's shared domain list. Apply the preference per navigation.
            def before(param):
                if self.get_setting("disable_auto_web_login", False):
                    param.setResult(True)
        if (event == "dismissContentPreview" and getattr(self, "_plugin_id", None) == "ui_tweaks"
                and type(hook).__name__ == "GifDismissHook"):
            event = "gifPreviewDismissed"
        if (event == "chatForwardToSavedMessages" and getattr(self, "_plugin_id", None) == "ui_tweaks"
                and before is not None and type(hook).__name__ == "CustomSavedMessagesHook"):
            before = adapt_custom_saved_messages(self, before)
        if constructor and before is not None:
            raise NotImplementedError("AxGram constructor hooks run after initialization")
        if not hasattr(self, "_method_hooks"):
            self._method_hooks = {}
        handle = _Registration(self, method)
        if event == "gifPreviewMenu" and getattr(self, "_plugin_id", None) == "ui_tweaks" and type(hook).__name__ == "GifSpoilerHook":
            # UiTweaks calls cleanup_menu_items on the returned hook when the preview closes.
            handle = hook
        self._method_hooks[handle] = (event, int(priority), method, before, after,
                                      tuple(before_filters or ()), tuple(after_filters or ()))
        self._refresh_hooks()
        return handle

    def hook_call_site(self, in_method, callee, callback, occurrence=-1, priority=None):
        import ax_partial
        return ax_partial.install(self, "call", in_method, callee, callback, occurrence, priority)

    def hook_field_read(self, in_method, field, callback, occurrence=-1, priority=None):
        import ax_partial
        return ax_partial.install(self, "read", in_method, field, callback, occurrence, priority)

    def hook_field_write(self, in_method, field, callback, occurrence=-1, priority=None):
        import ax_partial
        return ax_partial.install(self, "write", in_method, field, callback, occurrence, priority)

    def hook_string_constant(self, in_method, text, callback, occurrence=-1, priority=None):
        import ax_partial
        return ax_partial.install(self, "string", in_method, text, callback, occurrence, priority)

    def hook_return_value(self, in_method, callback, occurrence=-1, priority=None):
        if ax_native_ui.supports(in_method):
            import ax_partial
            return ax_partial.install(self, "return", in_method, None, callback, occurrence, priority)
        if occurrence != -1:
            raise NotImplementedError("Individual return instructions are not supported")
        def intercept(param):
            if not param.hasThrowable():
                param.setResult(callback(PartialChain(param)))
        return self.hook_method(in_method, after=intercept, priority=priority)

    def unhook_partial(self, handle):
        self.unhook_method(handle)

    def unhook_method(self, handle=None, *, unhook=None):
        handle = _argument("unhook", handle, unhook)
        if isinstance(handle, (list, tuple, set)):
            for item in tuple(handle):
                self.unhook_method(item)
            return
        binding = getattr(self, "_ax_native_hooks", {}).pop(handle, None)
        if binding is not None:
            binding.detach()
            return
        getattr(self, "_method_hooks", {}).pop(handle, None)
        self._refresh_hooks()

    def hook_all_constructors(self, clazz=None, hook=None, priority=0, **options):
        clazz = _argument("hook_class", clazz, options.pop("hook_class", None))
        reflected = clazz if hasattr(clazz, "getDeclaredConstructors") else clazz.getClass()
        constructors = [c for c in reflected.getDeclaredConstructors()
                        if ax_native_ui.supports(c) or (str(reflected.getName()), "<init>",
                            tuple(str(t.getName()) for t in c.getParameterTypes())) in UI_METHODS]
        if not constructors:
            raise NotImplementedError(f"No constructor hook for {reflected.getName()}")
        handles = []
        try:
            for constructor in constructors:
                handles.append(self.hook_method(constructor, hook, priority, **options))
        except Exception:
            for handle in handles:
                self.unhook_method(handle)
            raise
        return handles

    def hook_all_methods(self, clazz=None, name=None, hook=None, priority=0, **options):
        clazz = _argument("hook_class", clazz, options.pop("hook_class", None))
        name = _argument("method_name", name, options.pop("method_name", None))
        if hasattr(clazz, "getDeclaredMethods"):
            reflected = clazz
        else:
            reflected = clazz.getClass()
        events = {types for owner, method, types in UI_METHODS
                  if owner == str(reflected.getName()) and method == name}

        handles = []
        try:
            for method in reflected.getDeclaredMethods():
                if (str(method.getName()) == name
                        and (tuple(str(arg.getName()) for arg in method.getParameterTypes()) in events
                             or ax_native_ui.supports(method))):
                    handles.append(self.hook_method(method, hook, priority, **options))
        except Exception:
            self.unhook_method(handles)
            raise
        if not handles:
            raise NotImplementedError(f"AxGram has no method hook for {reflected.getName()}.{name}")
        return handles

    def add_file_hook(self, file_info):
        from file_utils import FilesController
        return FilesController._register(self, file_info)

    def remove_file_hook(self, ext, secret):
        from file_utils import FilesController
        FilesController.unregister(ext, secret)

    def add_intent_hook(self, info, type):
        from intents import IntentsManager, loading_plugin
        if not isinstance(info, IntentsManager.HandlerInfo) or not isinstance(type, IntentHookType):
            raise ValueError("Invalid intent handler")
        with loading_plugin(self):
            if type == IntentHookType.BEFORE:
                return IntentsManager.new_global_before_handler(info)
            return IntentsManager.new_global_after_handler(info)

    def remove_intent_hook(self, handler_id):
        from intents import IntentsManager
        for handle in list(getattr(self, "_method_hooks", {})):
            if isinstance(handle, IntentsManager.HandlerHandle) and (
                    handle is handler_id or handle.handler_id == handler_id):
                handle.unhandle()
                return

    def add_hook(self, name, match_substring=False, priority=0):
        if not isinstance(name, str) or not name:
            raise ValueError("A hook requires a request or update name")
        if not hasattr(self, "_ax_request_hooks"):
            self._ax_request_hooks = {}
        self._ax_request_hooks[(name, bool(match_substring))] = 0 if priority is None else int(priority)
        self._refresh_hooks()

    def remove_hook(self, name, match_substring=False):
        getattr(self, "_ax_request_hooks", {}).pop((name, bool(match_substring)), None)
        self._refresh_hooks()

    def add_on_send_message_hook(self, priority=0):
        self._send_hook_priority = 0 if priority is None else int(priority)
        self._refresh_hooks()

    def remove_on_send_message_hook(self):
        self._send_hook_priority = None
        self._refresh_hooks()

    def _refresh_hooks(self):
        listener = getattr(self, "_hook_state_changed", None)
        if listener is not None:
            listener()

    def pre_request_hook(self, request_name, account, request):
        return HookResult()

    def post_request_hook(self, request_name, account, response, error):
        return HookResult()

    def on_update_hook(self, update_name, account, update):
        return HookResult()

    def on_updates_hook(self, container_name, account, updates):
        return HookResult()

    def on_send_message_hook(self, account, params):
        return HookResult()

    @property
    def logger(self):
        if self.__dict__.get("_custom_logger") is not None:
            return self._custom_logger
        from log_utils import _plugin_logger
        return _plugin_logger(getattr(self, "_plugin_id", type(self).__name__))

    @logger.setter
    def logger(self, value):
        self._custom_logger = value

    def log(self, message):
        self.logger.info(str(message))

    def create_settings(self):
        return []

    def _settings_lock(self):
        lock = self.__dict__.get("_ax_preferences_lock")
        if lock is None:
            lock = self.__dict__.setdefault("_ax_preferences_lock", RLock())
        return lock

    def get_setting(self, key, default=None):
        with self._settings_lock():
            preferences = getattr(self, "_preferences", {})
            return deepcopy(preferences[key]) if key in preferences else default

    def _commit_preferences(self, settings):
        if getattr(self, "_ax_preferences_closed", False):
            raise RuntimeError("Cannot write settings after plugin unload")
        self._save_preferences(settings)
        self._preferences = settings

    def set_setting(self, key, value, reload_settings=False):
        if not isinstance(key, str):
            raise ValueError("Plugin setting keys must be strings")
        with self._settings_lock():
            updated = dict(getattr(self, "_preferences", {}))
            updated[key] = deepcopy(value)
            self._commit_preferences(updated)
        if reload_settings and hasattr(self, "_refresh_settings"):
            self._refresh_settings()

    def export_settings(self):
        with self._settings_lock():
            return deepcopy(getattr(self, "_preferences", {}))

    def import_settings(self, settings, reload_settings=True):
        if not isinstance(settings, dict) or not all(isinstance(key, str) for key in settings):
            raise ValueError("Plugin settings must be a dictionary with string keys")
        with self._settings_lock():
            self._commit_preferences(deepcopy(settings))
        if reload_settings and hasattr(self, "_refresh_settings"):
            self._refresh_settings()

    def on_plugin_load(self):
        pass

    def _invoke_plugin_unload(self):
        scope = getattr(self, "_lifecycle", None)
        if scope is None:
            return self.on_plugin_unload()
        with lifecycle.cleanup_context(scope):
            self.on_plugin_unload()

    def on_plugin_unload(self):
        pass

    def on_app_event(self, event_type: AppEvent):
        pass

    @sdk_keywords(menu_item_data="item")
    def add_menu_item(self, item):
        if not isinstance(item, MenuItemData) or not isinstance(item.menu_type, MenuItemType):
            raise ValueError("Unsupported plugin menu")
        if not callable(item.on_click) or not isinstance(item.text, str) or not item.text.strip():
            raise ValueError("A menu item requires a title and callback")
        if item.on_long_click is not None and not callable(item.on_long_click):
            raise ValueError("Invalid menu long press callback")
        if not hasattr(self, "_menu"):
            self._menu = {}
        if len(self._menu) >= 20:
            raise ValueError("Too many menu items")
        item_id = item.item_id
        if not item_id:
            index = 1
            while str(index) in self._menu:
                index += 1
            item_id = str(index)
        self._menu[item_id] = item
        self._refresh_hooks()
        return item_id

    def remove_menu_item(self, item_id):
        getattr(self, "_menu", {}).pop(item_id, None)
        self._refresh_hooks()
