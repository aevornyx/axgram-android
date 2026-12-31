package one.axgram.core.cc

import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.junit.Assert.assertEquals
import org.robolectric.annotation.Config
import org.robolectric.RuntimeEnvironment
import org.telegram.messenger.ApplicationLoader

@RunWith(RobolectricTestRunner::class)
@Config(application = android.app.Application::class, sdk = [35])
class OpenCCTest {

    @Test
    fun ccTest() {

        ApplicationLoader.applicationContext = RuntimeEnvironment.getApplication()
        val converter = CCConverter.get(CCTarget.TT)
        assertEquals("中國語言", converter.convert("中国语言"))
        assertEquals("AxGram 13", converter.convert("AxGram 13"))


    }

}
