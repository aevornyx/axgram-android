package one.axgram.core;

import androidx.test.runner.AndroidJUnitRunner;

public class AxArchiveLiveRunner extends AndroidJUnitRunner {
    @Override public void onStart() {
        if (!"one.axgram.android.stage1".equals(getTargetContext().getPackageName())
                || !"YES".equals(androidx.test.platform.app.InstrumentationRegistry.getArguments().getString("confirmArchiveCopiesToSaved"))) {
            throw new IllegalStateException("Live archive test needs explicit authorization and isolated package");
        }
        super.onStart();
    }
}
