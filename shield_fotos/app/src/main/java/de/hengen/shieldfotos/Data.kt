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

    /** zuletzt geöffnete Ansicht (albums, all, fav, recent, memories, album:<Name>) */
    var lastSec: String
        get() = p.getString("lastSec", "albums") ?: "albums"
        set(v) {
            p.edit().putString("lastSec", v).apply()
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

    var kenburns: Boolean
        get() = p.getBoolean("kenburns", true)
        set(v) {
            p.edit().putBoolean("kenburns", v).apply()
        }

    var clockWeather: Boolean
        get() = p.getBoolean("clockweather", true)
        set(v) {
            p.edit().putBoolean("clockweather", v).apply()
        }

    /** gemerkte Position langer Videos (ms) */
    fun videoPos(id: String): Long = p.getLong("vpos_$id", 0L)
    fun setVideoPos(id: String, ms: Long) {
        p.edit().putLong("vpos_$id", ms).apply()
    }
    fun clearVideoPos(id: String) {
        p.edit().remove("vpos_$id").apply()
    }

    val ready: Boolean get() = url.isNotBlank() && token.isNotBlank()
}

data class Item(
    val id: String, val ts: Long, val video: Boolean, val album: String,
    val added: Long = 0, val place: String = "", val dur: Int = 0, val hide: Boolean = false
)

data class Alb(val name: String, val count: Int, val cover: Item, val title: String = "")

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
                out.add(
                    Item(
                        a.getString(0), a.getLong(1), a.getInt(2) == 1, a.optString(3, "Fotos"),
                        a.optLong(4, a.getLong(1)), a.optString(5, ""), a.optInt(6, 0), a.optInt(7, 0) == 1
                    )
                )
            }
            return out
        }
    }

    fun fetchFavs(cfg: Config): Set<String> {
        val req = Request.Builder().url("${cfg.url}/api/foto/fav?t=${cfg.token}").build()
        client.newCall(req).execute().use { r ->
            if (!r.isSuccessful) return emptySet()
            val arr = JSONObject(r.body!!.string()).getJSONArray("ids")
            return (0 until arr.length()).map { arr.getString(it) }.toSet()
        }
    }

    fun toggleFav(cfg: Config, id: String) {
        val req = Request.Builder().url("${cfg.url}/api/foto/fav/$id?t=${cfg.token}")
            .post(okhttp3.RequestBody.create(null, ByteArray(0))).build()
        client.newCall(req).execute().use { r ->
            if (!r.isSuccessful) throw IOException("Favorit speichern fehlgeschlagen (${r.code})")
        }
    }

    /** Dateiname, Ordner, Größe, Kamera als Textzeilen (null bei Fehler). */
    fun meta(cfg: Config, id: String): String? {
        val req = Request.Builder().url("${cfg.url}/api/foto/meta/$id?t=${cfg.token}").build()
        client.newCall(req).execute().use { r ->
            if (!r.isSuccessful) return null
            val o = JSONObject(r.body!!.string())
            val lines = ArrayList<String>()
            lines.add("Datei: " + o.optString("name"))
            lines.add("Ordner: " + o.optString("ordner"))
            val gr = o.optString("groesse")
            lines.add("Größe: " + o.optDouble("mb") + " MB" + (if (gr.isNotEmpty()) " · $gr" else ""))
            val k = o.optString("kamera")
            if (k.isNotEmpty()) lines.add("Kamera: $k")
            return lines.joinToString("\n")
        }
    }

    /** In den Papierkorb verschieben. null = ok, sonst Fehlertext. */
    fun trash(cfg: Config, id: String): String? {
        val req = Request.Builder().url("${cfg.url}/api/foto/trash/$id?t=${cfg.token}")
            .post(okhttp3.RequestBody.create(null, ByteArray(0))).build()
        client.newCall(req).execute().use { r ->
            if (r.isSuccessful) return null
            return try {
                JSONObject(r.body!!.string()).optString("err", "Fehler ${r.code}")
            } catch (_: Exception) {
                "Fehler ${r.code}"
            }
        }
    }

    /** Aktuelles Wetter für Merzig (open-meteo.com), z. B. „8° · bewölkt“. */
    fun weather(): String? {
        return try {
            val req = Request.Builder().url(
                "https://api.open-meteo.com/v1/forecast?latitude=49.44&longitude=6.64&current=temperature_2m,weather_code"
            ).build()
            client.newCall(req).execute().use { r ->
                if (!r.isSuccessful) return null
                val c = JSONObject(r.body!!.string()).getJSONObject("current")
                val code = c.getInt("weather_code")
                val txt = when (code) {
                    0 -> "klar"
                    1, 2 -> "heiter"
                    3 -> "bewölkt"
                    45, 48 -> "Nebel"
                    in 51..57 -> "Nieselregen"
                    in 61..67 -> "Regen"
                    in 71..77 -> "Schnee"
                    in 80..82 -> "Schauer"
                    85, 86 -> "Schneeschauer"
                    in 95..99 -> "Gewitter"
                    else -> ""
                }
                "${Math.round(c.getDouble("temperature_2m"))}° · $txt"
            }
        } catch (_: Exception) {
            null
        }
    }

    fun bytes(url: String): ByteArray? {
        val req = Request.Builder().url(url).build()
        client.newCall(req).execute().use { r ->
            return if (r.isSuccessful) r.body?.bytes() else null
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
fun buildEntries(items: List<Item>, flat: Boolean = false): List<Entry> {
    if (flat) return items.mapIndexed { i, it -> Entry.Photo(it, i) }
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


/** Fotos, die an einem früheren Jahr am heutigen Tag entstanden sind. */
fun memoriesOf(items: List<Item>): List<Item> {
    val today = java.time.LocalDate.now()
    val zone = ZoneId.systemDefault()
    return items.filter {
        val d = Instant.ofEpochSecond(it.ts).atZone(zone).toLocalDate()
        d.monthValue == today.monthValue && d.dayOfMonth == today.dayOfMonth && d.year < today.year
    }
}

/** Suche nach Albumname, Ort sowie Monat/Jahr (z. B. „juli 2019“); alle Wörter müssen passen. */
fun searchOf(items: List<Item>, q: String): List<Item> {
    val toks = q.lowercase(Locale.GERMAN).split(' ', ',').filter { it.isNotBlank() }
    if (toks.isEmpty()) return emptyList()
    val zone = ZoneId.systemDefault()
    return items.filter { it ->
        val hay = (it.album + " " + it.place + " " +
            monthFmt.format(Instant.ofEpochSecond(it.ts).atZone(zone))).lowercase(Locale.GERMAN)
        toks.all { t -> hay.contains(t) }
    }
}

fun formatDur(sec: Int): String {
    val h = sec / 3600
    val m = (sec % 3600) / 60
    val s = sec % 60
    return if (h > 0) "%d:%02d:%02d".format(h, m, s) else "%d:%02d".format(m, s)
}

fun yearOf(ts: Long): Int = Instant.ofEpochSecond(ts).atZone(ZoneId.systemDefault()).year
