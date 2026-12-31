package com.exteragram.messenger.utils.ui;

import android.graphics.RectF;
import android.view.View;
import androidx.annotation.Keep;
import org.telegram.ui.DialogsActivity;
import static org.telegram.messenger.AndroidUtilities.dp;

/** Shared dimensions for the bottom bar, chat list insets and glass capture. */
@Keep
public final class MainTabsUiHelper {
    private MainTabsUiHelper() {}
    public static boolean isMaterial3NavigationBar() { return false; }
    public static int getTabsViewHeightDp() { return DialogsActivity.MAIN_TABS_HEIGHT_WITH_MARGINS; }
    public static int getTabsViewHeight(int inset) { return inset + dp(getTabsViewHeightDp()); }
    public static int getTabsFabOffsetDp() { return DialogsActivity.MAIN_TABS_HEIGHT + DialogsActivity.MAIN_TABS_MARGIN; }
    public static int getBackgroundInset() { return dp(DialogsActivity.MAIN_TABS_MARGIN); }
    public static float getMaterial3MainTabIconTopDp() { return 4f; }
    public static float getMaterial3MainTabAvatarTopDp() { return 5f; }
    public static void setBlurBounds(RectF out, View view, int inset) {
        int bottom = view.getHeight() - inset - getBackgroundInset();
        out.set(0, bottom - dp(DialogsActivity.MAIN_TABS_HEIGHT) - dp(1), view.getWidth(), bottom + dp(1));
    }
}
