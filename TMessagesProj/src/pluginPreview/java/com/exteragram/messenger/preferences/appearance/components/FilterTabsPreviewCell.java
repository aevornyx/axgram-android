package com.exteragram.messenger.preferences.appearance.components;

import android.content.Context;
import android.os.Looper;
import android.widget.FrameLayout;
import androidx.annotation.Keep;

@Keep
public final class FilterTabsPreviewCell extends FrameLayout {
    private one.axgram.core.settings.FilterTabsPreviewCell preview;

    public FilterTabsPreviewCell(Context context) {
        super(context);
        if (Looper.myLooper() == Looper.getMainLooper()) ensurePreview();
    }

    private void ensurePreview() {
        if (preview != null) return;
        preview = new one.axgram.core.settings.FilterTabsPreviewCell(getContext());
        addView(preview, new LayoutParams(LayoutParams.MATCH_PARENT, LayoutParams.WRAP_CONTENT));
    }

    @Override protected void onAttachedToWindow() {
        super.onAttachedToWindow();
        ensurePreview();
    }

    public void updateTabs(boolean animated) {
        if (Looper.myLooper() != Looper.getMainLooper()) { post(() -> updateTabs(animated)); return; }
        ensurePreview();
        preview.updateTabs(animated);
    }
    public void updateColors() {
        if (Looper.myLooper() != Looper.getMainLooper()) { post(this::updateColors); return; }
        ensurePreview();
        preview.updateColors();
    }
}
