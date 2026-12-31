package one.axgram.core.settings;

import androidx.annotation.Keep;

import com.chaquo.python.PyObject;
import com.chaquo.python.Python;
import com.chaquo.python.android.AndroidPlatform;

import org.json.JSONArray;
import org.json.JSONObject;
import org.telegram.messenger.ApplicationLoader;
import org.telegram.messenger.DispatchQueue;
import org.telegram.messenger.AndroidUtilities;
import org.telegram.messenger.FileLog;
import org.telegram.messenger.LocaleController;
import org.telegram.messenger.R;
import org.telegram.tgnet.TLRPC;
import org.telegram.messenger.MessageObject;
import org.telegram.ui.ActionBar.AlertDialog;
import org.telegram.ui.ActionBar.BaseFragment;
import org.telegram.ui.LaunchActivity;

import java.io.File;
import java.io.FileInputStream;
import java.io.ByteArrayOutputStream;
import java.nio.charset.StandardCharsets;
import java.util.List;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

@Keep
public final class AxPluginRuntime {
    static final ExecutorService WORKER = Executors.newSingleThreadExecutor();
    private static boolean started;
    private static boolean foreground;

    private static class PluginQueue {
        private static final DispatchQueue queue = new DispatchQueue("AxGramPluginCallbacks");
    }

    @Keep
    public static DispatchQueue getPluginQueue() {
        return PluginQueue.queue;
    }

    static String root() {
        return new File(ApplicationLoader.applicationContext.getFilesDir(), "ax_plugins").getAbsolutePath();
    }

    public static void refreshVisibleSettings(String id) {
        AndroidUtilities.runOnUIThread(() -> {
            BaseFragment fragment = LaunchActivity.getSafeLastFragment();
            if (fragment instanceof AxPluginsSettingsActivity) {
                ((AxPluginsSettingsActivity) fragment).refreshVisibleSettings(id);
            }
        });
    }

    static PyObject manager() {
        if (!Python.isStarted()) {
            Python.start(new AndroidPlatform(ApplicationLoader.applicationContext));
            Python.getInstance().getModule("plugin_manager")
                    .callAttr("install_hook_state_listener", new AxPluginHooks.StateListener());
        }
        return Python.getInstance().getModule("plugin_manager");
    }

    @Keep
    public static Object[] dispatchHook(String phase, String name, String alias,
                                        int account, Object value, Object error) {
        PyObject result = Python.getInstance().getModule("plugin_manager")
                .callAttr("dispatch_hook", phase, name, alias, account, value, error);
        if (result == null) return null;
        List<PyObject> parts = result.asList();
        boolean cancelled = parts.get(0).toBoolean();
        if (!cancelled && "post".equals(phase) && value == null && error != null && parts.size() == 3) {
            return new Object[]{false, null, parts.get(2).toJava(error.getClass())};
        }
        return new Object[]{cancelled, cancelled || value == null ? null : parts.get(1).toJava(value.getClass())};
    }

    @Keep
    public static Object[] beginMethodHook(String event, Object receiver, Object[] arguments,
                                           Class<?>[] types, Class<?> resultType) {
        PyObject result = Python.getInstance().getModule("plugin_manager")
                .callAttr("begin_method_hook", event, receiver, (Object) arguments);
        if (result == null) return null;
        List<PyObject> parts = result.asList();
        if (types == null) return new Object[]{parts.get(0)};
        boolean skip = parts.get(1).toBoolean();
        if (parts.size() != types.length + 3) throw new IllegalArgumentException("Hook changed argument count");
        Object[] modified = new Object[types.length];
        for (int index = 0; index < types.length; index++) {
            modified[index] = convertHookValue(parts.get(index + 3), types[index], arguments[index]);
        }
        Object replacement = skip ? convertHookValue(parts.get(2), resultType, null) : null;
        return new Object[]{parts.get(0), skip, modified, replacement};
    }

    @Keep
    public static Object[] finishMethodHook(Object state, Object[] arguments, Object result, Class<?> type) {
        List<PyObject> parts = Python.getInstance().getModule("plugin_manager")
                .callAttr("finish_method_hook", state, (Object) arguments, result).asList();
        if (!parts.get(0).toBoolean()) return null;
        return new Object[]{convertHookValue(parts.get(1), type, result)};
    }

