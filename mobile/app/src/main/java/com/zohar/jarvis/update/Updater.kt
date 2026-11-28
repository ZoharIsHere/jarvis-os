package com.zohar.jarvis.update

import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.net.Uri
import android.provider.Settings
import androidx.core.content.FileProvider
import com.zohar.jarvis.BuildConfig
import okhttp3.OkHttpClient
import okhttp3.Request
import org.json.JSONObject
import java.io.File

data class UpdateInfo(val versionCode: Int, val versionName: String, val url: String, val sha256: String)

/** Checks the public releases repo's latest.json (android.url / android.version_code) and installs the APK. */
object Updater {
    const val LATEST_URL = "https://github.com/ZoharIsHere/jarvis-os-releases/releases/latest/download/latest.json"
    private val http = OkHttpClient()

    /** Blocking; call off the main thread. Returns null if up to date or unreachable. */
    fun check(): UpdateInfo? = try {
        http.newCall(Request.Builder().url(LATEST_URL).build()).execute().use { r ->
            if (r.isSuccessful) parse(r.body?.string().orEmpty()) else null
        }
    } catch (e: Exception) {
        null
    }

    fun parse(json: String, currentCode: Int = BuildConfig.VERSION_CODE): UpdateInfo? {
        val a = JSONObject(json).optJSONObject("android") ?: return null
        val code = a.opt("version_code")?.toString()?.toIntOrNull() ?: return null
        val url = a.optString("url")
        val host = try { java.net.URI(url).host.orEmpty() } catch (e: Exception) { "" }
        if (!url.startsWith("https://") || !(host == "github.com" || host.endsWith(".github.com") || host.endsWith(".githubusercontent.com"))) return null
        val sha = a.optString("sha256").trim().lowercase()
        if (!UpdateVerify.isSha256Hex(sha)) return null  // no integrity hash, no update
        return if (code > currentCode) UpdateInfo(code, a.optString("version_name", a.optString("version", code.toString())), url, sha) else null
    }

    /** Blocking download to cache; [onProgress] gets 0..1. */
    fun download(ctx: Context, info: UpdateInfo, onProgress: (Float) -> Unit): File {
        val dir = File(ctx.cacheDir, "updates").apply { mkdirs(); listFiles()?.forEach { it.delete() } }
        val out = File(dir, "jarvis-${info.versionCode}.apk")
        http.newCall(Request.Builder().url(info.url).build()).execute().use { r ->
            check(r.isSuccessful) { "download failed: ${r.code}" }
            val body = r.body ?: error("empty body")
            val total = body.contentLength().toFloat()
            body.byteStream().use { input ->
                out.outputStream().use { o ->
                    val buf = ByteArray(64 * 1024); var done = 0L
                    while (true) {
                        val n = input.read(buf); if (n < 0) break
                        o.write(buf, 0, n); done += n
                        if (total > 0) onProgress(done / total)
                    }
                }
            }
        }
        // 1) integrity: bytes must match the sha256 published in latest.json
        if (!UpdateVerify.sha256Matches(out, info.sha256)) { out.delete(); error("update rejected: sha256 mismatch") }
        // 2) authenticity: the APK must be signed by the same certificate as the installed app
        if (!signedBySameCert(ctx, out)) { out.delete(); error("update rejected: signing certificate differs from installed app") }
        return out
    }

    @Suppress("DEPRECATION")
    private fun certs(info: android.content.pm.PackageInfo?): List<ByteArray> {
        if (info == null) return emptyList()
        if (android.os.Build.VERSION.SDK_INT >= 28) {
            return info.signingInfo?.apkContentsSigners?.map { it.toByteArray() } ?: emptyList()
        }
        return info.signatures?.map { it.toByteArray() } ?: emptyList()  // API 26-27
    }

    /** Compares the downloaded APK's signer(s) with the installed app's (GET_SIGNING_CERTIFICATES on API 28+). */
    @Suppress("DEPRECATION")
    fun signedBySameCert(ctx: Context, apk: File): Boolean = try {
        val pm = ctx.packageManager
        val flag = if (android.os.Build.VERSION.SDK_INT >= 28) PackageManager.GET_SIGNING_CERTIFICATES else PackageManager.GET_SIGNATURES
        val installed = certs(pm.getPackageInfo(ctx.packageName, flag))
        val candidate = certs(pm.getPackageArchiveInfo(apk.absolutePath, flag))
        UpdateVerify.certsMatch(installed, candidate)
    } catch (e: Exception) {
        false
    }

    fun canInstall(ctx: Context) = ctx.packageManager.canRequestPackageInstalls()

    fun install(ctx: Context, apk: File) {
        if (!canInstall(ctx)) {
            ctx.startActivity(Intent(Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES, Uri.parse("package:${ctx.packageName}")).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
            return
        }
        val uri = FileProvider.getUriForFile(ctx, "${ctx.packageName}.fileprovider", apk)
        ctx.startActivity(
            Intent(Intent.ACTION_VIEW).setDataAndType(uri, "application/vnd.android.package-archive")
                .addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION or Intent.FLAG_ACTIVITY_NEW_TASK),
        )
    }
}
