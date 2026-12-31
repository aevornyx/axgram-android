/*

 This is the source code of exteraGram for Android.

 We do not and cannot prevent the use of our code,
 but be respectful and credit the original author.

 Copyright @exteraGram, 2022-2026

 Licensed under the GNU GPL v. 3 or later, with the additional terms
 in ADDITIONAL_TERMS.md at the root of the repository.

*/

package com.exteragram.messenger.plugins

// AxGram port: native settings engine backed by the active scoped Python runtime.
import android.view.View
import com.chaquo.python.PyObject
import com.chaquo.python.Python
import com.exteragram.messenger.plugins.models.*
import com.exteragram.messenger.plugins.utils.PyObjectUtils
import org.telegram.messenger.FileLog
import org.telegram.ui.Components.UItem

@androidx.annotation.Keep
class PythonPluginsEngine : PluginsController.PluginsEngine {
    private fun call(id: String, action: String, vararg args: Any?): PyObject? {
        if (!Python.isStarted()) return null
        return Python.getInstance().getModule("plugin_manager").callAttr("sdk_controller",id,action,*args)
    }
    internal fun event(id: String, action: String, name: String, partial: Boolean, priority: Int) {
        call(id, action, name, partial, priority)
    }
    internal fun engineId(id: String): String? = call(id,"engine")?.toString()
    fun isActive(id: String): Boolean = call(id,"active")?.toBoolean() == true
    override fun getPluginPath(id: String): String? = call(id,"path")?.toString()
    override fun loadPluginSettings(id: String): List<SettingItem>? =
        call(id,"rows")?.asList()?.let { parsePySettingDefinitions(it) }
    override fun getPluginSetting(pluginId: String,key: String,defaultValue: Any?): Any? =
        call(pluginId,"get",key,defaultValue)?.toJava(Any::class.java) ?: defaultValue
    override fun setPluginSetting(pluginId: String,key: String,value: Any?) {
        call(pluginId,"set",key,value)
    }
    override fun clearPluginSettings(pluginId: String) { call(pluginId,"clear") }
    override fun getAllPluginSettings(pluginId: String): Map<String, *>? =
        call(pluginId,"all")?.asMap()?.entries?.associate { it.key.toString() to it.value?.toJava(Any::class.java) }

