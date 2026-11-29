package de.hengen.shieldfotos

import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.BackHandler
import androidx.activity.compose.setContent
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

class MainActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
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
    Surface(
        modifier = Modifier.fillMaxSize(),
        color = if (wall) Color(0xB31C1C1E) else Bg
    ) {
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
        Button(onClick = { wallpaper = !wallpaper }) {
            Text("Hintergrund: ${if (wallpaper) "Shield-Hintergrund" else "Dunkelgrau"}")
        }
        Button(onClick = {
            cfg.transition = tr
            cfg.music = music
            cfg.wallpaper = wallpaper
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
    var error by remember { mutableStateOf<String?>(null) }
    var loading by remember { mutableStateOf(true) }
    var reload by remember { mutableStateOf(0) }
    var viewer by remember { mutableStateOf<Int?>(null) }
    var startSlideshow by remember { mutableStateOf(false) }
    var lastFocused by remember { mutableStateOf(0) }

    LaunchedEffect(reload) {
        loading = true
        error = null
        try {
            items = withContext(Dispatchers.IO) { Api.fetchIndex(cfg) }
        } catch (e: Exception) {
            error = e.message ?: "Unbekannter Fehler"
        }
        loading = false
    }

    var album by remember { mutableStateOf<String?>(null) }
    var showAll by remember { mutableStateOf(false) }
    val albums = remember(items) {
        items.groupBy { it.album }
            .map { (n, l) -> Alb(n, l.size, l.maxByOrNull { it.ts }!!) }
            .sortedByDescending { it.cover.ts }
    }
    val inAlbums = album == null && !showAll
    val shown = remember(items, album, showAll) {
        val a = album
        if (a != null) items.filter { it.album == a } else items
    }
    BackHandler(enabled = !inAlbums && viewer == null) {
        album = null
        showAll = false
    }
    var tracks by remember { mutableStateOf<List<String>>(emptyList()) }
    LaunchedEffect(reload) {
        tracks = try {
            withContext(Dispatchers.IO) { Api.fetchMusic(cfg) }
        } catch (_: Exception) {
            emptyList()
        }
    }
    val entries = remember(shown) { buildEntries(shown) }
    val gridState = rememberLazyGridState()
    val requesters = remember { HashMap<Int, FocusRequester>() }
    var restoreIndex by remember { mutableStateOf<Int?>(null) }

    LaunchedEffect(restoreIndex) {
        val idx = restoreIndex ?: return@LaunchedEffect
        val pos = entries.indexOfFirst { it is Entry.Photo && it.index == idx }
        if (pos >= 0) {
            gridState.scrollToItem(pos)
            delay(150)
            try {
                requesters[idx]?.requestFocus()
            } catch (_: Exception) {
            }
        }
        restoreIndex = null
    }

    Box(Modifier.fillMaxSize()) {
        Row(Modifier.fillMaxSize()) {
        Sidebar(
            selected = if (inAlbums || album != null) 1 else 0,
            onMediathek = { album = null; showAll = true },
            onAlben = { album = null; showAll = false },
            onReload = { reload++ },
            onSettings = onSettings
        )
        Column(Modifier.weight(1f).fillMaxSize().padding(horizontal = 28.dp, vertical = 20.dp)) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Column(Modifier.weight(1f)) {
                    Text(
                        when {
                            album != null -> album!!.substringAfterLast('/')
                            showAll -> "Mediathek"
                            else -> "Alben"
                        },
                        fontSize = 34.sp, fontWeight = FontWeight.Bold, color = Color.White
                    )
                    Text(
                        when {
                            items.isEmpty() -> ""
                            album != null -> "${shown.size} Objekte"
                            showAll -> "${items.size} Objekte"
                            else -> "${albums.size} Alben · OK lange drücken = Diashow dieses Albums"
                        },
                        fontSize = 17.sp, color = Color(0xFFB0B0B5)
                    )
                }
                Button(onClick = {
                    if (shown.isNotEmpty()) {
                        startSlideshow = true
                        viewer = lastFocused.coerceIn(0, shown.size - 1)
                    }
                }) { Text("Diashow") }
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
                            lastFocused = 0
                            album = a.name
                            startSlideshow = true
                            viewer = 0
                        }) {
                            lastFocused = 0
                            album = a.name
                        }
                    }
                }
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
                                requesters[e.index] = fr
                                Cell(cfg, e.item, fr,
                                    onFocus = { lastFocused = e.index },
                                    onClick = {
                                        startSlideshow = false
                                        viewer = e.index
                                    })
                            }
                        }
                    }
                }
            }
        }
        }

        val vi = viewer
        if (vi != null && shown.isNotEmpty()) {
            Viewer(cfg, shown, tracks, vi.coerceIn(0, shown.size - 1), startSlideshow) { last ->
                viewer = null
                lastFocused = last
                restoreIndex = last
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
            a.name.substringAfterLast('/'), color = Color.White, fontSize = 17.sp,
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
fun Sidebar(selected: Int, onMediathek: () -> Unit, onAlben: () -> Unit, onReload: () -> Unit, onSettings: () -> Unit) {
    Column(
        Modifier.width(250.dp).fillMaxSize().background(SideBg).padding(14.dp),
        verticalArrangement = Arrangement.spacedBy(4.dp)
    ) {
        Text("Fotos", color = Color.White, fontSize = 26.sp, fontWeight = FontWeight.Bold,
            modifier = Modifier.padding(start = 14.dp, top = 6.dp, bottom = 14.dp))
        SideItem("Mediathek", selected == 0, onMediathek)
        SideItem("Alben", selected == 1, onAlben)
        Spacer(Modifier.height(20.dp))
        SideItem("Neu laden", false, onReload)
        SideItem("Einstellungen", false, onSettings)
    }
}

@Composable
fun Cell(cfg: Config, item: Item, fr: FocusRequester, onFocus: () -> Unit, onClick: () -> Unit) {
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
        if (item.video) {
            Text(
                "▶", color = Color.White, fontSize = 18.sp,
                modifier = Modifier.align(Alignment.BottomStart).padding(6.dp)
                    .background(Color(0x99000000)).padding(horizontal = 6.dp, vertical = 2.dp)
            )
        }
    }
}

@OptIn(ExperimentalAnimationApi::class)
@Composable
fun Viewer(cfg: Config, items: List<Item>, tracks: List<String>, startIndex: Int, startSlideshow: Boolean, onClose: (Int) -> Unit) {
    var index by remember { mutableStateOf(startIndex) }
    var slideshow by remember { mutableStateOf(startSlideshow) }
    var paused by remember { mutableStateOf(false) }
    var info by remember { mutableStateOf(true) }
    var status by remember { mutableStateOf<String?>(null) }
    var player by remember { mutableStateOf<ExoPlayer?>(null) }
    val focus = remember { FocusRequester() }
    val view = LocalView.current
    val ctx = LocalContext.current
    val item = items[index.coerceIn(0, items.size - 1)]

    val music = remember { mutableStateOf<ExoPlayer?>(null) }
    val musicOn = slideshow && cfg.music && tracks.isNotEmpty()
    DisposableEffect(musicOn) {
        var m: ExoPlayer? = null
        if (musicOn) {
            m = ExoPlayer.Builder(ctx).build().apply {
                setMediaItems(tracks.shuffled().map { MediaItem.fromUri(it) })
                repeatMode = Player.REPEAT_MODE_ALL
                volume = 0.6f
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
    BackHandler { onClose(index) }
    LaunchedEffect(Unit) { focus.requestFocus() }

    // Automatischer Wechsel nur bei Fotos; Videos melden ihr Ende selbst.
    LaunchedEffect(index, slideshow, paused) {
        if (slideshow && !paused && !item.video) {
            delay(cfg.intervalSec * 1000L)
            index = (index + 1) % items.size
        }
    }
    // Datum nach dem Wechsel kurz einblenden.
    LaunchedEffect(index, info) {
        if (info) {
            delay(4000)
            info = false
        }
    }
    LaunchedEffect(status) {
        if (status != null) {
            delay(2000)
            status = null
        }
    }
    // Die nächsten Fotos vorladen.
    LaunchedEffect(index) {
        for (d in 1..2) {
            val n = items.getOrNull(index + d) ?: continue
            if (!n.video) {
                ctx.imageLoader.enqueue(ImageRequest.Builder(ctx).data(Api.view(cfg, n.id)).build())
            }
        }
    }

    fun go(delta: Int) {
        val n = index + delta
        if (n in items.indices) {
            index = n
            info = true
        }
    }

    Box(
        Modifier
            .fillMaxSize()
            .background(Color.Black)
            .focusRequester(focus)
            .focusable()
            .onPreviewKeyEvent { ev ->
                if (ev.type != KeyEventType.KeyDown) return@onPreviewKeyEvent false
                when (ev.key) {
                    Key.DirectionLeft, Key.MediaPrevious -> { go(-1); true }
                    Key.DirectionRight, Key.MediaNext -> { go(1); true }
                    Key.DirectionUp -> { info = !info; true }
                    Key.DirectionDown -> {
                        slideshow = !slideshow
                        paused = false
                        status = if (slideshow) "Diashow an" else "Diashow aus"
                        true
                    }
                    Key.DirectionCenter, Key.Enter, Key.MediaPlayPause, Key.MediaPlay, Key.MediaPause -> {
                        val p = player
                        if (item.video && p != null) {
                            p.playWhenReady = !p.playWhenReady
                        } else if (slideshow) {
                            paused = !paused
                            status = if (paused) "Pause" else "Weiter"
                        } else {
                            info = !info
                        }
                        true
                    }
                    Key.MediaFastForward -> { player?.seekForward(); true }
                    Key.MediaRewind -> { player?.seekBack(); true }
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
                    onPlayer = { player = it },
                    onEnded = { if (slideshow) index = (index + 1) % items.size }
                )
            } else {
                AsyncImage(
                    model = ImageRequest.Builder(ctx).data(Api.view(cfg, cur.id)).build(),
                    contentDescription = null,
                    contentScale = ContentScale.Fit,
                    modifier = Modifier.fillMaxSize()
                )
            }
        }

        if (info || status != null) {
            Box(
                Modifier.align(Alignment.BottomStart).fillMaxWidth()
                    .background(Brush.verticalGradient(listOf(Color.Transparent, Color(0xCC000000))))
                    .padding(32.dp)
            ) {
                Column {
                    Text(formatDate(item.ts), color = Color.White, fontSize = 22.sp)
                    Text(
                        "${index + 1} / ${items.size}" + (status?.let { " · $it" } ?: if (slideshow) " · Diashow" else ""),
                        color = Color.LightGray, fontSize = 16.sp
                    )
                }
            }
        }
    }
}

@Composable
fun VideoPage(url: String, onPlayer: (ExoPlayer?) -> Unit, onEnded: () -> Unit) {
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
