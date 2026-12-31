package one.axgram.core.appearance;

import android.app.Application;
import org.junit.Test;
import org.junit.runner.RunWith;
import org.robolectric.RobolectricTestRunner;
import org.robolectric.RuntimeEnvironment;
import org.robolectric.annotation.Config;
import org.telegram.messenger.ApplicationLoader;
import org.telegram.ui.ActionBar.Theme;

import java.lang.reflect.Method;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertNotNull;
import static org.junit.Assert.assertNotSame;

@RunWith(RobolectricTestRunner.class)
@Config(application = Application.class, sdk = 35, shadows = {
        AxAppearanceThemeUpdateTest.PreferencesOnlyController.class,
        AxAppearanceThemeUpdateTest.LocalStrings.class})
public class AxGlassWallpaperPersistenceTest {
    @Test
    public void customWallpaperIsRestoredWhenGlassThemeIsRegisteredAgain() throws Exception {
        ApplicationLoader.applicationContext = RuntimeEnvironment.getApplication();
        Method register = Theme.class.getDeclaredMethod(
                "registerAxGlassTheme", String.class, String.class, boolean.class);
        register.setAccessible(true);

        for (boolean dark : new boolean[] {false, true}) {
            String name = dark ? "Wallpaper test dark" : "Wallpaper test light";
            String asset = dark ? "axgram_glass_dark.attheme" : "axgram_glass_light.attheme";
            register.invoke(null, name, asset, dark);
            Theme.ThemeInfo original = Theme.getTheme(name);

            Theme.OverrideWallpaperInfo wallpaper = new Theme.OverrideWallpaperInfo();
            wallpaper.fileName = "custom-wallpaper.jpg";
            wallpaper.originalFileName = "original-wallpaper.jpg";
            wallpaper.slug = "";
            wallpaper.isBlurred = true;
            original.setOverrideWallpaper(wallpaper);

            register.invoke(null, name, asset, dark);
            Theme.ThemeInfo restored = Theme.getTheme(name);
            assertNotSame(original, restored);
            assertNotNull(name, restored.overrideWallpaper);
            assertEquals(wallpaper.fileName, restored.overrideWallpaper.fileName);
            assertEquals(wallpaper.originalFileName, restored.overrideWallpaper.originalFileName);
            assertEquals(wallpaper.isBlurred, restored.overrideWallpaper.isBlurred);
        }
    }
}
