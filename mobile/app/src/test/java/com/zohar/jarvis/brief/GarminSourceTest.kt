package com.zohar.jarvis.brief

import org.json.JSONArray
import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import java.time.Instant
import java.time.LocalDate
import java.util.Base64

class GarminSourceTest {
    private val day = LocalDate.of(2026, 12, 5)
    private val nowS = 1764905400L // 2026-12-05 03:30Z (05:30 Israel)
    private val tz = RefreshUtil.TZ

    private class MemState(var name: String? = null) : GarminState {
        var saves = 0
        override fun displayName() = name
        override fun saveDisplayName(name: String) { this.name = name; saves++ }
    }

    private val sleepEnd = Instant.parse("2026-12-05T05:12:00Z").toEpochMilli()
    private val sleep = JSONObject().put("dailySleepDTO", JSONObject()
        .put("sleepTimeSeconds", 24720)
        .put("sleepScores", JSONObject().put("overall", JSONObject().put("value", 78)))
        .put("sleepStartTimestampGMT", Instant.parse("2026-12-04T22:20:00Z").toEpochMilli())
        .put("sleepEndTimestampGMT", sleepEnd))

    private fun report(vararg samples: Pair<Long, Int>, descriptors: Boolean = true) = JSONArray().put(JSONObject()
        .put("date", "2026-12-05").put("charged", 40).put("drained", 10)
        .apply {
            if (descriptors) put("bodyBatteryValueDescriptorDTOList", JSONArray()
                .put(JSONObject().put("bodyBatteryValueDescriptorIndex", 0).put("bodyBatteryValueDescriptorKey", "timestamp"))
                .put(JSONObject().put("bodyBatteryValueDescriptorIndex", 1).put("bodyBatteryValueDescriptorKey", "bodyBatteryLevel")))
        }
        .put("bodyBatteryValuesArray", JSONArray(samples.map { JSONArray().put(it.first).put(it.second) })))

    private val bb = report(sleepEnd - 3_600_000 to 60, sleepEnd + 60_000 to 74, sleepEnd + 7_200_000 to 70)

    private fun http(onGet: (String) -> HttpResp? = { null }) = FakeHttp { url ->
        onGet(url) ?: when {
            url == "${GarminSource.BASE}/userprofile-service/socialProfile" -> HttpResp(200, """{"displayName":"zohar runner","userName":"z@x"}""")
            url.contains("/dailySleepData/") -> HttpResp(200, sleep.toString())
            url.contains("/bodyBattery/reports/daily") -> HttpResp(200, bb.toString())
            else -> HttpResp(404, "")
        }
    }

    @Test fun readsSleepAndBodyBatteryWithNativeHeaders() {
        val st = MemState()
        val h = http()
        val d = GarminSource.fetch(h, GarminCreds("tok.en", nowS + 3600), st, day, nowS, tz)
        assertEquals(GarminDay(412, 78, "00:20", "07:12", 74), d)
        assertEquals(listOf(
            "https://connectapi.garmin.com/userprofile-service/socialProfile",
            "https://connectapi.garmin.com/wellness-service/wellness/dailySleepData/zohar%20runner?date=2026-12-05&nonSleepBufferMinutes=60",
            "https://connectapi.garmin.com/wellness-service/wellness/bodyBattery/reports/daily?startDate=2026-12-05&endDate=2026-12-05",
        ), h.gets.map { it.first })
        val expected = mapOf(
            "User-Agent" to "GCM-Android-5.23",
            "X-Garmin-User-Agent" to "com.garmin.android.apps.connectmobile/5.23; ; Google/sdk_gphone64_arm64/google; Android/33; Dalvik/2.1.0",
            "X-Garmin-Paired-App-Version" to "10861", "X-Garmin-Client-Platform" to "Android", "X-App-Ver" to "10861",
            "X-Lang" to "en", "X-GCExperience" to "GC5", "Accept-Language" to "en-US,en;q=0.9",
            "Authorization" to "Bearer tok.en", "Accept" to "application/json",
        )
        assertTrue(h.gets.all { it.second == expected })
        assertTrue(h.posts.isEmpty())                       // never a token refresh from the phone
        assertEquals("zohar runner", st.name)
        // display name is cached: the next run skips socialProfile
        val h2 = http()
        GarminSource.fetch(h2, GarminCreds("tok.en", nowS + 3600), st, day, nowS, tz)
        assertTrue(h2.gets.none { it.first.contains("socialProfile") })
        assertEquals(1, st.saves)
    }

