package one.axgram.core;

import androidx.test.runner.AndroidJUnitRunner;

public class AxFolderMotionRunner extends AndroidJUnitRunner {
    @Override public void onStart() {
        if (!"one.axgram.android.stage1".equals(getTargetContext().getPackageName())) {
            throw new IllegalStateException("Isolated test package required");
        }
        super.onStart();
    }
}
