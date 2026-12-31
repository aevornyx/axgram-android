package one.axgram.hooks;

import android.util.Log;
import com.chaquo.python.PyObject;
import de.robv.android.xposed.XC_MethodHook;
import de.robv.android.xposed.XposedBridge;
import java.lang.reflect.*;

public final class AxMethodBridge extends XC_MethodHook {
    private static final java.util.WeakHashMap<MethodHookParam, java.util.Map<String,Object>> EXTRA = new java.util.WeakHashMap<>();
    public static synchronized java.util.Map<String,Object> extras(MethodHookParam param) {
        return EXTRA.computeIfAbsent(param, k -> new java.util.HashMap<>());
    }

    private volatile PyObject listener;
    private Unhook registration;
    private final Class<?>[] types;
    private final Class<?> resultType;

    public static boolean supports(Member member) {
        if (!(member instanceof Method || member instanceof Constructor)
                || Modifier.isAbstract(member.getModifiers())) return false;
        String owner = member.getDeclaringClass().getName();
        return owner.startsWith("org.telegram.ui.") || owner.startsWith("one.axgram.ui.");
    }

    public static AxMethodBridge register(Member member, int priority, PyObject listener) {
        if (!supports(member)) throw new IllegalArgumentException("Expected an AxGram UI method");
        return new AxMethodBridge(member, priority, listener);
    }

    private AxMethodBridge(Member member, int priority, PyObject listener) {
        super(priority);
        types = member instanceof Method ? ((Method)member).getParameterTypes()
                : ((Constructor<?>)member).getParameterTypes();
        resultType = member instanceof Method ? ((Method)member).getReturnType() : void.class;
        this.listener = listener;
        registration = XposedBridge.hookMethod(member, this);
        if (registration == null) throw new IllegalStateException("Hook registration failed");
    }

    public synchronized void detach() {
        listener = null;
        if (registration != null) {
            registration.unhook();
            registration = null;
        }
    }

    private static Object checked(Object value, Class<?> type) {
        if (!type.isPrimitive()) return type.cast(value);
        if (type == void.class && value == null) return null;
        if (type == boolean.class && value instanceof Boolean) return value;
        if (type == char.class && value instanceof Character) return value;
        if (value instanceof Number) {
            Number n = (Number)value;
            if (type == float.class) return n.floatValue();
            if (type == double.class) return n.doubleValue();
            if (type == long.class) return n.longValue();
            if (type == int.class) return n.intValue();
            if (type == short.class) return n.shortValue();
            if (type == byte.class) return n.byteValue();
        }
        throw new IllegalArgumentException("Invalid value for " + type);
    }

    public void commit(MethodHookParam param, Object[] args, boolean override, Object result) {
        if (listener == null) return;
        if (args != null) {
            if (args.length != types.length) throw new IllegalArgumentException("Argument count");
            for (int i = 0; i < args.length; i++) args[i] = checked(args[i], types[i]);
        }
        if (override) result = checked(result, resultType);
        if (args != null) System.arraycopy(args, 0, param.args, 0, args.length);
        if (override) param.setResult(result);
    }

    private void fire(MethodHookParam param, boolean after) {
        PyObject ref = listener;
        if (ref == null) return;
        try {
            ref.call(this, param, after);
        } catch (RuntimeException e) {
            Log.e("AxMethodBridge", "UI callback failed", e);
        }
    }

    @Override public void beforeHookedMethod(MethodHookParam p) { fire(p, false); }
    @Override public void afterHookedMethod(MethodHookParam p) { fire(p, true); }
}
