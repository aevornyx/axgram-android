package one.axgram.core.utils

import one.axgram.core.AxCoreConfig
import org.junit.Assert.assertTrue
import org.robolectric.annotation.Config
import org.robolectric.RuntimeEnvironment
import org.telegram.messenger.ApplicationLoader
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner

@RunWith(RobolectricTestRunner::class)
@Config(application = android.app.Application::class, sdk = [35])
class DnsFactoryTest {

    @Test
    fun testDns() {

        ApplicationLoader.applicationContext = RuntimeEnvironment.getApplication()
        val original = AxCoreConfig.useSystemDNS.Bool()
        try {
            AxCoreConfig.useSystemDNS.setConfigBool(true)
            val result = DnsFactory.lookup("localhost")
            assertTrue(result.isNotEmpty() && result.all { it.isLoopbackAddress })
        } finally {
            AxCoreConfig.useSystemDNS.setConfigBool(original)
        }

    }


}
