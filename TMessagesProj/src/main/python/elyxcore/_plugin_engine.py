# This is the source code of the exteraGram plugins SDK.
#
# We do not and cannot prevent the use of our code,
# but be respectful and credit the original author.
#
# Copyright @exteraGram, 2022-2026
#
# Licensed under the GNU GPL v. 3 or later, with the additional terms
# in ADDITIONAL_TERMS.md at the root of the repository.

# AxGram port: the Android host controls activation and persistence. Use the
# already inspected archive, keeping one module namespace per active instance.
from base_plugin import BasePlugin
from ._importer import Environment
from .localization import _resolve_description


class ElyxEngine:
    ID = "elyx-py"
    DEFAULT_EXTENSIONS = ["elyx", "eaf"]

    def getPluginSetting(self, pluginId, key, defaultValue):
        import plugin_settings
        result = plugin_settings.get_setting(pluginId, key, defaultValue)
        return defaultValue if result is None else result

    def setPluginSetting(self, pluginId, key, value):
        import plugin_settings
        plugin_settings.set_setting(pluginId, key, value)

    def clearPluginSettings(self, plugin_id):
        import plugin_settings
        plugin_settings.clear_settings(plugin_id)

    def getAllPluginSettings(self, pluginId, to_java_map=False):
        import plugin_settings
        return plugin_settings.get_all_settings(pluginId)

    def __init__(self):
        self.plugins_instances = {}
        self.environments = {}

    def loadPlugin(self, pluginId, module, data, fallback):
        if pluginId in self.environments:
            raise RuntimeError("Plugin is already loaded")
        meta = data["meta"]
        if meta["id"] != pluginId:
            raise ValueError("Mismatched Elyx identity")
        namespace = vars(module)
        env = module._ax_environment = Environment(data,namespace,fallback)
        self.environments[pluginId] = env
        try:
            main_file = env.start()
            namespace.update({k:v for k,v in vars(main_file).items() if not k.startswith("_")})
            candidates = [v for v in vars(main_file).values()
                          if isinstance(v,type) and v is not BasePlugin and issubclass(v,BasePlugin)
                          and v.__module__.startswith(env.prefix)]
            if not candidates:
                raise ValueError("A plugin must declare a BasePlugin subclass")
            # A local entry point takes precedence over an imported helper base.
            plugin_class = next((v for v in candidates if v.__module__ == main_file.__name__), candidates[0])
            instance = plugin_class()
            instance.id = pluginId
            instance.name = meta["name"]
            instance.version = meta.get("version","1.0")
            instance.author = meta.get("author","")
            instance.icon = meta.get("icon")
            instance.min_version = meta.get("min_version","")
            instance.enabled = instance.initialized = False
            instance.error_message = None
            instance.strings = env.plugin.structure.strings
            instance.description = _resolve_description(meta.get("description") or "",instance.strings)
            if not hasattr(instance, "assets"):
                instance.assets = env.plugin.assets
            env.plugin.instance = instance
            env.plugin.plugin_class = plugin_class
            self.plugins_instances[pluginId] = instance
            return instance
        except BaseException:
            self.unloadPlugin(pluginId, env)
            raise

    def unloadPlugin(self, pluginId, env):
        if self.environments.get(pluginId) is env:
            self.environments.pop(pluginId,None)
            self.plugins_instances.pop(pluginId,None)
        if not env.closed:
            env.plugin.instance = env.plugin.plugin_class = None
            env.close()


engine = ElyxEngine()
