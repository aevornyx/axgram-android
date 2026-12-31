package com.exteragram.messenger.icons;

import android.content.res.Resources;
import android.graphics.drawable.Drawable;

@androidx.annotation.Keep
public class ExteraResources extends Resources {
    public ExteraResources(Resources base) {
        super(base.getAssets(), base.getDisplayMetrics(), base.getConfiguration());
    }

    public Drawable getOriginalDrawable(int id) {
        return super.getDrawable(id, null);
    }
}
