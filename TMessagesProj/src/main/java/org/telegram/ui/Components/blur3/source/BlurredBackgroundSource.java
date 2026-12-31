package org.telegram.ui.Components.blur3.source;

import android.graphics.Canvas;

import androidx.annotation.NonNull;

public interface BlurredBackgroundSource {
    void draw(@NonNull Canvas canvas, float left, float top, float right, float bottom);

    default long getGenerationId() {
        return 0;
    }
}
