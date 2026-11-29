# Hengen Fotos – Android-TV-App für die Shield

Zeigt alle Fotos und Videos der 5-TB-Platte (über den Foto-Server im Platten-Werkzeug) als Kacheln nach Monat,
mit Vollbild, Video-Wiedergabe und Diashow.

## Bauen und installieren (einmalig, am Mac)
1. Android Studio öffnen → *Open* → diesen Ordner `shield_fotos` wählen. Beim ersten Öffnen lädt Android Studio alles nach (Gradle-Sync, ein paar Minuten).
2. Shield: *Einstellungen → Geräteeinstellungen → Info → Build* 7x antippen (Entwickleroptionen), dann *Entwickleroptionen → USB-Debugging / Netzwerk-Debugging* einschalten. Die IP der Shield steht unter *Info → Status*.
3. Terminal am Mac: `adb connect <IP-der-Shield>:5555` (die Shield fragt nach Erlaubnis → „Immer zulassen").
4. In Android Studio oben die Shield als Gerät wählen und auf ▶ (Run) klicken. Die App „Hengen Fotos" erscheint dann auf der Shield-Startseite.

## Bedienung (Fernbedienung)
- Kacheln: Pfeiltasten wählen, **OK** öffnet im Vollbild. Oben: *Diashow*, *Neu laden*, *Einstellungen*.
- Vollbild: **links/rechts** vorheriges/nächstes, **hoch** Datum ein/aus, **runter** Diashow an/aus,
  **OK** Pause/Weiter (bei Video: Play/Pause), **Zurück** schließt.
- Diashow: Fotos nach der eingestellten Zeit (Einstellungen), Videos spielen bis zum Ende, danach geht es weiter.

## Einstellungen
Server-Adresse `http://192.168.0.216:8120` und der Foto-Token (steht in den Optionen des Platten-Werkzeugs, `foto_token`).
Optional: Datei `app/src/main/assets/defaults.properties` mit `url=` und `token=` vorbelegen (nicht ins Git einchecken).

## Diashow, Übergänge, Musik, Hintergrund

- Diashow eines einzelnen Albums: Album-Kachel mit OK **lange drücken** (oder Album öffnen und „Diashow").
- Übergang (Überblenden, Schieben, Zoom, Zufällig, Hart) und Musik an/aus: Einstellungen.
- Musik: Audiodateien (mp3, m4a, flac …) in den Ordner `Musik` auf der 5 TB legen (Freigabe „Medien" am Lenovo). Sie laufen gemischt während der Diashow und pausieren bei Videos.
- Hintergrund: Standard ist ein dunkler Farbverlauf, der sehr langsam die Farbe wechselt (wie ein Glass-Launcher); in den Einstellungen auf Dunkelgrau umstellbar.
- Videos puffern bis zu 3 Minuten bzw. 160 MB voraus.

## Weitere Funktionen

- **Favoriten:** im Vollbild „hoch" drücken (♥); Ansicht „Favoriten" in der Seitenleiste. Gespeichert auf dem Server.
- **Rückblick:** Fotos von „heute vor x Jahren". **Zuletzt hinzugefügt:** die 300 neuesten Dateien. **Suche:** Albumname, Ort (aus GPS-Daten, per OpenStreetMap) oder Monat/Jahr.
- **Zufalls-Diashow:** Seitenleiste. Duplikate (gleiche Datei in mehreren Sicherungen) blendet der Server aus.
- **Merkt sich die letzte Ansicht.**
- **Bildschirmschoner:** Shield-Einstellungen → Gerät → Bildschirmschoner → „Hengen Fotos".
- **Start per Link (Home Assistant):** `hengenfotos://slideshow?mode=random|fav|memories|recent|album&album=Name`
  z. B. `remote.turn_on` mit `activity: "hengenfotos://slideshow?mode=random"`.

## 0.10: Neu
- Albumnamen gekürzt (nur letzter Ordner, bei Doppelten "Eltern · Name")
- Jahres-Schnellwahl in "Alle Fotos"
- Video: Pfeile links/rechts = ∓10 s, Fortschrittsbalken, Position wird bei langen Videos gemerkt
- OK = Details (Dateiname, Ordner, Größe, Kamera); OK lange drücken / Menü = Favorit, Details, Papierkorb
- Diashow: Zoom/Schwenk, Uhr + Wetter, abends leisere Musik, Screenshots/Dokumente werden übersprungen
- Papierkorb: Dateien auf der 5-TB-Platte wandern nach _Papierkorb/Fotos-App, nach 30 Tagen gelöscht (WD: nur lesbar)
