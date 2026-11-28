package com.zohar.jarvis.link

import android.content.Context
import android.content.SharedPreferences
import androidx.security.crypto.EncryptedSharedPreferences
import androidx.security.crypto.MasterKey
import org.json.JSONObject

data class Pairing(val key: ByteArray, val url: String, val anon: String)

data class StoredAlarm(val id: String, val atMs: Long, val label: String, val kind: String)

/** All persistent state. Pair key lives in EncryptedSharedPreferences (Android Keystore backed). */
object Store {
    private const val FILE = "jarvis_secure"

    @Volatile private var prefs: SharedPreferences? = null

    private fun p(ctx: Context): SharedPreferences {
        prefs?.let { return it }
        synchronized(this) {
            prefs?.let { return it }
            val app = ctx.applicationContext
            fun open(): SharedPreferences {
                val mk = MasterKey.Builder(app).setKeyScheme(MasterKey.KeyScheme.AES256_GCM).build()
                return EncryptedSharedPreferences.create(
                    app, FILE, mk,
                    EncryptedSharedPreferences.PrefKeyEncryptionScheme.AES256_SIV,
                    EncryptedSharedPreferences.PrefValueEncryptionScheme.AES256_GCM,
                )
            }
            val created = try {
                open()
            } catch (e: Exception) {
                // Keystore invalidated (restore, lockscreen reset): start clean, user re-pairs.
                app.deleteSharedPreferences(FILE)
                open()
            }
            prefs = created
            return created
        }
    }

    fun savePairing(ctx: Context, pairing: Pairing) {
        p(ctx).edit().putString("k", Envelope.keyToB64Url(pairing.key)).putString("u", pairing.url).putString("a", pairing.anon).apply()
    }

    fun pairing(ctx: Context): Pairing? {
        val s = p(ctx)
        val k = s.getString("k", null) ?: return null
        val u = s.getString("u", null) ?: return null
        val a = s.getString("a", null) ?: return null
        return try { Pairing(Envelope.keyFromB64Url(k), u, a) } catch (e: Exception) { null }
    }

    fun clearPairing(ctx: Context) {
        p(ctx).edit().remove("k").remove("u").remove("a").apply()
    }

    var Context.onboarded: Boolean
        get() = p(this).getBoolean("onboarded", false)
        set(v) { p(this).edit().putBoolean("onboarded", v).apply() }

    fun lastUnlockMs(ctx: Context): Long = p(ctx).getLong("last_unlock", 0L)
    fun setLastUnlockMs(ctx: Context, v: Long) { p(ctx).edit().putLong("last_unlock", v).apply() }

    fun lastUpdateCheck(ctx: Context): Long = p(ctx).getLong("upd_check", 0L)
    fun setLastUpdateCheck(ctx: Context, v: Long) { p(ctx).edit().putLong("upd_check", v).apply() }

    fun notifiedVersion(ctx: Context): Int = p(ctx).getInt("upd_notified", 0)
    fun setNotifiedVersion(ctx: Context, v: Int) { p(ctx).edit().putInt("upd_notified", v).apply() }

    // ---- alarms (re-armed after reboot) ----
    @Synchronized
    fun alarms(ctx: Context): Map<String, StoredAlarm> {
        val o = JSONObject(p(ctx).getString("alarms", "{}") ?: "{}")
        val out = LinkedHashMap<String, StoredAlarm>()
        for (id in o.keys()) {
            val a = o.getJSONObject(id)
            out[id] = StoredAlarm(id, a.getLong("at"), a.optString("label"), a.optString("kind", "event"))
        }
        return out
    }

    @Synchronized
    fun putAlarm(ctx: Context, a: StoredAlarm) {
        val all = alarms(ctx).toMutableMap(); all[a.id] = a; writeAlarms(ctx, all)
    }

    @Synchronized
    fun removeAlarm(ctx: Context, id: String) {
        val all = alarms(ctx).toMutableMap(); all.remove(id); writeAlarms(ctx, all)
    }

    private fun writeAlarms(ctx: Context, all: Map<String, StoredAlarm>) {
        val o = JSONObject()
        all.values.forEach { o.put(it.id, JSONObject().put("at", it.atMs).put("label", it.label).put("kind", it.kind)) }
        p(ctx).edit().putString("alarms", o.toString()).apply()
    }
}
