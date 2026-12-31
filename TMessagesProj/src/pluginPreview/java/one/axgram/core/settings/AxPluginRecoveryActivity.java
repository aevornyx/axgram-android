package one.axgram.core.settings;

import android.app.Activity;
import android.app.ActivityManager;
import android.app.AlertDialog;
import android.os.Bundle;
import android.os.Process;
import java.io.File;
import java.io.IOException;
import java.util.List;
import java.util.Locale;

/** Runs without the messenger, Python, or any plugin UI thread. */
public final class AxPluginRecoveryActivity extends Activity {
    @Override protected void onCreate(Bundle saved) {
        super.onCreate(saved);
        boolean ru = "ru".equals(Locale.getDefault().getLanguage());
        setFinishOnTouchOutside(false);
        new AlertDialog.Builder(this)
                .setTitle(ru ? "Отключить все плагины?" : "Disable all plugins?")
                .setMessage(ru ? "AxGram закроется. Несохранённые изменения могут пропасть. Аккаунты, чаты, файлы плагинов и их настройки останутся."
                        : "AxGram will close. Unsaved changes may be lost. Accounts, chats, plugin files and settings will be kept.")
                .setNegativeButton(android.R.string.cancel, (d, w) -> finish())
                .setOnCancelListener(d -> finish())
                .setPositiveButton(ru ? "Отключить" : "Disable", (d, w) -> recover(ru))
                .show().getButton(AlertDialog.BUTTON_POSITIVE).setFilterTouchesWhenObscured(true);
    }

    private void recover(boolean ru) {
        String message;
        try {
            File dir = new File(getFilesDir(), "ax_plugins");
            if (!dir.mkdirs() && !dir.isDirectory()) throw new IOException();
            File flag = new File(dir, "disable-on-start");
            if (!flag.createNewFile() && !flag.isFile()) throw new IOException();
            ActivityManager am = (ActivityManager) getSystemService(ACTIVITY_SERVICE);
            List<ActivityManager.RunningAppProcessInfo> running = am.getRunningAppProcesses();
            if (running != null) {
                for (ActivityManager.RunningAppProcessInfo p : running) {
                    if (p.uid == Process.myUid() && p.pid != Process.myPid()
                            && getPackageName().equals(p.processName)) {
                        Process.killProcess(p.pid);
                    }
                }
            }
            message = ru ? "При следующем запуске плагины будут отключены. Открой AxGram обычным значком. Если экран по-прежнему завис, останови AxGram через настройки Android и запусти снова."
                    : "Plugins will be disabled on next start. Open AxGram as usual. If still frozen, force stop AxGram in Android settings and reopen it.";
        } catch (IOException | SecurityException error) {
            message = ru ? "Не удалось завершить восстановление. Проверь свободное место и повтори попытку."
                    : "Recovery failed. Check free space and retry.";
        }
        new AlertDialog.Builder(this).setTitle("AxGram · SOS").setMessage(message)
                .setPositiveButton(android.R.string.ok, (d, w) -> finish())
                .setOnCancelListener(d -> finish()).show();
    }
}
