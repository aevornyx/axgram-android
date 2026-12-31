package one.axgram.core.settings;

import androidx.annotation.Keep;

import org.telegram.messenger.BuildConfig;
import org.telegram.messenger.FileLog;

import java.lang.reflect.Method;
import java.util.Arrays;
import java.util.Collections;
import java.util.HashSet;
import java.util.Set;

public final class AxPluginHooks {
    private static final ThreadLocal<Boolean> inHook = new ThreadLocal<>();
    private static volatile boolean enabled;
    private static volatile Set<String> methodEvents = Collections.emptySet();

    private AxPluginHooks() {
    }

    @Keep
    public static final class StateListener {
        @Keep
        public void setEnabled(boolean value) {
            enabled = value;
        }

        @Keep
        public void setMenus(String names) {
            menus = names.isEmpty() ? Collections.emptySet() : new HashSet<>(Arrays.asList(names.split(",")));
        }

        @Keep
        public void setMethodEvents(String events) {
            methodEvents = events.isEmpty() ? Collections.emptySet() : new HashSet<>(Arrays.asList(events.split(",")));
        }
    }

    private static final class UiBridge {
        private static final Method begin = find("beginMethodHook", String.class, Object.class,
                Object[].class, Class[].class, Class.class);
        private static final Method finish = find("finishMethodHook", Object.class,
                Object[].class, Object.class, Class.class);

        private static Method find(String name, Class<?>... arguments) {
            try {
                return Class.forName("one.axgram.core.settings.AxPluginRuntime")
                        .getMethod(name, arguments);
            } catch (ReflectiveOperationException | LinkageError error) {
                FileLog.e("AxGram UI hook bridge", error);
                return null;
            }
        }
    }

    public static <T> void runUiHook(String event, Object receiver, Class<T> argumentType,
                                     T original, java.util.function.Consumer<T> operation) {
        if (!hasMethodHooks(event)) {
            operation.accept(original);
            return;
        }
        runMethodHook(event, receiver, Void.class, new Class<?>[]{argumentType}, new Object[]{original}, args -> {
            operation.accept(argumentType.cast(args[0]));
            return null;
        });
    }

    private static volatile Set<String> menus = Collections.emptySet();

    public static boolean hasMenu(String type) {
        return BuildConfig.AX_PLUGINS_ENABLED && menus.contains(type);
    }

    // Only expose public navigation paths. Never forward extras, query parameters,
    // login URLs, proxy credentials, or the real Activity/Intent to link callbacks.
    public static boolean consumesPublicLink(android.net.Uri uri, boolean external) {
        String event = external ? "publicTgIntent" : "publicTgUrl";
        if (!hasMethodHooks(event) || uri == null || !"tg".equalsIgnoreCase(uri.getScheme())) return false;
        String host = uri.getHost();
        if (!("ayu".equalsIgnoreCase(host) || "axgram".equalsIgnoreCase(host)
                || "settings".equalsIgnoreCase(host))) return false;
        String path = uri.getPath();
        if (path == null) path = "";
        if (!path.matches("[A-Za-z0-9_/-]{0,128}")) return false;
        android.net.Uri link = new android.net.Uri.Builder().scheme("tg").authority(host)
                .path(path).build();
        android.content.Intent copy = new android.content.Intent(android.content.Intent.ACTION_VIEW, link);
        return Boolean.TRUE.equals(runMethodHook(event, null, Boolean.class,
                new Class<?>[]{android.content.Intent.class}, new Object[]{copy}, args -> false));
    }

    public static boolean hasMethodHooks() {
        return BuildConfig.AX_PLUGINS_ENABLED && !methodEvents.isEmpty() && !Boolean.TRUE.equals(inHook.get());
    }

    public static boolean hasMethodHooks(String event) {
        return hasMethodHooks() && methodEvents.contains(event);
    }

    public static boolean hasConstructorHook(String event) {
        return hasMethodHooks(event);
    }

    public static void constructorFinished(String event, Object receiver, Object... arguments) {
        if (!hasMethodHooks(event) || UiBridge.begin == null || UiBridge.finish == null) return;
        Object[] begin = callMethodHook(UiBridge.begin, event, receiver, arguments, null, Void.class);
        if (begin != null) callMethodHook(UiBridge.finish, begin[0], arguments, null, Void.class);
    }

