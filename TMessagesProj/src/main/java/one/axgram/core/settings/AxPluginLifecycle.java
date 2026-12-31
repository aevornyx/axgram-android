package one.axgram.core.settings;

import org.telegram.messenger.BuildConfig;
import org.telegram.messenger.FileLog;
import org.telegram.tgnet.TLRPC;
import org.telegram.messenger.MessageObject;
import org.telegram.ui.ActionBar.BaseFragment;

import java.lang.reflect.Method;

public final class AxPluginLifecycle {
    private static Method dispatch;

    private AxPluginLifecycle() {
    }

    public static void dispatch(String event) {
        if (!BuildConfig.AX_PLUGINS_ENABLED) return;
        try {
            if (dispatch == null) {
                dispatch = Class.forName("one.axgram.core.settings.AxPluginRuntime")
                        .getMethod("lifecycle", String.class);
            }
            dispatch.invoke(null, event);
        } catch (ReflectiveOperationException | LinkageError error) {
            FileLog.e("AxGram plugins lifecycle", error);
        }
    }

    public static void openProfileActions(BaseFragment fragment, TLRPC.User user, TLRPC.Chat chat) {
        openActions(fragment, user, chat, null, "profile_action_menu");
    }

    public static void openActions(BaseFragment fragment, TLRPC.User user, TLRPC.Chat chat,
                                   MessageObject message, String type) {
        if (!BuildConfig.AX_PLUGINS_ENABLED) return;
        try {
            Class.forName("one.axgram.core.settings.AxPluginRuntime")
                    .getMethod("openActions", BaseFragment.class, TLRPC.User.class, TLRPC.Chat.class,
                            MessageObject.class, String.class)
                    .invoke(null, fragment, user, chat, message, type);
        } catch (ReflectiveOperationException | LinkageError error) {
            FileLog.e("AxGram profile plugin actions", error);
        }
    }
}
