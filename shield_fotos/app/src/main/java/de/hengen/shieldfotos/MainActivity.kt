package de.hengen.shieldfotos

import android.content.Intent
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.BackHandler
import androidx.activity.compose.setContent
import androidx.compose.animation.core.LinearEasing
import androidx.compose.animation.core.infiniteRepeatable
import androidx.compose.animation.core.rememberInfiniteTransition
import androidx.compose.animation.core.animateFloat
import androidx.compose.ui.draw.drawBehind
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.animation.core.Animatable
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.foundation.lazy.LazyRow
import androidx.compose.foundation.lazy.items
import androidx.compose.animation.AnimatedContent
import androidx.compose.animation.EnterTransition
import androidx.compose.animation.ExitTransition
import androidx.compose.animation.ExperimentalAnimationApi
import androidx.compose.animation.core.tween
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.animation.scaleIn
import androidx.compose.animation.slideInHorizontally
import androidx.compose.animation.slideOutHorizontally
import androidx.compose.animation.togetherWith
import androidx.compose.foundation.ExperimentalFoundationApi
import androidx.compose.foundation.combinedClickable
import androidx.media3.exoplayer.DefaultLoadControl
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.focusable
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.ui.draw.clip
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.aspectRatio
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.grid.GridCells
import androidx.compose.foundation.lazy.grid.GridItemSpan
import androidx.compose.foundation.lazy.grid.LazyVerticalGrid
import androidx.compose.foundation.lazy.grid.itemsIndexed
import androidx.compose.foundation.lazy.grid.rememberLazyGridState
import androidx.compose.material3.Button
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.darkColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.key
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.runtime.rememberCoroutineScope
import kotlinx.coroutines.launch
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.scale
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.focus.focusRequester
import androidx.compose.ui.focus.onFocusChanged
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.input.key.Key
import androidx.compose.ui.input.key.KeyEventType
import androidx.compose.ui.input.key.key
import androidx.compose.ui.input.key.onPreviewKeyEvent
import androidx.compose.ui.input.key.type
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalView
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.compose.ui.viewinterop.AndroidView
import androidx.media3.common.MediaItem
import androidx.media3.common.Player
import androidx.media3.exoplayer.ExoPlayer
import androidx.media3.ui.PlayerView
import coil.compose.AsyncImage
import coil.imageLoader
import coil.request.ImageRequest
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.withContext

private val Blue = Color(0xFF4DA3FF)
private val Bg = Color(0xFF1C1C1E)
private val SideBg = Color(0xCC242426)

/** Start-Anfrage von außen (Home Assistant): hengenfotos://slideshow?mode=random|fav|memories|recent|album&album=Name */
object Launch {
    var req by mutableStateOf<String?>(null)
}

class MainActivity : ComponentActivity() {
    private fun handle(i: Intent?) {
        val d = i?.data ?: return
        if (d.scheme == "hengenfotos") Launch.req = d.toString()
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        handle(intent)
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        handle(intent)
        val cfg = Config(this)
        setContent {
            MaterialTheme(colorScheme = darkColorScheme()) {
                App(cfg)
            }
        }
    }
}

@Composable
fun App(cfg: Config) {
    var ready by remember { mutableStateOf(cfg.ready) }
    var showSettings by remember { mutableStateOf(false) }
    var wall by remember { mutableStateOf(cfg.wallpaper) }
    val hue = rememberInfiniteTransition(label = "bg").animateFloat(
        initialValue = 0f, targetValue = 360f,
        animationSpec = infiniteRepeatable(tween(180000, easing = LinearEasing)), label = "hue"
    )
    Box(
        Modifier.fillMaxSize().drawBehind {
            if (wall) {
                val h = hue.value
                drawRect(
                    androidx.compose.ui.graphics.Brush.linearGradient(
                        listOf(Color.hsv(h, 0.55f, 0.32f), Color.hsv((h + 70f) % 360f, 0.6f, 0.17f)),
                        start = androidx.compose.ui.geometry.Offset.Zero,
                        end = androidx.compose.ui.geometry.Offset(size.width, size.height)
                    )
                )
            } else {
                drawRect(SolidColor(Bg))
            }
        }
    ) {
        Surface(modifier = Modifier.fillMaxSize(), color = Color.Transparent) {
            if (!ready || showSettings) {
                SettingsScreen(cfg) {
                    ready = cfg.ready
                    wall = cfg.wallpaper
                    showSettings = false
                }
            } else {
                Library(cfg) { showSettings = true }
            }
        }
    }
}