    @Test fun expiredTokenIsReportedWithoutAnyRequest() {
        for (exp in listOf(nowS, nowS - 1)) {
            val h = http()
            try {
                GarminSource.fetch(h, GarminCreds("t", exp), MemState(), day, nowS, tz)
                throw AssertionError("expected failure")
            } catch (e: RefreshError) {
                assertEquals("token expired", RefreshUtil.describe(e))
            }
            assertTrue(h.gets.isEmpty() && h.posts.isEmpty())
        }
    }

    @Test fun missingExpFallsBackToTheJwtClaim() {
        fun jwt(exp: Long) = "eyJhbGciOiJSUzI1NiJ9." +
            Base64.getUrlEncoder().withoutPadding().encodeToString("""{"exp":$exp,"sub":"x"}""".toByteArray()) + ".sig"
        assertEquals(nowS + 10, GarminSource.jwtExp(jwt(nowS + 10)))
        assertNull(GarminSource.jwtExp("garbage"))
        GarminSource.fetch(http(), GarminCreds(jwt(nowS + 10), null), MemState("n"), day, nowS, tz)
        try {
            GarminSource.fetch(http(), GarminCreds(jwt(nowS - 10), null), MemState("n"), day, nowS, tz)
            throw AssertionError("expected failure")
        } catch (e: RefreshError) { assertEquals("token expired", e.message) }
    }

    @Test fun rejectedTokenAndLegacyPayloadAreShortErrors() {
        try {
            GarminSource.fetch(http { HttpResp(401, "") }, GarminCreds("t", nowS + 60), MemState(), day, nowS, tz)
            throw AssertionError("expected failure")
        } catch (e: RefreshError) { assertEquals("token rejected", e.message) }
        try {
            GarminSource.fetch(http(), GarminCreds(null, null), MemState(), day, nowS, tz)
            throw AssertionError("expected failure")
        } catch (e: RefreshError) { assertEquals("unsupported token format", e.message) }
    }

    @Test fun oneEndpointFailingKeepsTheOther() {
        val d = GarminSource.fetch(http { u -> if (u.contains("dailySleepData")) HttpResp(500, "") else null },
            GarminCreds("t", nowS + 60), MemState("n"), day, nowS, tz)
        assertEquals(GarminDay(null, null, null, null, 70), d)   // no sleep end: the latest sample
    }

    @Test fun bodyBatteryParsing() {
        assertEquals(74, GarminSource.bodyBattery(bb, day, sleepEnd))
        assertEquals(70, GarminSource.bodyBattery(bb, day, null))
        // without descriptors samples are [timestamp, level]
        assertEquals(55, GarminSource.bodyBattery(report(sleepEnd to 55, descriptors = false), day, sleepEnd))
        // descriptor indexes are honoured when the level is not the second element
        val odd = JSONArray().put(JSONObject().put("date", "2026-12-05")
            .put("bodyBatteryValueDescriptorDTOList", JSONArray()
                .put(JSONObject().put("bodyBatteryValueDescriptorIndex", 0).put("bodyBatteryValueDescriptorKey", "timestamp"))
                .put(JSONObject().put("bodyBatteryValueDescriptorIndex", 1).put("bodyBatteryValueDescriptorKey", "bodyBatteryStatus"))
                .put(JSONObject().put("bodyBatteryValueDescriptorIndex", 2).put("bodyBatteryValueDescriptorKey", "bodyBatteryLevel")))
            .put("bodyBatteryValuesArray", JSONArray().put(JSONArray().put(sleepEnd).put("MEASURED").put(81))))
        assertEquals(81, GarminSource.bodyBattery(odd, day, sleepEnd))
        assertNull(GarminSource.bodyBattery(JSONArray(), day, null))
    }

    @Test fun localTimestampFallback() {
        val d = JSONObject().put("sleepStartTimestampLocal", Instant.parse("2026-12-05T00:20:00Z").toEpochMilli())
        assertEquals("00:20", GarminSource.tsHhmm(d, "sleepStartTimestampGMT", "sleepStartTimestampLocal", tz))
    }
}