    fun parsePySettingDefinitions(pyDefinitionsList: List<PyObject>): List<SettingItem> {
        val javaSettings = ArrayList<SettingItem>(pyDefinitionsList.size)
        for (defMap in pyDefinitionsList) {
            val itemType = PyObjectUtils.getString(defMap, PluginsConstants.Settings.TYPE, null)
            if (itemType == null) {
                FileLog.w("A setting item in a plugin is missing its 'type'. Skipping.")
                continue
            }

            val itemKey = PyObjectUtils.getString(defMap, PluginsConstants.Settings.KEY, null)
            val itemText = PyObjectUtils.getString(defMap, PluginsConstants.Settings.TEXT, null)
            val itemSubtext =
                PyObjectUtils.getString(defMap, PluginsConstants.Settings.SUBTEXT, null)
            val itemIcon = PyObjectUtils.getString(defMap, PluginsConstants.Settings.ICON, null)
            val itemOnChange = defMap[PluginsConstants.Settings.ON_CHANGE]
            val itemOnLongClick = defMap[PluginsConstants.Settings.ON_LONG_CLICK]
            val itemLinkAlias =
                PyObjectUtils.getString(defMap, PluginsConstants.Settings.LINK_ALIAS, null)
            val itemDefault = defMap[PluginsConstants.Settings.DEFAULT]
            val itemOnClick = defMap[PluginsConstants.Settings.ON_CLICK]
            val createSubFragment = defMap[PluginsConstants.Settings.CREATE_SUB_FRAGMENT]

            val currentJavaItem = when (itemType) {
                PluginsConstants.Settings.TYPE_HEADER -> {
                    if (itemText != null) HeaderSetting(itemText) else null
                }

                PluginsConstants.Settings.TYPE_SWITCH -> {
                    if (itemKey != null && itemText != null && itemDefault != null) {
                        SwitchSetting(
                            itemKey,
                            itemText,
                            itemDefault.toBoolean(),
                            itemSubtext,
                            itemIcon,
                            itemOnChange,
                            itemOnLongClick,
                            itemLinkAlias
                        )
                    } else {
                        null
                    }
                }

                PluginsConstants.Settings.TYPE_SELECTOR -> {
                    val itemsList =
                        PyObjectUtils.getStringArray(defMap, PluginsConstants.Settings.ITEMS, null)
                    if (itemKey != null && itemText != null && !itemsList.isNullOrEmpty() && itemDefault != null) {
                        SelectorSetting(
                            itemKey,
                            itemText,
                            itemDefault.toInt(),
                            itemsList,
                            itemIcon,
                            itemOnChange,
                            itemOnLongClick,
                            itemLinkAlias
                        )
                    } else {
                        null
                    }
                }

                PluginsConstants.Settings.TYPE_INPUT -> {
                    if (itemKey != null && itemText != null) {
                        InputSetting(
                            itemKey,
                            itemText,
                            itemDefault?.toString() ?: "",
                            itemSubtext,
                            itemIcon,
                            itemOnChange,
                            itemOnLongClick,
                            itemLinkAlias
                        )
                    } else {
                        null
                    }
                }

                PluginsConstants.Settings.TYPE_EDIT_TEXT -> {
                    val hint = PyObjectUtils.getString(defMap, PluginsConstants.Settings.HINT, null)
                    val multiline =
                        PyObjectUtils.getBoolean(defMap, PluginsConstants.Settings.MULTILINE, false)
                    val maxLength =
                        PyObjectUtils.getInt(defMap, PluginsConstants.Settings.MAX_LENGTH, 256)
                    val mask = PyObjectUtils.getString(defMap, PluginsConstants.Settings.MASK, null)
                    if (itemKey != null && hint != null) {
                        EditTextSetting(
                            itemKey,
                            hint,
                            itemDefault?.toString() ?: "",
                            multiline,
                            maxLength,
                            mask,
                            itemOnChange
                        )
                    } else {
                        null
                    }
                }

                PluginsConstants.Settings.TYPE_TEXT -> {
                    val accent =
                        PyObjectUtils.getBoolean(defMap, PluginsConstants.Settings.ACCENT, false)
                    val red = PyObjectUtils.getBoolean(defMap, PluginsConstants.Settings.RED, false)
                    if (itemText != null) {
                        TextSetting(
                            itemText,
                            itemSubtext,
                            itemIcon,
                            accent,
                            red,
                            itemOnClick,
                            createSubFragment,
                            itemOnLongClick,
                            itemLinkAlias
                        )
                    } else {
                        null
                    }
                }

                PluginsConstants.Settings.TYPE_DIVIDER -> DividerSetting(itemText)
                PluginsConstants.Settings.TYPE_CUSTOM -> {
                    val view = defMap[PluginsConstants.Settings.VIEW]
                    val item = defMap[PluginsConstants.Settings.ITEM]
                    val factory = defMap[PluginsConstants.Settings.FACTORY]
                    val args = defMap[PluginsConstants.Settings.FACTORY_ARGS]
                    when {
                        factory != null -> {
                            val javaFactory = PyObjectUtils.toJavaCompat(
                                factory,
                                CustomSetting.Factory::class.java
                            )
                            if (javaFactory == null) {
                                null
                            } else if (args == null) {
                                CustomSetting(
                                    javaFactory,
                                    itemOnClick,
                                    createSubFragment,
                                    itemOnLongClick,
                                    itemLinkAlias
                                )
                            } else {
                                CustomSetting(
                                    javaFactory,
                                    args,
                                    itemOnClick,
                                    createSubFragment,
                                    itemOnLongClick,
                                    itemLinkAlias
                                )
                            }
                        }

                        item != null -> {
                            val javaItem = PyObjectUtils.toJavaCompat(item, UItem::class.java)
                            if (javaItem != null) {
                                CustomSetting(
                                    javaItem,
                                    itemOnClick,
                                    createSubFragment,
                                    itemOnLongClick,
                                    itemLinkAlias
                                )
                            } else {
                                null
                            }
                        }

                        view != null -> {
                            val javaView = PyObjectUtils.toJavaCompat(view, View::class.java)
                            if (javaView != null) {
                                CustomSetting(
                                    javaView,
                                    itemOnClick,
                                    createSubFragment,
                                    itemOnLongClick,
                                    itemLinkAlias
                                )
                            } else {
                                null
                            }
                        }

                        else -> null
                    }
                }

                else -> null
            }

            if (currentJavaItem != null) {
                javaSettings.add(currentJavaItem)
            }
        }
        return javaSettings
    }

}
