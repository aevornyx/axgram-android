package one.axgram.core;

import android.app.Activity;
import android.os.SystemClock;
import android.view.ViewGroup;
import android.view.View;
import android.view.MotionEvent;
import android.widget.FrameLayout;
import androidx.test.ext.junit.runners.AndroidJUnit4;
import androidx.test.platform.app.InstrumentationRegistry;
import org.junit.Test;
import org.junit.runner.RunWith;
import org.telegram.messenger.AndroidUtilities;
import org.telegram.messenger.ApplicationLoader;
import org.telegram.ui.Components.FilterTabsView;
import java.util.ArrayList;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.TimeUnit;
import static org.junit.Assert.*;

@RunWith(AndroidJUnit4.class)
public class AxFolderMotionTest {
    @Test public void realFolderSwipeFollowsFingerAndSettles() throws Exception {
        var instrumentation = InstrumentationRegistry.getInstrumentation();
        instrumentation.runOnMainSync(ApplicationLoader::postInitApplication);
        Activity activity = instrumentation.startActivitySync(instrumentation.getTargetContext()
                .getPackageManager().getLaunchIntentForPackage("one.axgram.android.stage1"));
        instrumentation.waitForIdleSync();
        for (int i = 0; i < 3; i++) {
            boolean[] ready = new boolean[1];
            instrumentation.runOnMainSync(() -> ready[0] = org.telegram.ui.LaunchActivity.getLastFragmentIncludeMainTabs()
                    instanceof org.telegram.ui.DialogsActivity);
            if (ready[0]) break;
            instrumentation.runOnMainSync(activity::onBackPressed);
            SystemClock.sleep(350);
        }
        org.telegram.ui.DialogsActivity[] dialogs = new org.telegram.ui.DialogsActivity[1];
        FilterTabsView[] tabs = new FilterTabsView[1];
        View[] root = new View[1];
        instrumentation.runOnMainSync(() -> {
            var fragment = org.telegram.ui.LaunchActivity.getLastFragmentIncludeMainTabs();
            assertTrue("Dialogs screen required", fragment instanceof org.telegram.ui.DialogsActivity);
            dialogs[0] = (org.telegram.ui.DialogsActivity) fragment;
            root[0] = fragment.getFragmentView();
            try {
                var field = org.telegram.ui.DialogsActivity.class.getDeclaredField("filterTabsView");
                field.setAccessible(true);
                tabs[0] = (FilterTabsView) field.get(dialogs[0]);
            } catch (ReflectiveOperationException e) { throw new AssertionError(e); }
        });
        var controller = org.telegram.messenger.MessagesController.getInstance(dialogs[0].getCurrentAccount());
        ArrayList<org.telegram.messenger.MessagesController.DialogFilter> fixtures = new ArrayList<>();
        instrumentation.runOnMainSync(() -> {
            if (tabs[0] == null || tabs[0].getVisibility() != View.VISIBLE) {
                for (int i = 0; i < 2; i++) {
                    var filter = new org.telegram.messenger.MessagesController.DialogFilter();
                    filter.id = 900001 + i;
                    filter.name = "Motion fixture " + i;
                    filter.flags = org.telegram.messenger.MessagesController.DIALOG_FILTER_FLAG_ALL_CHATS;
                    fixtures.add(filter);
                    controller.getDialogFilters().add(filter);
                }
                refresh(dialogs[0]);
            }
        });
        try {
        instrumentation.runOnMainSync(() -> tabs[0].selectFirstTab());
        SystemClock.sleep(450);
        int[] initial = new int[1];
        instrumentation.runOnMainSync(() -> initial[0] = tabs[0].getCurrentTabId());
        for (int pass = 0; pass < 4; pass++) {
            boolean forward = pass % 2 == 0;
            int[] target = new int[1];
            instrumentation.runOnMainSync(() -> target[0] = tabs[0].getNextPageId(forward));
            assertTrue("Adjacent folder required", target[0] >= 0);
            float width = root[0].getWidth();
            float x = width * (forward ? 0.85f : 0.15f);
            float to = width * (forward ? 0.15f : 0.85f);
            float y = root[0].getHeight() * 0.55f;
            long down = SystemClock.uptimeMillis();
            inject(root[0], down, MotionEvent.ACTION_DOWN, x, y);
            for (int step = 1; step <= 18; step++) {
                SystemClock.sleep(16);
                inject(root[0], down, MotionEvent.ACTION_MOVE, x + (to - x) * step / 18f, y);
                if (step == 12) {
                    instrumentation.runOnMainSync(() -> {
                        try {
                            var field = org.telegram.ui.DialogsActivity.class.getDeclaredField("viewPages");
                            field.setAccessible(true);
                            View[] pages = (View[]) field.get(dialogs[0]);
                            assertTrue("Page must move before release", Math.abs(pages[0].getTranslationX()) > width * 0.2f);
                        } catch (ReflectiveOperationException e) { throw new AssertionError(e); }
                    });
                }
            }
            inject(root[0], down, MotionEvent.ACTION_UP, to, y);
            SystemClock.sleep(650);
            instrumentation.runOnMainSync(() -> assertEquals(target[0], tabs[0].getCurrentTabId()));
        }
        instrumentation.runOnMainSync(() -> assertEquals(initial[0], tabs[0].getCurrentTabId()));
        trace(root[0], new float[]{0.85f, 0.60f}, false);
        instrumentation.runOnMainSync(() -> assertEquals(initial[0], tabs[0].getCurrentTabId()));
        trace(root[0], new float[]{0.85f, 0.45f, 0.90f}, false);
        instrumentation.runOnMainSync(() -> assertEquals(initial[0], tabs[0].getCurrentTabId()));
        trace(root[0], new float[]{0.15f, 0.85f}, true);
        instrumentation.runOnMainSync(() -> assertEquals(initial[0], tabs[0].getCurrentTabId()));
        android.util.Log.i("AxGramFolders", "Four swipes, cancellation, direction reversal and first-folder edge passed");
        } finally {
            instrumentation.runOnMainSync(() -> {
                if (!fixtures.isEmpty()) {
                    controller.getDialogFilters().removeAll(fixtures);
                    for (int i = 0; i < 2; i++) {
                        if (fixtures.contains(controller.selectedDialogFilter[i])) controller.selectedDialogFilter[i] = null;
                    }
                    controller.sortDialogs(null);
                    refresh(dialogs[0]);
                }
            });
        }
    }

