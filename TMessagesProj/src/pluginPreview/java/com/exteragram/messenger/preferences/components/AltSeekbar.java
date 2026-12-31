package com.exteragram.messenger.preferences.components;

import android.content.Context;
import android.widget.*;
import androidx.annotation.Keep;
import org.telegram.messenger.AndroidUtilities;
import org.telegram.ui.ActionBar.Theme;

@Keep
public final class AltSeekbar extends LinearLayout {
    @Keep public interface OnDrag { void run(int value); }
    private final SeekBar slider;
    private final int minimum;
    private final int maximum;

    public AltSeekbar(Context context, OnDrag callback, int min, int max,
                      String title, String start, String end) {
        super(context);
        if (max <= min || (long)max - min > Integer.MAX_VALUE) {
            throw new IllegalArgumentException("Invalid slider range");
        }
        minimum = min;
        maximum = max;
        setOrientation(VERTICAL);
        int margin = AndroidUtilities.dp(12);
        setPadding(margin, margin, margin, margin);
        TextView caption = label(title);
        addView(caption);
        slider = new SeekBar(context);
        slider.setMax(max - min);
        slider.setContentDescription(title);
        slider.setOnSeekBarChangeListener(new SeekBar.OnSeekBarChangeListener() {
            public void onStartTrackingTouch(SeekBar bar) {}
            public void onStopTrackingTouch(SeekBar bar) {}
            public void onProgressChanged(SeekBar bar, int value, boolean fromUser) {
                caption.setText(title + "  " + (minimum + value));
                if (fromUser && callback != null) {
                    try { callback.run(minimum + value); }
                    catch (RuntimeException error) { org.telegram.messenger.FileLog.e(error); }
                }
            }
        });
        addView(slider, new LayoutParams(-1, AndroidUtilities.dp(48)));
        LinearLayout limits = new LinearLayout(context);
        limits.addView(label(start), new LayoutParams(0, -2, 1));
        limits.addView(label(end));
        addView(limits);
    }

    private TextView label(String text) {
        TextView label = new TextView(getContext());
        label.setTextColor(Theme.getColor(Theme.key_dialogTextBlack));
        label.setText(text);
        return label;
    }

    public void setProgress(float value) {
        if (!Float.isNaN(value)) setProgress(Math.round(value));
    }

    public void setProgress(int value) {
        slider.setProgress(Math.min(maximum, Math.max(minimum, value)) - minimum);
    }

    public int getProgress() { return minimum + slider.getProgress(); }
}
