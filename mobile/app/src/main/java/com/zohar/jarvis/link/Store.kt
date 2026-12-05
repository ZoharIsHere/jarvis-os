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
    private const val BRIEF_FILE = "jarvis_brief"

    @Volatile private var prefs: SharedPreferences? = null
    @Volatile private var briefPrefs: SharedPreferences? = null

    private fun p(ctx: Context): SharedPreferences {
        prefs?.let { return it }
        synchronized(this) {
            prefs?.let { return it }
            return openEncrypted(ctx, FILE).also { prefs = it }
        }
    }

    /** The cached brief lives in its own encrypted file so the small hot prefs above stay small. */
    private fun b(ctx: Context): SharedPreferences {
        briefPrefs?.let { return it }
        synchronized(this) {
            briefPrefs?.let { return it }
            return openEncrypted(ctx, BRIEF_FILE).also { briefPrefs = it }
        }
    }

    private fun openEncrypted(ctx: Context, file: String): SharedPreferences {
        val app = ctx.applicationContext
        fun open(): SharedPreferences {
            val mk = MasterKey.Builder(app).setKeyScheme(MasterKey.KeyScheme.AES256_GCM).build()
            return EncryptedSharedPreferences.create(
                app, file, mk,
                EncryptedSharedPreferences.PrefKeyEncryptionScheme.AES256_SIV,
                EncryptedSharedPreferences.PrefValueEncryptionScheme.AES256_GCM,
            )
        }
        return try {
            open()
        } catch (e: Exception) {
            // Keystore invalidated (restore, lockscreen reset): start clean, user re-pairs.
            app.deleteSharedPreferences(file)
            open()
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
        clearBrief(ctx)
        clearCreds(ctx)
    }

    // ---- creds.sync (docs/BRIEF.md 5.2): Garmin tokens, Gmail app password, calendar ICS addresses ----
    // Own EncryptedSharedPreferences file (Keystore-backed, like the pair key). Values are never logged.
    private const val CREDS_FILE = "jarvis_creds"
    @Volatile private var credsPrefs: SharedPreferences? = null

    private fun c(ctx: Context): SharedPreferences {
        credsPrefs?.let { return it }
        synchronized(this) {
            credsPrefs?.let { return it }
            return openEncrypted(ctx, CREDS_FILE).also { credsPrefs = it }
        }
    }

    fun credsHash(ctx: Context): String? = c(ctx).getString("hash", null)

    /** The verified creds.sync payload (with its hash), or null. */
    fun creds(ctx: Context): JSONObject? = c(ctx).getString("payload", null)?.let { try { JSONObject(it) } catch (e: Exception) { null } }

    /** Replaces the payload (a new token arrives every evening; the cached Garmin display name is kept, unpair
     *  clears it). Synchronous, so creds.ack is only sent once the new payload is on disk. */
    @Synchronized
    fun saveCreds(ctx: Context, hash: String, payloadJson: String) {
        c(ctx).edit().putString("hash", hash).putString("payload", payloadJson).commit()
    }

    fun clearCreds(ctx: Context) { c(ctx).edit().clear().commit() }

    /** Garmin display name from socialProfile, cached (the phone never touches Garmin tokens, only reads with them). */
    fun garminDisplayName(ctx: Context): String? = c(ctx).getString("garmin_display_name", null)
    fun saveGarminDisplayName(ctx: Context, name: String) { c(ctx).edit().putString("garmin_display_name", name).apply() }

    // ---- morning brief (decrypted data JSON, cached so the screen opens instantly offline) ----
    fun saveBrief(ctx: Context, dataJson: String, fetchedAtMs: Long) {
        b(ctx).edit().putString("data", dataJson).putLong("fetched", fetchedAtMs).apply()
    }

    fun cachedBrief(ctx: Context): String? = b(ctx).getString("data", null)
    fun briefFetchedAt(ctx: Context): Long = b(ctx).getLong("fetched", 0L)

    /** Local checklist ticks for one issue: item id -> done. Older issues are dropped. */
    @Synchronized
    fun briefChecks(ctx: Context, issue: Int): Map<String, Boolean> {
        val o = JSONObject(b(ctx).getString("checks", "{}") ?: "{}")
        if (o.optInt("issue", -1) != issue) return emptyMap()
        val items = o.optJSONObject("items") ?: return emptyMap()
        return items.keys().asSequence().associateWith { items.optBoolean(it) }
    }

    @Synchronized
    fun setBriefCheck(ctx: Context, issue: Int, id: String, done: Boolean) {
        val all = briefChecks(ctx, issue).toMutableMap(); all[id] = done
        val items = JSONObject(); all.forEach { (k, v) -> items.put(k, v) }
        b(ctx).edit().putString("checks", JSONObject().put("issue", issue).put("items", items).toString()).apply()
    }

    /** "<issue>|<generated_at>" of the last brief announced by the 06:30 notification. */
    fun briefNotified(ctx: Context): String? = b(ctx).getString("notified", null)
    fun setBriefNotified(ctx: Context, tag: String) { b(ctx).edit().putString("notified", tag).apply() }

    fun clearBrief(ctx: Context) { b(ctx).edit().clear().apply() }

    /** The brief asks for usage access once (Hebrew explanation screen); never again after that. */
    var Context.usageAsked: Boolean
        get() = p(this).getBoolean("usage_asked", false)
        set(v) { p(this).edit().putBoolean("usage_asked", v).apply() }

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