    private void refresh(org.telegram.ui.DialogsActivity dialogs) {
        try {
            var method = org.telegram.ui.DialogsActivity.class.getDeclaredMethod("updateFilterTabs", boolean.class, boolean.class);
            method.setAccessible(true);
            method.invoke(dialogs, true, false);
        } catch (ReflectiveOperationException e) { throw new AssertionError(e); }
    }

    private void inject(View root, long down, int action, float x, float y) {
        InstrumentationRegistry.getInstrumentation().runOnMainSync(() -> {
            MotionEvent event = MotionEvent.obtain(down, SystemClock.uptimeMillis(), action, x, y, 0);
            root.dispatchTouchEvent(event);
            event.recycle();
        });
    }

    private void trace(View root, float[] path, boolean cancel) {
        long down = SystemClock.uptimeMillis();
        float width = root.getWidth(), y = root.getHeight() * 0.55f;
        inject(root, down, MotionEvent.ACTION_DOWN, path[0] * width, y);
        for (int part = 1; part < path.length; part++) {
            for (int step = 1; step <= 12; step++) {
                SystemClock.sleep(16);
                float x = path[part - 1] + (path[part] - path[part - 1]) * step / 12f;
                inject(root, down, MotionEvent.ACTION_MOVE, x * width, y);
            }
        }
        SystemClock.sleep(150);
        inject(root, down, cancel ? MotionEvent.ACTION_CANCEL : MotionEvent.ACTION_UP, path[path.length - 1] * width, y);
        SystemClock.sleep(650);
    }