@Composable
fun SettingsScreen(cfg: Config, onDone: () -> Unit) {
    var url by remember { mutableStateOf(cfg.url) }
    var token by remember { mutableStateOf(cfg.token) }
    var interval by remember { mutableStateOf(cfg.intervalSec) }
    val options = listOf(3, 5, 6, 8, 12, 20)
    val trans = listOf("fade" to "Überblenden", "slide" to "Schieben", "zoom" to "Zoom", "random" to "Zufällig", "none" to "Hart schneiden")
    var tr by remember { mutableStateOf(cfg.transition) }
    var music by remember { mutableStateOf(cfg.music) }
    var wallpaper by remember { mutableStateOf(cfg.wallpaper) }
    var kb by remember { mutableStateOf(cfg.kenburns) }
    var cw by remember { mutableStateOf(cfg.clockWeather) }
    Column(Modifier.fillMaxSize().padding(48.dp), verticalArrangement = Arrangement.spacedBy(16.dp)) {
        Text("Einstellungen", fontSize = 30.sp, color = Color.White)
        OutlinedTextField(
            value = url, onValueChange = { url = it }, singleLine = true,
            label = { Text("Server-Adresse (z. B. http://192.168.0.216:8120)") },
            modifier = Modifier.fillMaxWidth(0.7f)
        )
        OutlinedTextField(
            value = token, onValueChange = { token = it }, singleLine = true,
            label = { Text("Foto-Token") },
            visualTransformation = PasswordVisualTransformation(),
            modifier = Modifier.fillMaxWidth(0.7f)
        )
        Button(onClick = {
            val i = options.indexOf(interval)
            interval = options[(i + 1) % options.size]
        }) { Text("Diashow: $interval Sekunden pro Foto (OK = ändern)") }
        Button(onClick = {
            val i = trans.indexOfFirst { it.first == tr }
            tr = trans[(i + 1) % trans.size].first
        }) { Text("Übergang: ${trans.first { it.first == tr }.second} (OK = ändern)") }
        Button(onClick = { music = !music }) {
            Text("Musik in der Diashow: ${if (music) "an" else "aus"} (Ordner „Musik“ auf der 5 TB)")
        }
        Button(onClick = { kb = !kb }) { Text("Zoom/Schwenk bei Fotos in der Diashow: ${if (kb) "an" else "aus"}") }
        Button(onClick = { cw = !cw }) { Text("Uhr und Wetter in der Diashow: ${if (cw) "an" else "aus"}") }
        Button(onClick = { wallpaper = !wallpaper }) {
            Text("Hintergrund: ${if (wallpaper) "Farbverlauf (wechselt langsam)" else "Dunkelgrau"}")
        }
        Text(
            "Bildschirmschoner: Shield-Einstellungen → Gerät → Bildschirmschoner → „Hengen Fotos“",
            color = Color.LightGray, fontSize = 16.sp
        )
        Button(onClick = {
            cfg.transition = tr
            cfg.music = music
            cfg.wallpaper = wallpaper
            cfg.kenburns = kb
            cfg.clockWeather = cw
            cfg.url = url
            cfg.token = token
            cfg.intervalSec = interval
            onDone()
        }) { Text("Speichern") }
    }
}

