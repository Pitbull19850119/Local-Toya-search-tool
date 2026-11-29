package de.hengen.shieldfotos

import android.content.Context
import okhttp3.OkHttpClient
import okhttp3.Request
import org.json.JSONObject
import java.io.IOException
import java.time.Instant
import java.time.YearMonth
import java.time.ZoneId
import java.time.format.DateTimeFormatter
import java.util.Locale
import java.util.Properties
import java.util.concurrent.TimeUnit

/** Einstellungen. Standardwerte kommen optional aus assets/defaults.properties (url=, token=). */
class Config(ctx: Context) {
    private val p = ctx.getSharedPreferences("cfg", Context.MODE_PRIVATE)
    private val defaults = Properties().apply {
        try {
            ctx.assets.open("defaults.properties").use { load(it) }
        } catch (_: Exception) {
        }
    }

    var url: String
        get() = p.getString("url", null) ?: defaults.getProperty("url", "http://192.168.0.216:8120")
        set(v) {
            p.edit().putString("url", v.trim().trimEnd('/')).apply()
        }

    var token: String
        get() = p.getString("token", null) ?: defaults.getProperty("token", "")
        set(v) {
            p.edit().putString("token", v.trim()).apply()
        }

    var intervalSec: Int
        get() = p.getInt("interval", 6)
        set(v) {
            p.edit().putInt("interval", v).apply()
        }

    /** fade, slide, zoom, random, none */
    var transition: String
        get() = p.getString("transition", "fade") ?: "fade"
        set(v) {
            p.edit().putString("transition", v).apply()
        }

    var music: Boolean
        get() = p.getBoolean("music", true)
        set(v) {
            p.edit().putBoolean("music", v).apply()
        }

    /** true = Shield-Hintergrund durchscheinen lassen */
    var wallpaper: Boolean
        get() = p.getBoolean("wallpaper", true)
        set(v) {
            p.edit().putBoolean("wallpaper", v).apply()
        }

    val ready: Boolean get() = url.isNotBlank() && token.isNotBlank()
}

data class Item(val id: String, val ts: Long, val video: Boolean, val album: String)

data class Alb(val name: String, val count: Int, val cover: Item)

object Api {
    private val client = OkHttpClient.Builder()
        .connectTimeout(10, TimeUnit.SECONDS)
        .readTimeout(120, TimeUnit.SECONDS)
        .build()

    fun fetchIndex(cfg: Config): List<Item> {
        val req = Request.Builder().url("${cfg.url}/api/foto/index?t=${cfg.token}").build()
        client.newCall(req).execute().use { r ->
            if (r.code == 403) throw IOException("Token falsch (Server antwortet 403)")
            if (!r.isSuccessful) throw IOException("Server antwortet ${r.code}")
            val arr = JSONObject(r.body!!.string()).getJSONArray("items")
            val out = ArrayList<Item>(arr.length())
            for (i in 0 until arr.length()) {
                val a = arr.getJSONArray(i)
                out.add(Item(a.getString(0), a.getLong(1), a.getInt(2) == 1, a.optString(3, "Fotos")))
            }
            return out
        }
    }

    /** Musik-URLs für die Diashow (leer, wenn auf dem Server kein Musik-Ordner existiert). */
    fun fetchMusic(cfg: Config): List<String> {
        val req = Request.Builder().url("${cfg.url}/api/foto/music?t=${cfg.token}").build()
        client.newCall(req).execute().use { r ->
            if (!r.isSuccessful) return emptyList()
            val arr = JSONObject(r.body!!.string()).getJSONArray("items")
            return (0 until arr.length()).map {
                "${cfg.url}/api/foto/song/${arr.getJSONArray(it).getString(0)}?t=${cfg.token}"
            }
        }
    }

    fun thumb(cfg: Config, id: String) = "${cfg.url}/api/foto/thumb/$id?t=${cfg.token}"
    fun view(cfg: Config, id: String) = "${cfg.url}/api/foto/view/$id?t=${cfg.token}"
    fun file(cfg: Config, id: String) = "${cfg.url}/api/foto/file/$id?t=${cfg.token}"
}

sealed class Entry {
    data class Header(val title: String) : Entry()
    data class Photo(val item: Item, val index: Int) : Entry()
}

private val monthFmt = DateTimeFormatter.ofPattern("LLLL yyyy", Locale.GERMAN)
private val dateFmt = DateTimeFormatter.ofPattern("EEEE, d. MMMM yyyy · HH:mm", Locale.GERMAN)

/** Gruppiert die (schon nach Zeit sortierte) Liste nach Monat mit Überschriften. */
fun buildEntries(items: List<Item>): List<Entry> {
    val out = ArrayList<Entry>(items.size + 200)
    var last: YearMonth? = null
    val zone = ZoneId.systemDefault()
    items.forEachIndexed { i, it ->
        val ym = YearMonth.from(Instant.ofEpochSecond(it.ts).atZone(zone))
        if (ym != last) {
            out.add(Entry.Header(ym.format(monthFmt)))
            last = ym
        }
        out.add(Entry.Photo(it, i))
    }
    return out
}

fun formatDate(ts: Long): String =
    Instant.ofEpochSecond(ts).atZone(ZoneId.systemDefault()).format(dateFmt)
