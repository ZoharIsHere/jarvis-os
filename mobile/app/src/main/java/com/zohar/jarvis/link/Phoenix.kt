package com.zohar.jarvis.link

import org.json.JSONObject

/** Phoenix v1.0.0 framing for Supabase Realtime Broadcast. Pure functions (unit-tested). */
object Phoenix {
    const val EVENT_TO_PHONE = "to_phone"
    const val EVENT_TO_PC = "to_pc"
    const val HEARTBEAT_MS = 25_000L

    fun wsUrl(supabaseUrl: String, anon: String): String {
        val host = supabaseUrl.trim().trimEnd('/').replaceFirst("https://", "wss://").replaceFirst("http://", "ws://")
        return "$host/realtime/v1/websocket?apikey=$anon&vsn=1.0.0"
    }

    fun join(channel: String, ref: String): JSONObject = JSONObject()
        .put("topic", "realtime:$channel").put("event", "phx_join").put("ref", ref).put("join_ref", ref)
        .put(
            "payload", JSONObject().put(
                "config", JSONObject()
                    .put("broadcast", JSONObject().put("self", false).put("ack", false))
                    .put("presence", JSONObject().put("key", ""))
                    .put("private", false)
            )
        )

    fun heartbeat(ref: String): JSONObject =
        JSONObject().put("topic", "phoenix").put("event", "heartbeat").put("payload", JSONObject()).put("ref", ref)

    fun broadcast(channel: String, event: String, envelope: JSONObject, ref: String): JSONObject = JSONObject()
        .put("topic", "realtime:$channel").put("event", "broadcast").put("ref", ref)
        .put("payload", JSONObject().put("type", "broadcast").put("event", event).put("payload", envelope))

    /** Returns (broadcastEvent, envelope) for broadcast frames on [channel], else null. */
    fun parseBroadcast(raw: String, channel: String): Pair<String, JSONObject>? = try {
        val f = JSONObject(raw)
        if (f.optString("event") != "broadcast" || f.optString("topic") != "realtime:$channel") null
        else {
            val p = f.getJSONObject("payload")
            val inner = p.getJSONObject("payload")
            if (!inner.has("n") || !inner.has("c")) null else p.optString("event") to inner
        }
    } catch (e: Exception) {
        null
    }

    fun isJoinOk(raw: String, channel: String, joinRef: String): Boolean = try {
        val f = JSONObject(raw)
        f.optString("event") == "phx_reply" && f.optString("topic") == "realtime:$channel" &&
            f.optString("ref") == joinRef && f.getJSONObject("payload").optString("status") == "ok"
    } catch (e: Exception) {
        false
    }
}