@Composable
fun Library(cfg: Config, onSettings: () -> Unit) {
    var items by remember { mutableStateOf<List<Item>>(emptyList()) }
    var favs by remember { mutableStateOf<Set<String>>(emptySet()) }
    var error by remember { mutableStateOf<String?>(null) }
    var loading by remember { mutableStateOf(true) }
    var reload by remember { mutableStateOf(0) }
    var viewer by remember { mutableStateOf<Int?>(null) }
    var viewerList by remember { mutableStateOf<List<Item>?>(null) }
    var startSlideshow by remember { mutableStateOf(false) }
    var lastFocusedId by remember { mutableStateOf<String?>(null) }
    var sec by remember { mutableStateOf(cfg.lastSec) }
    var query by remember { mutableStateOf("") }
    val scope = rememberCoroutineScope()

    LaunchedEffect(reload) {
        loading = true
        error = null
        try {
            items = withContext(Dispatchers.IO) { Api.fetchIndex(cfg) }
            favs = try {
                withContext(Dispatchers.IO) { Api.fetchFavs(cfg) }
            } catch (_: Exception) {
                favs
            }
        } catch (e: Exception) {
            error = e.message ?: "Unbekannter Fehler"
        }
        loading = false
    }
    LaunchedEffect(sec) { if (sec != "search") cfg.lastSec = sec }

    var tracks by remember { mutableStateOf<List<String>>(emptyList()) }
    LaunchedEffect(reload) {
        tracks = try {
            withContext(Dispatchers.IO) { Api.fetchMusic(cfg) }
        } catch (_: Exception) {
            emptyList()
        }
    }

    val albums = remember(items) {
        val raw = items.groupBy { it.album }
        val dups = raw.keys.map { it.substringAfterLast('/') }.groupingBy { it }.eachCount()
            .filter { it.value > 1 }.keys
        raw.map { (n, l) ->
            val parts = n.split('/')
            val t = if (parts.last() in dups && parts.size > 1) parts.takeLast(2).joinToString(" · ") else parts.last()
            Alb(n, l.size, l.maxByOrNull { it.ts }!!, t)
        }.sortedByDescending { it.cover.ts }
    }
    val album: String? = if (sec.startsWith("album:")) sec.removePrefix("album:") else null
    val inAlbums = sec == "albums"
    val shown = remember(items, favs, sec, query) {
        when {
            sec == "fav" -> items.filter { it.id in favs }
            sec == "recent" -> items.sortedByDescending { it.added }.take(300)
            sec == "memories" -> memoriesOf(items)
            sec == "search" -> searchOf(items, query)
            album != null -> items.filter { it.album == album }
            else -> items
        }
    }

    fun open(list0: List<Item>, idx0: Int, slide: Boolean) {
        if (list0.isEmpty()) return
        var list = list0
        var idx = idx0.coerceIn(0, list0.size - 1)
        if (slide) {
            // Screenshots und ausgeschlossene Ordner (Dokumente usw.) nicht in der Diashow zeigen
            val startId = list0[idx].id
            val f = list0.filter { !it.hide }
            if (f.isNotEmpty()) {
                list = f
                idx = f.indexOfFirst { it.id == startId }.coerceAtLeast(0)
            }
        }
        startSlideshow = slide
        viewerList = list
        viewer = idx.coerceIn(0, list.size - 1)
    }

    fun toggleFav(id: String) {
        favs = if (id in favs) favs - id else favs + id
        scope.launch {
            try {
                withContext(Dispatchers.IO) { Api.toggleFav(cfg, id) }
            } catch (_: Exception) {
                favs = if (id in favs) favs - id else favs + id
            }
        }
    }

    BackHandler(enabled = !inAlbums && viewer == null) { sec = "albums" }

    // Start von außen (Home Assistant)
    val lr = Launch.req
    LaunchedEffect(lr, loading) {
        val r = lr ?: return@LaunchedEffect
        if (loading || items.isEmpty()) return@LaunchedEffect
        val uri = android.net.Uri.parse(r)
        val list = when (uri.getQueryParameter("mode") ?: "random") {
            "fav" -> items.filter { it.id in favs }.shuffled()
            "memories" -> memoriesOf(items)
            "recent" -> items.sortedByDescending { it.added }.take(300)
            "album" -> items.filter { it.album == uri.getQueryParameter("album") }
            else -> items.shuffled()
        }
        Launch.req = null
        open(list, 0, true)
    }

    val entries = remember(shown, sec) { buildEntries(shown, flat = sec == "recent") }
    val gridState = rememberLazyGridState()
    val requesters = remember { HashMap<String, FocusRequester>() }
    var restoreId by remember { mutableStateOf<String?>(null) }

    LaunchedEffect(restoreId) {
        val id = restoreId ?: return@LaunchedEffect
        val pos = entries.indexOfFirst { it is Entry.Photo && it.item.id == id }
        if (pos >= 0) {
            gridState.scrollToItem(pos)
            delay(150)
            try {
                requesters[id]?.requestFocus()
            } catch (_: Exception) {
            }
        }
        restoreId = null
    }

    Box(Modifier.fillMaxSize()) {
        Row(Modifier.fillMaxSize()) {
            Sidebar(
                selected = if (album != null) "albums" else sec,
                onSelect = { sec = it },
                onRandom = { open(items.shuffled(), 0, true) },
                onReload = { reload++ },
                onSettings = onSettings
            )
            Column(Modifier.weight(1f).fillMaxSize().padding(horizontal = 28.dp, vertical = 20.dp)) {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Column(Modifier.weight(1f)) {
                        Text(
                            when {
                                album != null -> albums.firstOrNull { it.name == album }?.title ?: album.substringAfterLast('/')
                                sec == "all" -> "Mediathek"
                                sec == "fav" -> "Favoriten"
                                sec == "recent" -> "Zuletzt hinzugefügt"
                                sec == "memories" -> "Rückblick"
                                sec == "search" -> "Suche"
                                else -> "Alben"
                            },
                            fontSize = 34.sp, fontWeight = FontWeight.Bold, color = Color.White
                        )
                        Text(
                            when {
                                items.isEmpty() -> ""
                                inAlbums -> "${albums.size} Alben · OK lange drücken = Diashow dieses Albums"
                                sec == "memories" -> "Heute vor 1 bis x Jahren · ${shown.size} Objekte"
                                else -> "${shown.size} Objekte"
                            },
                            fontSize = 17.sp, color = Color(0xFFB0B0B5)
                        )
                    }
                    Button(onClick = {
                        val src = if (inAlbums) items else shown
                        val start = src.indexOfFirst { it.id == lastFocusedId }.coerceAtLeast(0)
                        open(src, start, true)
                    }) { Text("Diashow") }
                }
                if (sec == "search") {
                    val sf = remember { FocusRequester() }
                    OutlinedTextField(
                        value = query, onValueChange = { query = it }, singleLine = true,
                        label = { Text("Album, Ort oder Monat/Jahr, z. B. „Juli 2019“ oder „Disneyland“") },
                        modifier = Modifier.fillMaxWidth().padding(top = 8.dp).focusRequester(sf)
                    )
                    LaunchedEffect(Unit) { sf.requestFocus() }
                }
                if ((sec == "all" || album != null) && shown.isNotEmpty()) {
                    val years = remember(shown) { shown.map { yearOf(it.ts) }.distinct() }
                    LazyRow(
                        horizontalArrangement = Arrangement.spacedBy(8.dp),
                        modifier = Modifier.padding(top = 10.dp)
                    ) {
                        items(years) { y ->
                            Button(
                                onClick = {
                                    val pos = entries.indexOfFirst { it is Entry.Header && it.title.endsWith(y.toString()) }
                                    if (pos >= 0) scope.launch { gridState.scrollToItem(pos) }
                                },
                                contentPadding = PaddingValues(horizontal = 14.dp, vertical = 4.dp)
                            ) { Text(y.toString(), fontSize = 15.sp) }
                        }
                    }
                }
                Spacer(Modifier.height(8.dp))
                when {
                    loading -> Text("Lade Fotoliste …", color = Color.LightGray, fontSize = 20.sp)
                    error != null -> Text("Fehler: $error", color = Color(0xFFFF8A80), fontSize = 20.sp)
                    items.isEmpty() -> Text(
                        "Keine Fotos gefunden. Der Server liest die Platte evtl. noch ein – bitte gleich „Neu laden“.",
                        color = Color.LightGray, fontSize = 20.sp
                    )
                    inAlbums -> LazyVerticalGrid(
                        columns = GridCells.Adaptive(190.dp),
                        contentPadding = PaddingValues(top = 16.dp, bottom = 48.dp, start = 6.dp, end = 6.dp),
                        horizontalArrangement = Arrangement.spacedBy(18.dp),
                        verticalArrangement = Arrangement.spacedBy(20.dp)
                    ) {
                        itemsIndexed(albums, key = { _, a -> a.name }) { _, a ->
                            AlbumCell(cfg, a, onLong = {
                                open(items.filter { it.album == a.name }, 0, true)
                            }) {
                                sec = "album:" + a.name
                            }
                        }
                    }
                    shown.isEmpty() -> Text(
                        when (sec) {
                            "fav" -> "Noch keine Favoriten. Im Vollbild die Taste „hoch“ drücken."
                            "memories" -> "Heute gibt es keine Fotos aus früheren Jahren."
                            "search" -> "Tippe oben einen Suchbegriff ein."
                            else -> "Nichts gefunden."
                        },
                        color = Color.LightGray, fontSize = 20.sp
                    )
                    else -> LazyVerticalGrid(
                        columns = GridCells.Adaptive(170.dp),
                        state = gridState,
                        contentPadding = PaddingValues(top = 8.dp, bottom = 48.dp),
                        horizontalArrangement = Arrangement.spacedBy(3.dp),
                        verticalArrangement = Arrangement.spacedBy(3.dp)
                    ) {
                        itemsIndexed(
                            entries,
                            key = { _, e ->
                                when (e) {
                                    is Entry.Header -> "h" + e.title
                                    is Entry.Photo -> e.item.id
                                }
                            },
                            span = { _, e ->
                                if (e is Entry.Header) GridItemSpan(maxLineSpan) else GridItemSpan(1)
                            }
                        ) { _, e ->
                            when (e) {
                                is Entry.Header -> Text(
                                    e.title.replaceFirstChar { c -> c.uppercase() },
                                    fontSize = 22.sp, color = Color.White,
                                    modifier = Modifier.padding(top = 18.dp, bottom = 6.dp)
                                )
                                is Entry.Photo -> {
                                    val fr = remember(e.item.id) { FocusRequester() }
                                    requesters[e.item.id] = fr
                                    Cell(cfg, e.item, e.item.id in favs, fr,
                                        onFocus = { lastFocusedId = e.item.id },
                                        onClick = { open(shown, e.index, false) })
                                }
                            }
                        }
                    }
                }
            }
        }

        val vi = viewer
        val vl = viewerList
        if (vi != null && vl != null && vl.isNotEmpty()) {
            Viewer(cfg, vl, tracks, favs, vi.coerceIn(0, vl.size - 1), startSlideshow,
                onFav = { id -> toggleFav(id) },
                onTrash = { id ->
                    items = items.filter { it.id != id }
                    val nl = vl.filter { it.id != id }
                    if (nl.isEmpty()) {
                        viewer = null
                        viewerList = null
                    } else {
                        viewerList = nl
                    }
                }) { last ->
                val id = vl.getOrNull(last)?.id
                viewer = null
                viewerList = null
                if (id != null) {
                    lastFocusedId = id
                    restoreId = id
                }
            }
        }
    }
}

