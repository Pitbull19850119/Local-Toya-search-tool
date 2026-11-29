package de.hengen.shieldfotos

import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.graphics.Color
import android.os.Handler
import android.os.Looper
import android.service.dreams.DreamService
import android.view.ViewGroup
import android.widget.FrameLayout
import android.widget.ImageView
import kotlin.concurrent.thread

/** Bildschirmschoner: zeigt zufällige Fotos mit weichem Überblenden (Shield: Einstellungen → Bildschirmschoner). */
class FotoDream : DreamService() {
    private val handler = Handler(Looper.getMainLooper())
    private var ids: List<String> = emptyList()
    private var pos = 0
    private var running = false
    private var front = true
    private lateinit var a: ImageView
    private lateinit var b: ImageView
    private lateinit var cfg: Config

    override fun onAttachedToWindow() {
        super.onAttachedToWindow()
        isInteractive = false
        isFullscreen = true
        cfg = Config(this)
        val root = FrameLayout(this)
        root.setBackgroundColor(Color.BLACK)
        fun iv() = ImageView(this).apply {
            scaleType = ImageView.ScaleType.FIT_CENTER
            alpha = 0f
            layoutParams = FrameLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT)
        }
        a = iv()
        b = iv()
        root.addView(a)
        root.addView(b)
        setContentView(root)
    }

    override fun onDreamingStarted() {
        super.onDreamingStarted()
        running = true
        if (!cfg.ready) return
        thread {
            try {
                ids = Api.fetchIndex(cfg).filter { !it.video && !it.hide }.map { it.id }.shuffled()
            } catch (_: Exception) {
                ids = emptyList()
            }
            handler.post { next() }
        }
    }

    override fun onDreamingStopped() {
        running = false
        handler.removeCallbacksAndMessages(null)
        super.onDreamingStopped()
    }

    private fun next() {
        if (!running || ids.isEmpty()) return
        val id = ids[pos++ % ids.size]
        thread {
            var bmp: Bitmap? = null
            try {
                val data = Api.bytes(Api.view(cfg, id))
                if (data != null) bmp = BitmapFactory.decodeByteArray(data, 0, data.size)
            } catch (_: Exception) {
            }
            handler.post {
                if (!running) return@post
                if (bmp != null) show(bmp)
                handler.postDelayed({ next() }, if (bmp != null) cfg.intervalSec * 1000L + 2000L else 500L)
            }
        }
    }

    private fun show(bmp: Bitmap) {
        val inView = if (front) a else b
        val outView = if (front) b else a
        inView.setImageBitmap(bmp)
        inView.animate().alpha(1f).setDuration(1500).start()
        outView.animate().alpha(0f).setDuration(1500).start()
        front = !front
    }
}
