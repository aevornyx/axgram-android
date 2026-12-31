/*

 This is the source code of exteraGram for Android.

 We do not and cannot prevent the use of our code,
 but be respectful and credit the original author.

 Copyright @exteraGram, 2022-2026

 Licensed under the GNU GPL v. 3 or later, with the additional terms
 in ADDITIONAL_TERMS.md at the root of the repository.

*/

package com.exteragram.messenger.plugins

// AxGram adaptation. Retain the existing per-plugin lifecycle and preferences.
import com.exteragram.messenger.plugins.models.SettingItem
import android.content.Context
import org.telegram.messenger.ApplicationLoader
import org.telegram.messenger.SendMessagesHelper
import org.telegram.tgnet.TLObject
import org.telegram.tgnet.TLRPC
import com.exteragram.messenger.plugins.hooks.PluginsHooks
import one.axgram.core.settings.AxPluginHooks
import one.axgram.core.settings.AxPluginRuntime
import java.io.File

@androidx.annotation.Keep
class PluginsController private constructor() : PluginsHooks {
    // Reuse the host dispatcher and its exclusions. Never let a caller rename a sensitive request.
    override fun executePreRequestHook(requestName: String, account: Int, request: TLObject): TLObject? =
        AxPluginHooks.apply("pre", account, request, request, null)

    override fun executePostRequestHook(requestName: String, account: Int, response: TLObject?,
                                        error: TLRPC.TL_error?): PluginsHooks.PostRequestResult {
        val errors = arrayOf<Any?>(error)
        val updated = AxPluginHooks.applyNamedPost(account, requestName, response, error, errors)
        return PluginsHooks.PostRequestResult(updated, errors[0] as? TLRPC.TL_error)
    }

    override fun executeUpdateHook(updateName: String, account: Int, update: TLRPC.Update): TLRPC.Update? =
        AxPluginHooks.apply("update", account, update, update, null)

    override fun executeUpdatesHook(containerName: String, account: Int, updates: TLRPC.Updates): TLRPC.Updates? =
        AxPluginHooks.apply("updates", account, updates, updates, null)

    override fun executeSendMessageHook(account: Int, params: SendMessagesHelper.SendMessageParams): SendMessagesHelper.SendMessageParams? =
        AxPluginHooks.apply("send", account, params, params, null)

    companion object {
        private val instance = PluginsController()
        @JvmStatic fun getEngines(): java.util.concurrent.ConcurrentHashMap<String,PluginsEngine> =
            java.util.concurrent.ConcurrentHashMap(instance.engines)
        @JvmStatic fun getInstance(): PluginsController = instance
    }
    @androidx.annotation.Keep
    interface PluginsEngine {
        fun getPluginPath(id: String): String?
        fun loadPluginSettings(id: String): List<SettingItem>?
        fun getPluginSetting(pluginId: String,key: String,defaultValue: Any?): Any?
        fun setPluginSetting(pluginId: String,key: String,value: Any?)
        fun clearPluginSettings(pluginId: String)
        fun getAllPluginSettings(pluginId: String): Map<String, *>?
    }
    private val python = PythonPluginsEngine()
    private val engines = mapOf<String,PluginsEngine>(PluginsConstants.PYTHON to python, "elyx-py" to PythonPluginsEngine())
    fun isInitialized(): Boolean = com.chaquo.python.Python.isStarted()
    fun addEventHook(pluginId: String?, hookName: String, matchSubstring: Boolean, priority: Int) {
        if (pluginId.isNullOrEmpty() || hookName.isEmpty()) return
        val record = com.exteragram.messenger.plugins.hooks.EventHookRecord(pluginId, hookName, matchSubstring, priority)
        python.event(pluginId, "add_event", record.getHookName()!!, record.isMatchSubstring(), record.getPriority())
    }
    fun removeEventHook(pluginId: String?, hookName: String) {
        if (!pluginId.isNullOrEmpty()) python.event(pluginId, "remove_event", hookName, false, 0)
    }
    fun getPluginsDir() = File(ApplicationLoader.applicationContext.filesDir,"ax_plugins")
    fun getPluginPreferences() = ApplicationLoader.applicationContext.getSharedPreferences("ax_plugin_compat", Context.MODE_PRIVATE)
    fun isPluginActive(id: String?): Boolean = !id.isNullOrEmpty() && python.isActive(id)
    fun getPluginEngine(pluginId: String?): PluginsEngine? {
        if (pluginId.isNullOrEmpty()) return null
        return engines[python.engineId(pluginId) ?: return null]
    }
    fun loadPluginSettings(id: String) {
        if(isPluginActive(id)) AxPluginRuntime.refreshVisibleSettings(id)
    }
    fun getPluginSettingsList(pluginId: String?): List<SettingItem>? =
        pluginId?.let { getPluginEngine(it)?.loadPluginSettings(it) }
    fun setPluginSetting(pluginId: String?,key: String?,value: Any?) {
        if(!pluginId.isNullOrEmpty() && !key.isNullOrEmpty()) getPluginEngine(pluginId)?.setPluginSetting(pluginId,key,value)
    }
    fun getPluginPath(id: String?): String? {
        if (id.isNullOrEmpty()) {
            return null
        }
        return getPluginEngine(id)?.getPluginPath(id)
    }

    fun getPluginSettingsPreferences(pluginId: String?): Map<String, *>? {
        return getPluginEngine(pluginId)?.getAllPluginSettings(pluginId!!)
    }

    fun hasPluginSettingsPreferences(pluginId: String?): Boolean {
        return !getPluginSettingsPreferences(pluginId).isNullOrEmpty()
    }

    fun getPluginSettingBoolean(pluginId: String?, key: String?, defaultValue: Boolean): Boolean {
        if (pluginId.isNullOrEmpty() || key.isNullOrEmpty()) {
            return defaultValue
        }
        val engine = getPluginEngine(pluginId)
        if (engine != null) {
            val value = engine.getPluginSetting(pluginId, key, defaultValue)
            if (value is Boolean) {
                return value
            }
        }
        return defaultValue
    }

    fun getPluginSettingString(pluginId: String?, key: String?, defaultValue: String?): String? {
        if (pluginId.isNullOrEmpty() || key.isNullOrEmpty()) {
            return defaultValue
        }
        val engine = getPluginEngine(pluginId)
        if (engine != null) {
            val value = engine.getPluginSetting(pluginId, key, defaultValue)
            if (value != null) {
                return value.toString()
            }
        }
        return defaultValue
    }

    fun getPluginSettingInt(pluginId: String?, key: String?, defaultValue: Int): Int {
        if (pluginId.isNullOrEmpty() || key.isNullOrEmpty()) {
            return defaultValue
        }
        val engine = getPluginEngine(pluginId)
        if (engine != null) {
            val value = engine.getPluginSetting(pluginId, key, defaultValue)
            if (value is Number) {
                return value.toInt()
            }
        }
        return defaultValue
    }

}