@OptIn(ExperimentalFoundationApi::class)
@Composable
fun AlbumCell(cfg: Config, a: Alb, onLong: () -> Unit, onClick: () -> Unit) {
    var focused by remember { mutableStateOf(false) }
    Column(
        Modifier
            .onFocusChanged { focused = it.isFocused }
            .scale(if (focused) 1.05f else 1f)
            .combinedClickable(onClick = onClick, onLongClick = onLong)
    ) {
        Box(
            Modifier.fillMaxWidth().aspectRatio(1f)
                .clip(RoundedCornerShape(12.dp))
                .border(if (focused) 3.dp else 0.dp, Blue, RoundedCornerShape(12.dp))
                .background(Color(0xFF2C2C2E))
        ) {
            AsyncImage(
                model = Api.thumb(cfg, a.cover.id),
                contentDescription = null,
                contentScale = ContentScale.Crop,
                modifier = Modifier.fillMaxSize()
            )
        }
        Text(
            a.title.ifEmpty { a.name.substringAfterLast('/') }, color = Color.White, fontSize = 17.sp,
            fontWeight = FontWeight.SemiBold, maxLines = 1, modifier = Modifier.padding(top = 8.dp)
        )
        Text("${a.count} Objekte", color = Color(0xFFB0B0B5), fontSize = 14.sp)
    }
}