    public static <T> T runMethodHook(String event, Object receiver, Class<T> resultType,
                                     Class<?>[] types, Object[] arguments,
                                     java.util.function.Function<Object[], T> operation) {
        if (!hasMethodHooks(event) || UiBridge.begin == null || UiBridge.finish == null) {
            return operation.apply(arguments);
        }
        Object[] begin = callMethodHook(UiBridge.begin, event, receiver, arguments, types, resultType);
        if (begin == null) return operation.apply(arguments);
        Object[] effective = (Object[]) begin[2];
        T result = Boolean.TRUE.equals(begin[1])
                ? resultType.cast(begin[3]) : operation.apply(effective);
        Object[] finish = callMethodHook(UiBridge.finish, begin[0], effective, result, resultType);
        return finish == null ? result : resultType.cast(finish[0]);
    }

    private static Object[] callMethodHook(Method method, Object... arguments) {
        inHook.set(true);
        try {
            return (Object[]) method.invoke(null, arguments);
        } catch (ReflectiveOperationException | RuntimeException | LinkageError error) {
            FileLog.e("AxGram method hook failed", error);
            return null;
        } finally {
            inHook.remove();
        }
    }

    private static final class Bridge {
        private static final Method method = find();

        private static Method find() {
            try {
                return Class.forName("one.axgram.core.settings.AxPluginRuntime")
                        .getMethod("dispatchHook", String.class, String.class, String.class,
                                int.class, Object.class, Object.class);
            } catch (ReflectiveOperationException | LinkageError error) {
                FileLog.e("AxGram plugin hook bridge", error);
                return null;
            }
        }
    }

    public static <T> T apply(String phase, int account, Object namedObject, T value, Object error) {
        return applyInternal(phase, account, namedObject, value, error, null);
    }

    public static <E> E applyPostError(int account, Object request, E error) {
        if (error == null || !BuildConfig.AX_PLUGINS_ENABLED || !enabled) return error;
        Object[] output = {error};
        applyInternal("post", account, request, null, error, output);
        @SuppressWarnings("unchecked")
        E result = (E) output[0];
        return result;
    }

    private static <T> T applyInternal(String phase, int account, Object namedObject, T value, Object error, Object[] output) {
        if (!BuildConfig.AX_PLUGINS_ENABLED || !enabled || Boolean.TRUE.equals(inHook.get())
                || namedObject == null || Bridge.method == null) {
            return value;
        }
        Class<?> type = namedObject.getClass();
        String name = type.getSimpleName();
        Class<?> owner = type.getEnclosingClass();
        String alias = owner != null && owner.getSimpleName().startsWith("TL_") && !name.startsWith("TL_")
                ? owner.getSimpleName() + "_" + name : "";
        if (isSensitive(name) || isSensitive(alias)) {
            return value;
        }
        return dispatchChecked(phase, account, name, alias, value, error, output);
    }

    // The upstream post API receives only the request name. Keep the same
    // sensitive-event exclusions for both this name and the response class.
    public static <T> T applyNamedPost(int account, String name, T response, Object error, Object[] output) {
        if (!BuildConfig.AX_PLUGINS_ENABLED || !enabled || Boolean.TRUE.equals(inHook.get())
                || Bridge.method == null || name == null || name.isEmpty() || isSensitive(name)
                || (response != null && isSensitive(response.getClass().getSimpleName()))) {
            return response;
        }
        return dispatchChecked("post", account, name, "", response, error, output);
    }

    private static <T> T dispatchChecked(String phase, int account, String name, String alias,
                                         T value, Object error, Object[] output) {
        inHook.set(true);
        try {
            Object[] result = (Object[]) Bridge.method.invoke(null, phase, name, alias, account, value, error);
            if (result == null) return value;
            if (Boolean.TRUE.equals(result[0])) return null;
            if (output != null && output.length > 0 && result.length == 3 && error != null && error.getClass().isInstance(result[2])) {
                output[0] = result[2];
            }
            if (value != null && value.getClass().isInstance(result[1])) {
                @SuppressWarnings("unchecked")
                T replacement = (T) result[1];
                return replacement;
            }
        } catch (ReflectiveOperationException | RuntimeException | LinkageError exception) {
            FileLog.e("AxGram plugin hook failed: " + phase, exception);
        } finally {
            inHook.remove();
        }
        return value;
    }

    private static boolean isSensitive(String name) {
        return name.startsWith("TL_auth_") || name.startsWith("TL_account_")
                && !name.equals("TL_account_updateStatus")
                || name.startsWith("TL_payments_")
                || name.startsWith("TL_updateNewAuthorization")
                || name.startsWith("TL_updateLoginToken")
                || name.startsWith("TL_updateServiceNotification");
    }
}
