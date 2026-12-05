package com.zohar.jarvis.brief

import android.content.Context
import com.zohar.jarvis.link.Store
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody

/** [Http] over the app's OkHttp client. Exceptions keep OkHttp's types; [RefreshUtil.describe] never shows messages. */
class OkHttpFetcher(private val client: OkHttpClient) : Http {
    override fun get(url: String, headers: Map<String, String>): HttpResp {
        val req = Request.Builder().url(url).apply { headers.forEach { (k, v) -> header(k, v) } }.get().build()
        return client.newCall(req).execute().use { r -> HttpResp(r.code, r.body?.string().orEmpty()) }
    }

    override fun post(url: String, headers: Map<String, String>, body: ByteArray, contentType: String): HttpResp {
        val req = Request.Builder().url(url).apply { headers.forEach { (k, v) -> header(k, v) } }
            .post(body.toRequestBody(contentType.toMediaType())).build()
        return client.newCall(req).execute().use { r -> HttpResp(r.code, r.body?.string().orEmpty()) }
    }
}

/** Garmin refresh state in the encrypted creds file. */
class StoredGarminState(ctx: Context) : GarminState {
    private val app = ctx.applicationContext
    override fun displayName(): String? = Store.garminDisplayName(app)
    override fun saveDisplayName(name: String) = Store.saveGarminDisplayName(app, name)
}