@Composable
fun SideItem(label: String, selected: Boolean, onClick: () -> Unit) {
    var focused by remember { mutableStateOf(false) }
    Box(
        Modifier.fillMaxWidth()
            .clip(RoundedCornerShape(10.dp))
            .background(
                when {
                    focused -> Blue
                    selected -> Color(0xFF3A3A3D)
                    else -> Color.Transparent
                }
            )
            .onFocusChanged { focused = it.isFocused }
            .clickable(onClick = onClick)
            .padding(horizontal = 14.dp, vertical = 12.dp)
    ) {
        Text(label, color = Color.White, fontSize = 19.sp,
            fontWeight = if (selected) FontWeight.SemiBold else FontWeight.Normal)
    }
}

@Composable
fun Sidebar(
    selected: String, onSelect: (String) -> Unit, onRandom: () -> Unit,
    onReload: () -> Unit, onSettings: () -> Unit
) {
    Column(
        Modifier.width(250.dp).fillMaxSize().background(SideBg).padding(14.dp),
        verticalArrangement = Arrangement.spacedBy(4.dp)
    ) {
        Text("Fotos", color = Color.White, fontSize = 26.sp, fontWeight = FontWeight.Bold,
            modifier = Modifier.padding(start = 14.dp, top = 6.dp, bottom = 10.dp))
        SideItem("Mediathek", selected == "all") { onSelect("all") }
        SideItem("Alben", selected == "albums") { onSelect("albums") }
        SideItem("Favoriten", selected == "fav") { onSelect("fav") }
        SideItem("Rückblick", selected == "memories") { onSelect("memories") }
        SideItem("Zuletzt hinzugefügt", selected == "recent") { onSelect("recent") }
        SideItem("Suche", selected == "search") { onSelect("search") }
        Spacer(Modifier.height(14.dp))
        SideItem("Zufalls-Diashow", false, onRandom)
        SideItem("Neu laden", false, onReload)
        SideItem("Einstellungen", false, onSettings)
    }
}

@Composable
fun Cell(cfg: Config, item: Item, fav: Boolean, fr: FocusRequester, onFocus: () -> Unit, onClick: () -> Unit) {
    var focused by remember { mutableStateOf(false) }
    Box(
        Modifier
            .aspectRatio(1f)
            .focusRequester(fr)
            .onFocusChanged {
                focused = it.isFocused
                if (it.isFocused) onFocus()
            }
            .scale(if (focused) 1.06f else 1f)
            .border(if (focused) 3.dp else 0.dp, Blue)
            .clickable(onClick = onClick)
            .background(Color(0xFF1E2026))
    ) {
        AsyncImage(
            model = Api.thumb(cfg, item.id),
            contentDescription = null,
            contentScale = ContentScale.Crop,
            modifier = Modifier.fillMaxSize()
        )
        if (fav) {
            Text("♥", color = Color(0xFFFF5A7A), fontSize = 18.sp,
                modifier = Modifier.align(Alignment.TopEnd).padding(6.dp))
        }
        if (item.video) {
            Text(
                "▶", color = Color.White, fontSize = 18.sp,
                modifier = Modifier.align(Alignment.BottomStart).padding(6.dp)
                    .background(Color(0x99000000)).padding(horizontal = 6.dp, vertical = 2.dp)
            )
            if (item.dur > 0) {
                Text(
                    formatDur(item.dur), color = Color.White, fontSize = 16.sp,
                    modifier = Modifier.align(Alignment.BottomEnd).padding(6.dp)
                        .background(Color(0x99000000)).padding(horizontal = 6.dp, vertical = 2.dp)
                )
            }
        }
    }
}

