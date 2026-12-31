package com.exteragram.messenger.plugins.analyzer

import android.app.Service
import android.content.Intent
import android.os.*
import org.json.JSONObject
import java.io.DataInputStream
import java.security.MessageDigest

/** Only accepts a bounded pipe from our own app. No account data or filesystem paths. */
class PluginAnalyzerService : Service() {
    private val worker = HandlerThread("AxAnalyzer")
    private lateinit var endpoint: Messenger

    override fun onCreate() {
        super.onCreate()
        worker.start()
        endpoint = Messenger(Handler(worker.looper) { msg ->
            @Suppress("DEPRECATION")
            val pipe = msg.data.getParcelable<ParcelFileDescriptor>("input")
            val result = Bundle()
            try {
                require(pipe != null)
                DataInputStream(ParcelFileDescriptor.AutoCloseInputStream(pipe)).use { input ->
                    System.loadLibrary("extera_analyzer")
                    val current = read(input)
                    val previous = if (input.readBoolean()) read(input) else null
                    val report = AnalyzerReport.parse(current.first.decodeToString())
                    val changes = if (previous != null) {
                        val diff = AnalyzerNative.diff(previous.first, current.first).decodeToString()
                        val obj = JSONObject(diff)
                        require(obj.getString("old") == previous.second && obj.getString("new") == current.second)
                        val delta = AnalyzerDiff.parse(diff)
                        (delta.newStatements + delta.changed(report)).map { it.id }.toSet()
                    } else emptySet()
                    val rows = JSONObject()
                    for (statement in report.statements.take(64)) {
                        if (statement.id.matches(Regex("[a-zA-Z0-9_.-]{1,96}"))) {
                            rows.put(statement.id, JSONObject().put("severity", statement.severity)
                                .put("changed", statement.id in changes))
                        }
                    }
                    result.putString("result", JSONObject().put("rows", rows)
                        .put("partial", report.limits.isNotEmpty() || rows.length() != report.statements.size).toString())
                }
            } catch (_: Exception) {
                result.clear()
            } catch (_: LinkageError) {
                result.clear()
            } finally {
                runCatching { pipe?.close() }
                runCatching { msg.replyTo?.send(Message.obtain().apply { data = result }) }
            }
            true
        })
    }

    private fun read(input: DataInputStream): Pair<ByteArray,String> {
        val size = input.readInt()
        require(size in 1..4_194_304)
        val name = if (input.readBoolean()) "bundle.zip" else "main.plugin"
        val bytes = ByteArray(size)
        input.readFully(bytes)
        val sha = MessageDigest.getInstance("SHA-256").digest(bytes).joinToString("") { "%02x".format(it) }
        val report = AnalyzerNative.analyze(bytes, name.toByteArray())
        require(report.size in 1..4_194_304)
        val obj = JSONObject(report.decodeToString())
        require(obj.getInt("schema") == 1 && obj.getJSONObject("subject").getString("sha256") == sha)
        obj.getJSONObject("analyzer")
        obj.getJSONArray("statements")
        obj.getJSONArray("findings")
        return report to sha
    }

    override fun onBind(intent: Intent) = endpoint.binder
    override fun onDestroy() {
        worker.quitSafely()
        super.onDestroy()
    }
}
