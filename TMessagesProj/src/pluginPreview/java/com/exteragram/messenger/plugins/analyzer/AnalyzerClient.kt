package com.exteragram.messenger.plugins.analyzer

import android.content.*
import android.os.*
import java.io.DataOutputStream
import java.util.concurrent.CountDownLatch
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicBoolean

object AnalyzerClient {
    @JvmStatic fun inspect(context: Context, current: ByteArray, old: ByteArray?): String? {
        check(Looper.myLooper() != Looper.getMainLooper())
        // An OEM may retire a just-unbound process while the next request binds.
        // Never reuse its instance name. On older Android retry one lost binding.
        val first = request(context, current, old, 4000)
        if (first != null) return first
        Thread.sleep(150)
        return request(context, current, old, 3800)
    }

    private fun request(context: Context, current: ByteArray, old: ByteArray?, timeoutMs: Long): String? {
        val done = CountDownLatch(1)
        val closed = AtomicBoolean()
        val pipes = ParcelFileDescriptor.createReliablePipe()
        val output = ParcelFileDescriptor.AutoCloseOutputStream(pipes[1])
        var result: String? = null
        val response = Messenger(Handler(Looper.getMainLooper()) {
            result = it.data.getString("result")
            done.countDown()
            true
        })
        val connection = object : ServiceConnection {
            override fun onServiceConnected(name: ComponentName, binder: IBinder) {
                if (closed.get()) return
                try {
                    Messenger(binder).send(Message.obtain().apply {
                        replyTo = response
                        data = Bundle().apply { putParcelable("input",pipes[0]) }
                    })
                    pipes[0].close()
                    kotlin.concurrent.thread(isDaemon=true, name="AxAnalyzerInput") {
                        try {
                            DataOutputStream(output).use { stream ->
                                fun send(bytes: ByteArray) {
                                    stream.writeInt(bytes.size)
                                    stream.writeBoolean(bytes.size > 2 && bytes[0] == 80.toByte() && bytes[1] == 75.toByte())
                                    stream.write(bytes)
                                }
                                send(current)
                                stream.writeBoolean(old != null)
                                if (old != null) send(old)
                            }
                        } catch (_: Exception) { done.countDown() }
                    }
                } catch (_: Exception) { done.countDown() }
            }
            override fun onServiceDisconnected(name: ComponentName) = done.countDown()
            override fun onNullBinding(name: ComponentName) = done.countDown()
            override fun onBindingDied(name: ComponentName) = done.countDown()
        }
        var bound = false
        try {
            val intent = Intent(context, PluginAnalyzerService::class.java)
            bound = if (Build.VERSION.SDK_INT >= 29) {
                val instance = "analysis" + java.util.UUID.randomUUID().toString().replace("-", "")
                context.bindIsolatedService(intent, Context.BIND_AUTO_CREATE, instance, context.mainExecutor, connection)
            } else context.bindService(intent, connection, Context.BIND_AUTO_CREATE)
            return if (bound && done.await(timeoutMs, TimeUnit.MILLISECONDS)) result else null
        } finally {
            closed.set(true)
            if (bound) runCatching { context.unbindService(connection) }
            runCatching { pipes[0].close() }
            runCatching { output.close() }
        }
    }
}
