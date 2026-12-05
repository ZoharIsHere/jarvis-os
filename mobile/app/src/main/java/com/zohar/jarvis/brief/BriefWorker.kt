package com.zohar.jarvis.brief

import android.content.Context
import androidx.work.BackoffPolicy
import androidx.work.CoroutineWorker
import androidx.work.ExistingWorkPolicy
import androidx.work.OneTimeWorkRequestBuilder
import androidx.work.WorkManager
import androidx.work.WorkerParameters
import com.zohar.jarvis.link.Store
import com.zohar.jarvis.util.Notifier
import kotlinx.coroutines.CancellationException
import java.time.Duration
import java.time.Instant
import java.time.LocalTime
import java.time.ZoneId
import java.time.ZonedDateTime
import java.util.concurrent.TimeUnit

/**
 * 06:30 local: fetch the drop (works with the PC off), refresh the time-sensitive parts on the phone (realit,
 * weather, calendar, gmail, garmin; docs/BRIEF.md 5.3), then post "התדריך מוכן" once per issue. If nothing fresh is
 * there yet it retries with backoff until 11:00. Each run chains the next day's run onto itself. Never throws.
 */
class BriefWorker(ctx: Context, params: WorkerParameters) : CoroutineWorker(ctx, params) {
    override suspend fun doWork(): Result {
        val ctx = applicationContext
        if (Store.pairing(ctx) != null) {
            val out = try {
                BriefRepo.refresh(ctx, BriefRepo.Morning.FORCE)
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                BriefRepo.Outcome.FAILED
            }
            val b = BriefRepo.state.value.brief
            val fresh = b != null && isFresh(b.generatedAt, Instant.now())
            if (fresh) {
                val tag = "${b!!.issue}|${b.generatedAt}"
                if (Store.briefNotified(ctx) != tag) {
                    Store.setBriefNotified(ctx, tag)
                    Notifier.brief(ctx, b.issue)
                }
            } else if (out != BriefRepo.Outcome.UNPAIRED && runAttemptCount < 8 && LocalTime.now().isBefore(GIVE_UP)) {
                return Result.retry()
            }
        }
        schedule(ctx, ExistingWorkPolicy.APPEND_OR_REPLACE)
        return Result.success()
    }

    companion object {
        private const val NAME = "brief-morning"
        private val AT: LocalTime = LocalTime.of(6, 30)
        private val GIVE_UP: LocalTime = LocalTime.of(11, 0)

        /** A brief built for this morning: generated within the last 20 h. */
        fun isFresh(generatedAt: String?, now: Instant): Boolean {
            val g = generatedAt?.let { BriefCodec.parseInstant(it) } ?: return false
            return Duration.between(g, now).toHours() < 20
        }

        fun delayToNext(now: ZonedDateTime): Duration {
            var next = now.with(AT).withSecond(0).withNano(0)
            if (!next.isAfter(now.plusMinutes(1))) next = next.plusDays(1)
            return Duration.between(now, next)
        }

        /** Called on app open: keeps an existing chain, starts one if none is pending. */
        fun ensureScheduled(ctx: Context) = schedule(ctx, ExistingWorkPolicy.KEEP)

        private fun schedule(ctx: Context, policy: ExistingWorkPolicy) {
            val delay = delayToNext(ZonedDateTime.now(ZoneId.systemDefault()))
            val req = OneTimeWorkRequestBuilder<BriefWorker>()
                .setInitialDelay(delay.toMillis(), TimeUnit.MILLISECONDS)
                .setBackoffCriteria(BackoffPolicy.EXPONENTIAL, 10, TimeUnit.MINUTES)
                .build()
            WorkManager.getInstance(ctx).enqueueUniqueWork(NAME, policy, req)
        }
    }
}