    @Test public void tabTransitionSpansDisplayFramesAndStopsCleanly() throws Exception {
        var instrumentation = InstrumentationRegistry.getInstrumentation();
        instrumentation.runOnMainSync(ApplicationLoader::postInitApplication);
        var launch = instrumentation.getTargetContext().getPackageManager()
                .getLaunchIntentForPackage("one.axgram.android.stage1");
        assertNotNull(launch);
        Activity activity = instrumentation.startActivitySync(launch);
        instrumentation.waitForIdleSync();
        FilterTabsView[] tabs = new FilterTabsView[1];
        ViewGroup[] parent = new ViewGroup[1];
        ArrayList<Long> times = new ArrayList<>();
        ArrayList<Float> progress = new ArrayList<>();
        CountDownLatch complete = new CountDownLatch(1);
        long[] started = new long[1];
        instrumentation.runOnMainSync(() -> {
            parent[0] = activity.findViewById(android.R.id.content);
            tabs[0] = new FilterTabsView(activity, null);
            tabs[0].setDelegate(new FilterTabsView.FilterTabsViewDelegate() {
                public void onPageSelected(FilterTabsView.Tab tab, boolean forward) { }
                public void onPageScrolled(float value) {
                    times.add(SystemClock.uptimeMillis() - started[0]);
                    progress.add(value);
                    if (value == 1f) complete.countDown();
                }
                public void onSamePageSelected() { }
                public int getTabCounter(int id) { return 0; }
                public boolean didSelectTab(FilterTabsView.TabView view, boolean selected) { return false; }
                public boolean isTabMenuVisible() { return false; }
                public void onDeletePressed(int id) { }
                public void onPageReorder(int from, int to) { }
                public boolean canPerformActions() { return true; }
            });
            tabs[0].addTab(0, 0, "Motion A", null, null, false, true, false);
            tabs[0].addTab(1, 1, "Motion B", null, null, false, false, false);
            FrameLayout.LayoutParams layout = new FrameLayout.LayoutParams(-1, AndroidUtilities.dp(48));
            layout.topMargin = AndroidUtilities.dp(160);
            parent[0].addView(tabs[0], layout);
        });
        try {
            instrumentation.waitForIdleSync();
            instrumentation.runOnMainSync(() -> {
                started[0] = SystemClock.uptimeMillis();
                tabs[0].selectLastTab();
            });
            assertTrue("Transition timeout", complete.await(3, TimeUnit.SECONDS));
            instrumentation.waitForIdleSync();
            instrumentation.runOnMainSync(() -> {
                long duration = times.get(times.size() - 1);
                android.util.Log.i("AxGramFolders", "durationMs=" + duration + " samples=" + times.size() + " times=" + times);
                assertTrue("Transition collapsed into one frame: " + times, duration >= 250);
                assertTrue("Transition too slow: " + duration, duration < 1200);
                assertTrue("Too few frames: " + times, times.size() >= 8);
                int endings = 0;
                for (int i = 0; i < progress.size(); i++) {
                    assertTrue(progress.get(i) >= 0 && progress.get(i) <= 1);
                    if (i > 0) assertTrue(progress.get(i) >= progress.get(i - 1));
                    if (progress.get(i) == 1) endings++;
                }
                assertEquals("Duplicate completion", 1, endings);
                assertFalse(tabs[0].isAnimatingIndicator());
                assertTrue(tabs[0].isEnabled());
                tabs[0].selectFirstTab();
                tabs[0].stopAnimatingIndicator();
            });
            int[] stopped = new int[1];
            instrumentation.runOnMainSync(() -> stopped[0] = progress.size());
            SystemClock.sleep(100);
            instrumentation.runOnMainSync(() -> assertEquals(stopped[0], progress.size()));
        } finally {
            instrumentation.runOnMainSync(() -> {
                tabs[0].stopAnimatingIndicator();
                parent[0].removeView(tabs[0]);
            });
        }
    }
}