@OptIn(ExperimentalAnimationApi::class)
@Composable
fun Viewer(
    cfg: Config, items: List<Item>, tracks: List<String>, favs: Set<String>, startIndex: Int,
    startSlideshow: Boolean, onFav: (String) -> Unit, onTrash: (String) -> Unit, onClose: (Int) -> Unit
) {
    var index by remember { mutableStateOf(startIndex) }
    var slideshow by remember { mutableStateOf(startSlideshow) }
    var paused by remember { mutableStateOf(false) }
    var info by remember { mutableStateOf(true) }
    var details by remember { mutableStateOf(false) }
    var meta by remember { mutableStateOf<String?>(null) }
    var menu by remember { mutableStateOf(false) }
    var trashConfirm by remember { mutableStateOf(false) }
    var status by remember { mutableStateOf<String?>(null) }
    var player by remember { mutableStateOf<ExoPlayer?>(null) }
    var vpos by remember { mutableStateOf(0L) }
    var vdur by remember { mutableStateOf(0L) }
    var clock by remember { mutableStateOf("") }
    var weather by remember { mutableStateOf<String?>(null) }
    var longFlag by remember { mutableStateOf(false) }
    val focus = remember { FocusRequester() }
    val menuFocus = remember { FocusRequester() }
    val scope = rememberCoroutineScope()
    val view = LocalView.current
    val ctx = LocalContext.current
    val item = items[index.coerceIn(0, items.size - 1)]

    val music = remember { mutableStateOf<ExoPlayer?>(null) }
    val musicOn = slideshow && cfg.music && tracks.isNotEmpty()
    DisposableEffect(musicOn) {
        var m: ExoPlayer? = null
        if (musicOn) {
            val hour = java.time.LocalTime.now().hour
            m = ExoPlayer.Builder(ctx).build().apply {
                setMediaItems(tracks.shuffled().map { MediaItem.fromUri(it) })
                repeatMode = Player.REPEAT_MODE_ALL
                volume = if (hour in 7..20) 0.6f else 0.3f // abends leiser
                prepare()
                playWhenReady = true
            }
            music.value = m
        }
        onDispose {
            m?.release()
            music.value = null
        }
    }
    // Musik pausiert bei Videos (Videoton) und bei Pause.
    LaunchedEffect(item.video, music.value, paused) {
        music.value?.playWhenReady = !item.video && !paused
    }

    DisposableEffect(Unit) {
        view.keepScreenOn = true
        onDispose { view.keepScreenOn = false }
    }
    BackHandler {
        if (menu) {
            menu = false
            trashConfirm = false
        } else {
            onClose(index)
        }
    }
    LaunchedEffect(Unit) { focus.requestFocus() }
    LaunchedEffect(menu) {
        if (menu) {
            delay(100)
            try {
                menuFocus.requestFocus()
            } catch (_: Exception) {
            }
        } else {
            try {
                focus.requestFocus()
            } catch (_: Exception) {
            }
        }
    }

    // Automatischer Wechsel nur bei Fotos; Videos melden ihr Ende selbst.
    LaunchedEffect(index, slideshow, paused) {
        if (slideshow && !paused && !item.video) {
            delay(cfg.intervalSec * 1000L)
            index = (index + 1) % items.size
        }
    }
    // Infoleiste nach dem Wechsel kurz einblenden (Details bleiben, bis man sie wegklickt).
    LaunchedEffect(index, info, details) {
        if (info && !details) {
            delay(4000)
            info = false
        }
    }
    LaunchedEffect(status) {
        if (status != null) {
            delay(2500)
            status = null
        }
    }
    // Details (Dateiname, Ordner, Größe, Kamera) vom Server holen.
    LaunchedEffect(item.id, details) {
        meta = null
        if (details) {
            meta = try {
                withContext(Dispatchers.IO) { Api.meta(cfg, item.id) }
            } catch (_: Exception) {
                null
            }
        }
    }
    // Die nächsten Fotos vorladen.
    LaunchedEffect(index) {
        for (d in 1..3) {
            val n = items.getOrNull(index + d) ?: continue
            if (!n.video) {
                ctx.imageLoader.enqueue(ImageRequest.Builder(ctx).data(Api.view(cfg, n.id)).build())
            }
        }
    }
    // Uhr und Wetter in der Diashow
    LaunchedEffect(slideshow) {
        while (slideshow && cfg.clockWeather) {
            clock = java.time.LocalTime.now().format(java.time.format.DateTimeFormatter.ofPattern("HH:mm"))
            delay(15_000)
        }
    }
    LaunchedEffect(slideshow) {
        while (slideshow && cfg.clockWeather) {
            val w = withContext(Dispatchers.IO) { Api.weather() }
            if (w != null) weather = w
            delay(15 * 60_000L)
        }
    }
    // Videoposition: anzeigen und bei langen Videos merken
    LaunchedEffect(player, item.id) {
        var tick = 0
        while (true) {
            val p = player
            if (p != null && item.video) {
                vpos = p.currentPosition
                vdur = if (p.duration > 0) p.duration else item.dur * 1000L
                tick++
                if (tick % 10 == 0 && vdur > 120_000 && vpos > 10_000 && vpos < vdur - 10_000) {
                    cfg.setVideoPos(item.id, vpos)
                }
            } else {
                vpos = 0
                vdur = 0
            }
            delay(500)
        }
    }

    fun go(delta: Int) {
        val n = index + delta
        if (n in items.indices) {
            index = n
            info = true
            details = false
        }
    }

    fun seek(deltaMs: Long) {
        val p = player ?: return
        val d = if (p.duration > 0) p.duration else Long.MAX_VALUE
        p.seekTo((p.currentPosition + deltaMs).coerceIn(0L, d))
        info = true
    }

    fun centerAction() {
        val p = player
        if (item.video && p != null) {
            p.playWhenReady = !p.playWhenReady
            info = true
        } else if (slideshow) {
            paused = !paused
            status = if (paused) "Pause" else "Weiter"
        } else if (!info) {
            info = true
        } else {
            details = !details
        }
    }

    Box(
        Modifier
            .fillMaxSize()
            .background(Color.Black)
            .focusRequester(focus)
            .focusable()
            .onPreviewKeyEvent { ev ->
                val isCenter = ev.key == Key.DirectionCenter || ev.key == Key.Enter
                if (isCenter) {
                    if (ev.type == KeyEventType.KeyDown) {
                        if (!menu && ev.nativeKeyEvent.repeatCount > 0 && !longFlag) {
                            longFlag = true
                            menu = true
                        }
                        return@onPreviewKeyEvent !menu || longFlag
                    }
                    if (ev.type == KeyEventType.KeyUp) {
                        if (longFlag) {
                            longFlag = false
                            return@onPreviewKeyEvent true
                        }
                        if (menu) return@onPreviewKeyEvent false
                        centerAction()
                        return@onPreviewKeyEvent true
                    }
                    return@onPreviewKeyEvent false
                }
                if (ev.type != KeyEventType.KeyDown || menu) return@onPreviewKeyEvent false
                when (ev.key) {
                    Key.DirectionLeft -> {
                        if (item.video && vpos >= 3000) seek(-10_000) else go(-1)
                        true
                    }
                    Key.DirectionRight -> {
                        if (item.video && (vdur <= 0 || vpos < vdur - 10_000)) seek(10_000) else go(1)
                        true
                    }
                    Key.MediaPrevious, Key.PageUp -> { go(-1); true }
                    Key.MediaNext, Key.PageDown -> { go(1); true }
                    Key.DirectionUp, Key.ButtonY -> {
                        status = if (item.id in favs) "Favorit entfernt" else "♥ Favorit"
                        onFav(item.id)
                        true
                    }
                    Key.Menu -> { menu = true; true }
                    Key.DirectionDown -> {
                        slideshow = !slideshow
                        paused = false
                        status = if (slideshow) "Diashow an" else "Diashow aus"
                        true
                    }
                    Key.MediaPlayPause, Key.MediaPlay, Key.MediaPause -> { centerAction(); true }
                    Key.MediaFastForward -> { seek(30_000); true }
                    Key.MediaRewind -> { seek(-30_000); true }
                    else -> false
                }
            }
    ) {
        AnimatedContent(
            targetState = item,
            transitionSpec = {
                val t = if (cfg.transition == "random") listOf("fade", "slide", "zoom").random() else cfg.transition
                when (t) {
                    "none" -> EnterTransition.None togetherWith ExitTransition.None
                    "slide" -> (slideInHorizontally(tween(700)) { it } + fadeIn(tween(700))) togetherWith
                        (slideOutHorizontally(tween(700)) { -it } + fadeOut(tween(700)))
                    "zoom" -> (fadeIn(tween(1000)) + scaleIn(tween(1000), initialScale = 0.88f)) togetherWith
                        fadeOut(tween(1000))
                    else -> fadeIn(tween(1000)) togetherWith fadeOut(tween(1000))
                }
            },
            modifier = Modifier.fillMaxSize(),
            label = "slide"
        ) { cur ->
            if (cur.video) {
                VideoPage(
                    url = Api.file(cfg, cur.id),
                    startMs = cfg.videoPos(cur.id),
                    onPlayer = { player = it },
                    onEnded = {
                        cfg.clearVideoPos(cur.id)
                        if (slideshow) index = (index + 1) % items.size
                    }
                )
            } else {
                val sc = remember(cur.id) { Animatable(1f) }
                LaunchedEffect(cur.id, slideshow) {
                    if (slideshow && cfg.kenburns) {
                        sc.animateTo(
                            1.08f,
                            tween(cfg.intervalSec * 1000 + 1500, easing = androidx.compose.animation.core.LinearEasing)
                        )
                    } else {
                        sc.snapTo(1f)
                    }
                }
                AsyncImage(
                    model = ImageRequest.Builder(ctx).data(Api.view(cfg, cur.id)).build(),
                    contentDescription = null,
                    contentScale = ContentScale.Fit,
                    modifier = Modifier.fillMaxSize().graphicsLayer {
                        scaleX = sc.value
                        scaleY = sc.value
                    }
                )
            }
        }

        // Uhr und Wetter oben rechts, nur in der Diashow
        if (slideshow && cfg.clockWeather && clock.isNotEmpty()) {
            Text(
                clock + (weather?.let { "  ·  $it" } ?: ""),
                color = Color.White, fontSize = 22.sp,
                modifier = Modifier.align(Alignment.TopEnd).padding(28.dp)
                    .background(Color(0x66000000)).padding(horizontal = 14.dp, vertical = 6.dp)
            )
        }

        if (info || status != null || details) {
            Box(
                Modifier.align(Alignment.BottomStart).fillMaxWidth()
                    .background(Brush.verticalGradient(listOf(Color.Transparent, Color(0xCC000000))))
                    .padding(32.dp)
            ) {
                Column {
                    if (item.video && vdur > 0) {
                        Box(Modifier.fillMaxWidth().height(6.dp).background(Color(0x55FFFFFF))) {
                            Box(
                                Modifier.fillMaxWidth((vpos.toFloat() / vdur).coerceIn(0f, 1f))
                                    .height(6.dp).background(Blue)
                            )
                        }
                        Text(
                            formatDur((vpos / 1000).toInt()) + " / " + formatDur((vdur / 1000).toInt()),
                            color = Color.White, fontSize = 18.sp, modifier = Modifier.padding(vertical = 6.dp)
                        )
                    }
                    Text(
                        (if (item.id in favs) "♥ " else "") + formatDate(item.ts),
                        color = Color.White, fontSize = 22.sp
                    )
                    val sub = listOfNotNull(
                        item.place.ifBlank { null },
                        item.album.substringAfterLast('/').ifBlank { null }
                    ).joinToString(" · ")
                    if (sub.isNotEmpty()) Text(sub, color = Color(0xFFD0D0D5), fontSize = 17.sp)
                    if (details) {
                        Text(meta ?: "Lade Details …", color = Color(0xFFD0D0D5), fontSize = 16.sp,
                            modifier = Modifier.padding(top = 4.dp))
                    }
                    Text(
                        "${index + 1} / ${items.size}" + (status?.let { " · $it" } ?: if (slideshow) " · Diashow" else ""),
                        color = Color.LightGray, fontSize = 16.sp
                    )
                }
            }
        }

        // Menü (OK lange drücken oder Menü-Taste): Favorit, Details, Papierkorb
        if (menu) {
            Box(Modifier.fillMaxSize().background(Color(0x99000000)), contentAlignment = Alignment.Center) {
                Column(
                    Modifier.background(Color(0xEE2C2C2E)).padding(28.dp),
                    verticalArrangement = Arrangement.spacedBy(12.dp)
                ) {
                    Button(
                        onClick = { onFav(item.id); menu = false },
                        modifier = Modifier.focusRequester(menuFocus)
                    ) { Text(if (item.id in favs) "Favorit entfernen" else "♥ Favorit") }
                    Button(onClick = { details = true; info = true; menu = false }) { Text("Details anzeigen") }
                    Button(onClick = {
                        if (!trashConfirm) {
                            trashConfirm = true
                        } else {
                            val id = item.id
                            menu = false
                            trashConfirm = false
                            scope.launch {
                                val err = withContext(Dispatchers.IO) {
                                    try {
                                        Api.trash(cfg, id)
                                    } catch (e: Exception) {
                                        e.message ?: "Fehler"
                                    }
                                }
                                if (err == null) {
                                    onTrash(id)
                                } else {
                                    status = err
                                }
                            }
                        }
                    }) { Text(if (trashConfirm) "Wirklich in den Papierkorb? (OK = ja)" else "In den Papierkorb") }
                }
            }
        }
    }
}