    private static Object convertHookValue(PyObject value, Class<?> type, Object original) {
        if (type == Void.class) return null;
        if (value == null) {
            if (type.isPrimitive() || type == Integer.class || type == Boolean.class) {
                if (original != null) return original;
                throw new IllegalArgumentException("Missing primitive hook value");
            }
            return null;
        }
        if (type == Integer.class || type == int.class) return value.toInt();
        if (type == Boolean.class || type == boolean.class) return value.toBoolean();
        if (type == float.class || type == Float.class) return value.toFloat();
        if (type == long.class || type == Long.class) return value.toLong();
        if (type == double.class || type == Double.class) return value.toDouble();
        if (type == CharSequence.class) {
            try {
                return value.toJava(CharSequence.class);
            } catch (ClassCastException ignored) {
                return value.toJava(String.class);
            }
        }
        return value.toJava(type);
    }

    public static void lifecycle(String event) {
        WORKER.execute(() -> {
            try {
                switch (event) {
                    case "RESUME":
                        if (foreground) return;
                        foreground = true;
                        if (started || hasSavedPlugins()) {
                            start();
                            manager().callAttr("dispatch_app_event", root(), "RESUME");
                        }
                        break;
                    case "PAUSE":
                        if (foreground && started) manager().callAttr("dispatch_app_event", root(), "PAUSE");
                        foreground = false;
                        break;
                    case "STOP":
                        foreground = false;
                        if (started) {
                            started = false;
                            manager().callAttr("dispatch_app_event", root(), "STOP");
                        }
                        break;
                }
            } catch (Exception | LinkageError error) {
                FileLog.e("AxGram plugins lifecycle", error);
            }
        });
    }

    static void start() {
        if (!started) {
            manager().callAttr("dispatch_app_event", root(), "START");
            started = true;
        }
    }

    private static java.util.Map<String, Object> menuContext(BaseFragment fragment, TLRPC.User user,
            TLRPC.Chat chat, MessageObject message) {
        com.exteragram.messenger.plugins.utils.MenuContextBuilder builder = com.exteragram.messenger.plugins.utils.MenuContextBuilder.from(fragment)
                .withUser(user).withChat(chat).withMessage(message);
        if (user != null) {
            TLRPC.UserFull full = fragment.getMessagesController().getUserFull(user.id);
            builder.withUserFull(full).withBotInfo(full == null ? null : full.bot_info).withDialogId(user.id);
        }
        if (chat != null) {
            builder.withChatFull(fragment.getMessagesController().getChatFull(chat.id)).withDialogId(-chat.id);
        }
        if (fragment instanceof org.telegram.ui.ChatActivity) {
            org.telegram.ui.ChatActivity screen = (org.telegram.ui.ChatActivity) fragment;
            builder.withEncryptedChat(screen.getCurrentEncryptedChat()).withDialogId(screen.getDialogId());
            if (message != null) builder.withGroupedMessage(screen.getValidGroupedMessage(message));
        }
        if (message != null) builder.withDialogId(message.getDialogId());
        return builder.build();
    }

