package com.zohar.jarvis.brief

import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

/** Expected strings come from Python: json.dumps(p, sort_keys=True, separators=(",",":"), ensure_ascii=False). */
class CredsSyncTest {
    private val payload = """{"v": 1, "gmail": {"address": "z@example.com", "app_password": "abcd efgh"},
        "calendar": {"ics": ["https://calendar.google.com/calendar/ical/x%40gmail.com/private-abc/basic.ics"]},
        "garmin": {"oauth1": {"oauth_token": "t", "oauth_token_secret": "s", "mfa_token": null, "domain": "garmin.com"},
                   "oauth2": {"scope": "A B", "expires_at": 1764900000, "x": 1.0, "y": 1e16, "z": 0.00001,
                              "q": "a\"b\\c\n\t\u0001/ש</", "b": true, "Ä": [1, 2, {"é": null}], "a": "😀"}}}"""

    private val pythonCanonical = """{"calendar":{"ics":["https://calendar.google.com/calendar/ical/x%40gmail.com/private-abc/basic.ics"]},""" +
        """"garmin":{"oauth1":{"domain":"garmin.com","mfa_token":null,"oauth_token":"t","oauth_token_secret":"s"},""" +
        """"oauth2":{"a":"😀","b":true,"expires_at":1764900000,"q":"a\"b\\c\n\t\u0001/ש</","scope":"A B","x":1.0,"y":1e+16,"z":1e-05,"Ä":[1,2,{"é":null}]}},""" +
        """"gmail":{"address":"z@example.com","app_password":"abcd efgh"},"v":1}"""
    private val pythonHash = "8fd62fb4e1b03e60f2fcda2c5a74a3655b79df59101c81cd7a93f0d10e655064"

    @Test fun canonicalJsonMatchesPythonByteForByte() {
        assertEquals(pythonCanonical, CanonicalJson.dumps(JSONObject(payload)))
        assertEquals(pythonHash, CredsSync.hash(JSONObject(payload)))
    }

    @Test fun pythonFloatRepr() {
        assertEquals("1.0", CanonicalJson.pyFloat(1.0))
        assertEquals("0.5", CanonicalJson.pyFloat(0.5))
        assertEquals("1e+16", CanonicalJson.pyFloat(1e16))
        assertEquals("1e-05", CanonicalJson.pyFloat(0.00001))
        assertEquals("123456789012345.0", CanonicalJson.pyFloat(123456789012345.0))
        assertEquals("-2.5", CanonicalJson.pyFloat(-2.5))
    }

    @Test fun verifyAcceptsTheSentHashAndIgnoresKeyOrder() {
        val msg = JSONObject(payload).put("hash", pythonHash)
        val v = CredsSync.verify(msg)
        assertTrue(v is CredsSync.Verdict.Ok)
        assertEquals(pythonHash, (v as CredsSync.Verdict.Ok).hash)
        val creds = Creds.parse(JSONObject(v.payloadJson))
        assertEquals("abcdefgh", creds.gmail!!.appPassword) // spaces in app passwords are dropped, as on the PC
        assertEquals(1, creds.ics.size)
        assertEquals(GarminCreds(null, null), creds.garmin)   // old garth payload: recognised, not usable
    }

    @Test fun diTokenPayload() {
        val c = Creds.parse(JSONObject("""{"v":1,"garmin":{"di_token":"a.b.c","exp":1764950000}}"""))
        assertEquals(GarminCreds("a.b.c", 1764950000L), c.garmin)
        assertEquals(GarminCreds("a.b.c", null), Creds.parse(JSONObject("""{"garmin":{"di_token":"a.b.c","exp":null}}""")).garmin)
        assertEquals(null, Creds.parse(JSONObject("""{"garmin":{}}""")).garmin)
    }

    @Test fun verifyRejectsTamperingAndBadHashes() {
        val tampered = JSONObject(payload).put("hash", pythonHash)
        tampered.getJSONObject("gmail").put("address", "other@example.com")
        assertEquals(CredsSync.Verdict.Rejected("hash mismatch"), CredsSync.verify(tampered))
        assertEquals(CredsSync.Verdict.Rejected("missing or malformed hash"), CredsSync.verify(JSONObject(payload)))
        assertEquals(CredsSync.Verdict.Rejected("missing or malformed hash"),
            CredsSync.verify(JSONObject(payload).put("hash", pythonHash.uppercase())))
        val v2 = JSONObject(payload).put("v", 2)
        assertEquals(CredsSync.Verdict.Rejected("unsupported version"), CredsSync.verify(v2.put("hash", CredsSync.hash(JSONObject(v2.toString()).also { it.remove("hash") }))))
    }

    @Test fun icsUrlsAreNormalised() {
        assertEquals("https://x/y.ics", Creds.normIcsUrl(" webcal://x/y.ics "))
        assertEquals(null, Creds.normIcsUrl("http://x/y.ics"))
    }
}