@Composable
fun VideoPage(url: String, startMs: Long, onPlayer: (ExoPlayer?) -> Unit, onEnded: () -> Unit) {
    val ctx = LocalContext.current
    val exo = remember(url) {
        ExoPlayer.Builder(ctx)
            .setLoadControl(
                DefaultLoadControl.Builder()
                    .setBufferDurationsMs(30_000, 180_000, 1_500, 4_000)
                    .setTargetBufferBytes(160 * 1024 * 1024)
                    .setPrioritizeTimeOverSizeThresholds(false)
                    .build()
            )
            .build().apply {
                setMediaItem(MediaItem.fromUri(url))
                if (startMs > 0) seekTo(startMs)
                prepare()
                playWhenReady = true
            }
    }
    DisposableEffect(exo) {
        onPlayer(exo)
        val l = object : Player.Listener {
            override fun onPlaybackStateChanged(state: Int) {
                if (state == Player.STATE_ENDED) onEnded()
            }
        }
        exo.addListener(l)
        onDispose {
            exo.removeListener(l)
            onPlayer(null)
            exo.release()
        }
    }
    AndroidView(
        factory = { c ->
            PlayerView(c).apply {
                useController = false
                this.player = exo
            }
        },
        modifier = Modifier.fillMaxSize()
    )
}
