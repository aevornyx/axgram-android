package com.exteragram.messenger.plugins.ui;

import android.content.Context;
import android.view.View;
import androidx.annotation.Keep;
import one.axgram.core.settings.AxPluginsSettingsActivity;

@Keep
public final class PluginSettingsActivity extends AxPluginsSettingsActivity {
    private final String pluginId;
    private final String pluginTitle;
    private boolean settingsOpened;

    public PluginSettingsActivity(String pluginId, String pluginTitle) {
        this.pluginId = pluginId;
        this.pluginTitle = pluginTitle;
    }

    @Override
    public View createView(Context context) {
        View view = super.createView(context);
        if (!settingsOpened) {
            settingsOpened = true;
            openSettings(pluginId, pluginTitle);
        }
        return view;
    }
}
