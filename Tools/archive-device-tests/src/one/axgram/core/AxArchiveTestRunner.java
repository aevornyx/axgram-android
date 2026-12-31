package one.axgram.core;

import android.app.Application;
import android.content.Context;
import android.os.Handler;
import android.os.Looper;

import androidx.test.runner.AndroidJUnitRunner;

import org.telegram.messenger.ApplicationLoader;
import org.telegram.messenger.UserConfig;

public class AxArchiveTestRunner extends AndroidJUnitRunner {
    static void requireEmptyProfile(Context context) {
        if (!"one.axgram.android.stage1".equals(context.getPackageName())) {
            throw new IllegalStateException("Archive tests require the isolated package");
        }
        for (int account = 0; account < UserConfig.MAX_ACCOUNT_COUNT; account++) {
            String name = account == 0 ? "userconfing" : "userconfig" + account;
            if (context.getSharedPreferences(name, Context.MODE_PRIVATE).contains("user")) {
                throw new IllegalStateException("Archive tests refuse to clear a signed-in profile");
            }
        }
    }

    @Override
    public Application newApplication(ClassLoader loader, String name, Context context)
            throws InstantiationException, IllegalAccessException, ClassNotFoundException {
        return super.newApplication(loader, ArchiveApplication.class.getName(), context);
    }

    public static class ArchiveApplication extends ApplicationLoader {
        @Override
        public void onCreate() {
            requireEmptyProfile(this);
            applicationContext = this;
            applicationLoaderInstance = this;
            applicationHandler = new Handler(Looper.getMainLooper());
        }

        @Override
        public boolean isAndroidTestEnv() {
            return false;
        }
    }
}
