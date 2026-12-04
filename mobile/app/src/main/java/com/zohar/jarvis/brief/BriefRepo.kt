package com.zohar.jarvis.brief

import android.app.usage.UsageEvents
import android.app.usage.UsageStatsManager
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.util.Log
import com.zohar.jarvis.link.LazySodiumBox
import com.zohar.jarvis.link.Store
import com.zohar.jarvis.status.StatusReporter
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.withContext
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import java.time.LocalDate
import java.time.ZoneId
import java.util.concurrent.TimeUnit

/** What the brief screen renders. [screenMinutes] is added on the phone (null = no usage access, gauge hidden). */
data class BriefUi(
    val brief: Brief? = null,
    val loading: Boolean = false,
    val failed: Boolean = false,
    val fetchedAt: Long = 0L,
    val screenMinutes: Int? = null,
)

/**
 * Fetches the encrypted drop (Supabase RPC brief_get), decrypts it with the pair key and caches the decrypted data
 * in EncryptedSharedPreferences. Refreshed on app open, on link message brief.ready and by [BriefWorker] at 06:30.
 */
object BriefRepo {
    private const val TAG = "BriefRepo"

    enum class Outcome { NEW, SAME, NONE, FAILED, UNPAIRED }

    private val _state = MutableStateFlow(BriefUi())
    val state: StateFlow<BriefUi> = _state.asStateFlow()

    private val mutex = Mutex()
    private val http by lazy {
        OkHttpClient.Builder().connectTimeout(15, TimeUnit.SECONDS).readTimeout(30, TimeUnit.SECONDS).build()
    }
    private val box by lazy { LazySodiumBox() }

    /** Shows the cached brief instantly (offline first). */
    suspend fun loadCached(ctx: Context) = withContext(Dispatchers.IO) {
        if (_state.value.brief != null) return@withContext
        val raw = Store.cachedBrief(ctx) ?: return@withContext
        val b = try { BriefParser.parse(raw) } catch (e: Exception) { null } ?: return@withContext
        _state.update { if (it.brief == null) it.copy(brief = b, fetchedAt = Store.briefFetchedAt(ctx)) else it }
    }

    suspend fun refresh(ctx: Context): Outcome = withContext(Dispatchers.IO) {
        mutex.withLock {
            loadCached(ctx)
            val p = Store.pairing(ctx) ?: return@withLock Outcome.UNPAIRED
            _state.update { it.copy(loading = true) }
            val out = try {
                val channel = BriefCodec.channel(p.key)
                val req = Request.Builder()
                    .url(p.url.trimEnd('/') + "/rest/v1/rpc/brief_get")
                    .header("apikey", p.anon)
                    .header("Authorization", "Bearer ${p.anon}")
                    .post(BriefCodec.getRequestBody(channel).toRequestBody("application/json".toMediaType()))
                    .build()
                val body = http.newCall(req).execute().use { r ->
                    if (!r.isSuccessful) throw IllegalStateException("HTTP ${r.code}")
                    r.body?.string()
                }
                val env = BriefCodec.envFromResponse(body)
                if (env == null) {
                    Outcome.NONE
                } else {
                    val opened = BriefCodec.open(env, p.key, box)
                    val prev = _state.value.brief
                    val now = System.currentTimeMillis()
                    Store.saveBrief(ctx, opened.dataJson, now)
                    _state.update { it.copy(brief = opened.brief, fetchedAt = now) }
                    if (prev != null && prev.issue == opened.brief.issue && prev.generatedAt == opened.brief.generatedAt) Outcome.SAME else Outcome.NEW
                }
            } catch (e: Exception) {
                Log.w(TAG, "brief fetch failed: ${e.javaClass.simpleName}")
                Outcome.FAILED
            }
            _state.update { it.copy(loading = false, failed = out == Outcome.FAILED) }
            out
        }
    }

    /** Reads yesterday's screen time (UsageStatsManager); null hides the gauge. */
    suspend fun refreshScreenTime(ctx: Context) = withContext(Dispatchers.IO) {
        val m = try { ScreenTimeReader.yesterdayMinutes(ctx) } catch (e: Exception) { null }
        _state.update { it.copy(screenMinutes = m) }
    }

    fun clear() { _state.value = BriefUi() }
}

/** Total foreground time yesterday (local midnight to midnight), launcher excluded, like Digital Wellbeing. */
object ScreenTimeReader {
    private const val RESUMED = 1          // ACTIVITY_RESUMED / MOVE_TO_FOREGROUND
    private const val PAUSED = 2           // ACTIVITY_PAUSED / MOVE_TO_BACKGROUND
    private const val SCREEN_OFF = 16      // SCREEN_NON_INTERACTIVE (API 28)
    private const val STOPPED = 23         // ACTIVITY_STOPPED (API 29)
    private const val SHUTDOWN = 26        // DEVICE_SHUTDOWN (API 29)

    fun yesterdayMinutes(ctx: Context, zone: ZoneId = ZoneId.systemDefault()): Int? {
        if (!StatusReporter.hasUsageAccess(ctx)) return null
        val today = LocalDate.now(zone)
        val end = today.atStartOfDay(zone).toInstant().toEpochMilli()
        val start = today.minusDays(1).atStartOfDay(zone).toInstant().toEpochMilli()
        val usm = ctx.getSystemService(UsageStatsManager::class.java) ?: return null
        // Start 6 h early so an app that was already in front at midnight is counted from 00:00.
        val events = usm.queryEvents(start - 6 * 3600_000L, end) ?: return null
        val e = UsageEvents.Event()
        val list = ArrayList<ScreenTime.Ev>()
        while (events.hasNextEvent()) {
            events.getNextEvent(e)
            val kind = when (e.eventType) {
                RESUMED -> ScreenTime.Kind.RESUMED
                PAUSED, STOPPED -> ScreenTime.Kind.PAUSED
                SCREEN_OFF, SHUTDOWN -> ScreenTime.Kind.SCREEN_OFF
                else -> null
            } ?: continue
            list += ScreenTime.Ev(e.timeStamp, e.packageName.orEmpty(), kind)
        }
        val home = ctx.packageManager.resolveActivity(
            Intent(Intent.ACTION_MAIN).addCategory(Intent.CATEGORY_HOME), PackageManager.MATCH_DEFAULT_ONLY,
        )?.activityInfo?.packageName
        return (ScreenTime.foregroundMs(list, start, end, setOfNotNull(home)) / 60_000L).toInt()
    }
}