    public static void openActions(BaseFragment fragment, TLRPC.User user, TLRPC.Chat chat,
                                   MessageObject message, String type) {
        final java.util.Map<String, Object> extra = menuContext(fragment, user, chat, message);
        WORKER.execute(() -> {
            try {
                JSONArray entries = started
                        ? new JSONArray(manager().callAttr("menu_entries", type, user, chat, message, extra).toString())
                        : new JSONArray();
                CharSequence[] titles = new CharSequence[entries.length()];
                int[] icons = new int[titles.length];
                boolean hasIcons = false;
                for (int i = 0; i < titles.length; i++) {
                    JSONObject row = entries.getJSONObject(i);
                    String sub = row.optString("subtext");
                    titles[i] = row.getString("title") + (sub.isEmpty() ? "" : "\n" + sub);
                    String name = row.optString("icon");
                    if (name.matches("[a-z][a-z0-9_]{0,127}")) {
                        try {
                            icons[i] = R.drawable.class.getField(name).getInt(null);
                            hasIcons |= icons[i] != 0;
                        } catch (ReflectiveOperationException ignored) {
                            // The installed Telegram variant may lack this drawable.
                        }
                    }
                }
                final int[] menuIcons = hasIcons ? icons : null;
                AndroidUtilities.runOnUIThread(() -> {
                    if (fragment.getParentActivity() == null || LaunchActivity.getSafeLastFragment() != fragment) return;
                    AlertDialog.Builder dialog = new AlertDialog.Builder(fragment.getParentActivity(), fragment.getResourceProvider())
                            .setTitle(LocaleController.getString(R.string.AxPluginsActions))
                            .setNegativeButton(LocaleController.getString(R.string.Close), null);
                    if (titles.length == 0) {
                        dialog.setMessage(LocaleController.getString(R.string.AxPluginsNoActions));
                    } else {
                        dialog.setItems(titles, menuIcons, (view, index) -> runContextAction(
                                fragment, user, chat, message, type, entries.optJSONObject(index), false));
                    }
                    AlertDialog actions = dialog.create();
                    fragment.showDialog(actions);
                    for (int i = 0; i < titles.length; i++) {
                        if (android.text.TextUtils.indexOf(titles[i], '\n') >= 0) actions.setItemTwoLines(i);
                    }
                    for (int i = 0; i < entries.length(); i++) {
                        JSONObject action = entries.optJSONObject(i);
                        if (action == null || !action.optBoolean("long_click")) continue;
                        actions.setItemLongClickListener(i, v -> {
                            actions.dismiss();
                            runContextAction(fragment, user, chat, message, type, action, true);
                            return true;
                        });
                    }
                });
            } catch (Exception | LinkageError error) {
                FileLog.e("AxGram profile plugin actions", error);
            }
        });
    }

    private static void runContextAction(BaseFragment fragment, TLRPC.User user, TLRPC.Chat chat,
                                         MessageObject message, String type, JSONObject action, boolean held) {
        if (action == null || fragment.getParentActivity() == null
                || LaunchActivity.getSafeLastFragment() != fragment) return;
        android.content.Context context = fragment.getParentActivity();
        int account = fragment.getCurrentAccount();
        final java.util.Map<String, Object> extra = menuContext(fragment, user, chat, message);
        WORKER.execute(() -> {
            try {
                String result = manager().callAttr("click_context_menu", action.getString("plugin"),
                        action.getString("item"), type, fragment, context, account, user, chat, message, held, extra).toString();
                if (!result.isEmpty()) {
                    AndroidUtilities.runOnUIThread(() -> {
                        if (fragment.getParentActivity() != null && LaunchActivity.getSafeLastFragment() == fragment) {
                            fragment.showDialog(new AlertDialog.Builder(fragment.getParentActivity(), fragment.getResourceProvider())
                                    .setMessage(result).setPositiveButton(LocaleController.getString(R.string.OK), null).create());
                        }
                    });
                }
            } catch (Exception | LinkageError error) {
                FileLog.e("AxGram profile plugin action", error);
            }
        });
    }

    private static boolean hasSavedPlugins() throws Exception {
        if (new File(root(), "disable-on-start").isFile()) return false;
        File state = new File(root(), "runtime.json");
        if (!state.isFile() || state.length() > 128 * 1024) return false;
        try (FileInputStream input = new FileInputStream(state);
             ByteArrayOutputStream contents = new ByteArrayOutputStream()) {
            byte[] buffer = new byte[4096];
            int count;
            while ((count = input.read(buffer)) != -1) {
                if (contents.size() + count > 128 * 1024) return false;
                contents.write(buffer, 0, count);
            }
            JSONObject config = new JSONObject(new String(contents.toByteArray(), StandardCharsets.UTF_8));
            JSONArray enabled = config.optJSONArray("enabled_plugins");
            return config.optBoolean("enabled") && !config.optBoolean("safe_mode")
                    && (config.has("loading") || (enabled != null && enabled.length() > 0));
        }
    }
}
