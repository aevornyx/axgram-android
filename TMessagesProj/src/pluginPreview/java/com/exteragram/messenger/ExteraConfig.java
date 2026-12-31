package com.exteragram.messenger;

import androidx.annotation.Keep;

@Keep
public final class ExteraConfig {
    private ExteraConfig() {}

    public static int getAvatarCorners(int size) {
        return Math.max(0, size / 2);
    }
}
