# Dynamic Island per Windows e Linux

[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Installer Windows](https://img.shields.io/badge/Download-Installer%20Windows-2ea44f?logo=windows)](https://github.com/Lore11-P/dynamic-island-windows/releases/latest)

Una Dynamic Island in stile iPhone per il desktop, scritta in Python con PySide6:
un widget flottante sempre in alto, senza cornice, che mostra musica, download,
agenti di coding, file e stato del sistema. Funziona su Windows e Linux (X11).

![Anteprima](docs/preview.png)

## Cosa fa

- **Musica** — legge i controlli multimediali di Windows (Spotify, browser, VLC,
  Media Player…), mostra copertina, titolo, artista, barra di avanzamento lineare
  e i pulsanti precedente / play-pausa / successivo.
- **Testi sincronizzati** — la riga corrente del brano sotto titolo e artista, da
  LRCLIB, con cache locale delle ultime 100 tracce; si disattiva dalle impostazioni.
- **Download** — file in download nella cartella Download, aggiornamenti Steam e
  download di Chrome / Edge / Brave con percentuale, MB scaricati, totale e velocità.
- **Agenti** — sessioni OpenCode attive e subagenti, con attività corrente, todo e
  tempo trascorso.
- **Mappa del lavoro** — una mappa radiale della chat scelta, OpenCode, Claude
  Code, Codex o Cursor: stazioni per tu, modello, file, terminale, rete, agenti,
  skill e memoria, con impulsi, rotta recente, feed e anello del contesto. Si apre
  da «Mappa del lavoro» sotto il calendario, dal menu della tray o con
  `python -m dynamic_island --map`; nella mappa si sceglie la chat, si filtra per
  sorgente, oppure «Automatica» segue l'ultima chat attiva.
- **Subagenti** — cliccando la sezione Agenti o la stazione Agenti nella mappa si
  apre l'elenco dei subagenti con lo stato e l'attività corrente di ciascuno:
  per OpenCode la sessione figlia e l'ultimo tool, per Claude Code e Codex la
  chiamata Task/spawn con descrizione e stato.
- **Timer** — countdown con preset 5/10/25/45 minuti, Pomodoro 25/5 e cronometro;
  fino a 4 timer attivi, persistiti, con notifica e beep alla fine.
- **Appunti** — cronologia opt-in di testo, immagini e file con ricerca, pin ed
  eliminazione; resta sul PC, non è cifrata e i gestori di password sono esclusi.
- **File** — trascini un file sull'isola e resta lì: anteprima, dimensione,
  apertura, rimozione e trascinamento fuori verso Explorer.
- **Conversione file** — ruota radiale per scegliere il formato: immagini, documenti
  (LibreOffice), audio/video (FFmpeg), ebook, modelli 3D e RAW.
- **Modalità concentrazione** — l'isola sparisce del tutto (niente hover, niente
  notifiche) e si riattiva solo dal menu della tray; resta attiva anche dopo un
  riavvio.
- **Limiti OpenCode** — consumo della quota OpenCode Go (5 ore, settimana, mese) e
  budget del workspace Console.
- **Quote AI** — consumo di Codex, Claude e Cursor dai dati locali, più i limiti
  OpenCode già presenti; nessuna chiamata esterna.
- **Ora e calendario** — orologio, data in italiano e mini calendario del mese con
  oggi evidenziato, più il tempo di attività del PC.
- **Eventi calendario** — i prossimi eventi da un file `.ics` o URL, con ricorrenze
  giornaliere/settimanali semplici e link di partecipazione.
- **Meteo** — temperatura, condizioni e città sotto il calendario (Open-Meteo).
- **Batteria e volume** — percentuale e stato di carica nel pannello; HUD del
  volume di sistema quando cambia. La luminosità non è disponibile.
- **Notifiche Windows** — cronologia in sola lettura dal database locale, toast per
  le nuove e apertura dell'app; niente risposta inline o dismiss.
- **Processi** — i 10 processi più attivi, ordinabili per CPU, RAM, GPU o rete,
  con il numero totale di processi e la velocità di rete complessiva.
- **Sistema** — uso di CPU, GPU e RAM, spazio libero del disco di sistema e
  temperatura GPU e (opzionale su Windows) CPU.
- **Bluetooth** — dispositivi connessi e notifiche di connessione/disconnessione.
- **Approvazioni agenti** — server solo su `127.0.0.1`: Consenti / Nega / Nega
  tutte per Claude Code (hook con backup) e OpenCode 2.x (plugin server V2
  nativo con fallback al prompt OpenCode); lo script V1 resta per OpenCode 1.x.
- **Animazioni** — molle smorzate, timer preciso a 8 ms, fade morbidi; passando il
  cursore compaiono solo le icone delle attività in corso, il pannello completo si
  apre al click.
- **Auto-hide** — si nasconde dopo un timeout configurabile e riappare portando il
  cursore in alto al centro.
- **Screenshot, OCR e registrazione** — PNG dello schermo, OCR su Windows con copia
  opzionale, registrazione video con ffmpeg (solo video, cap 2 GiB).
- **Telefono** — pagina LAN temporanea con QR per inviare o scaricare file dalla
  shelf; HTTP con token (non cifrato), 10 minuti, solo a finestra aperta.
- **Record Wall** — muro dei dischi nativo (QPainter, niente web view) con
  sorgente **Sonora (Navidrome)** o **Spotify**: pulsante **Record wall** al
  centro dell'isola e pannello completo che si apre **sotto la pillola**, con
  copertine, lista brani, giradischi e puntina trascinabile. Puoi anche
  **trascinare una copertina o il disco grande sul piatto** per metterlo in
  riproduzione. Con Spotify mostra gli album salvati e apre album/brani
  nell'app Spotify.
- **Comandi** — barra filtrabile con `Ctrl+Alt+Space` su Windows (o dal menu),
  scorciatoia configurabile.
- **Impostazioni** — finestra GUI con temi Notte / Chiaro / Vetro e lingua
  italiano / inglese; molte voci dei provider richiedono un riavvio.
- **Aggiornamenti e installer** — controllo delle release GitHub, download HTTPS
  verificato SHA-256 e Mark-of-the-Web; installer Windows per-utente da
  `packaging/build.ps1`, non firmato (SmartScreen può avvisare).

OCR, registrazione, notifiche Windows, HUD del volume e hotkey globale sono solo
Windows; altrove le sezioni restano vuote o disattivate.

## Record Wall

![Record Wall](docs/recordwall.png)

Il **Record Wall** è un pannello nativo PySide6 che si apre sotto la pillola
dell'isola, senza finestre separate. Mostra le copertine della libreria scelta
(Sonora/Navidrome o Spotify), la lista brani e un giradischi con puntina
trascinabile. Puoi cliccare un disco oppure **trascinarlo sul piatto**; il
pulsante **Record wall** chiude o riapre il pannello e un clic fuori dall'isola
chiude tutto.

## Requisiti

- Windows 10 o 11, oppure Linux con X11 (Wayland: funzioni limitate)
- Python 3.11+ (testato con 3.14)
- PySide6 6.12, Pillow, psutil, pypdf, pypandoc, trimesh, rawpy, `qrcode` e
  `tzdata` (installati da `requirements.txt`)
- Su Windows: `pycaw` per il volume e i pacchetti `winrt-*` per l'OCR
  (`Windows.Media.Ocr`)
- **Opzionale** — LibreOffice per convertire i documenti con il layout intatto
- **Opzionale** — FFmpeg nel `PATH` per audio/video e per la registrazione dello
  schermo
- **Opzionale** — estensione Chrome per la percentuale dei download del browser
- **Opzionale** — helper con privilegi elevati per la temperatura della CPU (solo Windows)
- Per GPU e temperatura GPU serve una scheda **NVIDIA** con `nvidia-smi` nel `PATH`
- Su Linux: `playerctl` per la musica, `bluetoothctl` (BlueZ) per il Bluetooth
- Per creare l'installer: PyInstaller **6.22.3** (build-time, non è una
  dipendenza dell'app) e Inno Setup **6.7.3+**.

## Installazione

### Installer Windows (.exe)

[**Scarica DynamicIsland-1.0.0-setup.exe**](https://github.com/Lore11-P/dynamic-island-windows/releases/latest)
(installer per-utente, non richiede privilegi di amministratore).

1. Scarica `DynamicIsland-1.0.0-setup.exe` dalla release **v1.0.0**.
2. Aprilo. Windows mostrerà **“Windows ha protetto il PC”**: è normale perché
   l'installer **non è firmato digitalmente**. Non abbiamo il budget per un
   certificato di code signing Microsoft (circa 100 €/anno), quindi SmartScreen
   non può verificare l'editore. Clicca **Ulteriori informazioni → Esegui
   comunque** solo se hai scaricato il file da questa release ufficiale.
3. Verifica il file prima di eseguirlo:

```powershell
Get-FileHash .\DynamicIsland-1.0.0-setup.exe -Algorithm SHA256
```

L'hash della release **v1.0.0** è:

```text
72b5af3db965bfb55a8b9f3f5e62967c08a3d97710aa3e49baf84bdb772d2fe9
```

Trovi anche `DynamicIsland-1.0.0-setup.exe.sha256` nella release. L'installer
copia l'app in `%LOCALAPPDATA%\Programs\Dynamic Island`, crea la voce in
**App e funzioni**, il collegamento nel menu Start e il disinstallatore; non
tocca le impostazioni in `%APPDATA%\DynamicIsland`.

### 1. Requisiti di base

- Windows 10 o 11 aggiornato
- Python 3.11 o superiore nel `PATH` (`python --version`)
- Git, oppure scarica lo ZIP del repository da GitHub

### 2. Clona e installa

```powershell
git clone https://github.com/Lore11-P/dynamic-island-windows.git
cd dynamic-island-windows
.\install.ps1
```

`install.ps1` crea la virtualenv `.venv` e installa `requirements.txt`
(PySide6, Pillow, psutil, pypdf, pypandoc, trimesh, rawpy, qrcode, tzdata,
pycaw e winrt-* su Windows…).

Se PowerShell blocca l'esecuzione dello script:

```powershell
powershell -ExecutionPolicy Bypass -File .\install.ps1
```

### 3. Avvia

```powershell
.\run.bat
```

L'isola compare in alto al centro. Per vedere la console durante lo sviluppo:

```powershell
.\.venv\Scripts\python.exe -m dynamic_island
```

Per provare l'interfaccia con dati finti:

```powershell
.\run.bat --demo
```

### 4. Componenti opzionali

- **LibreOffice** — conversioni di documenti con layout intatto
- **FFmpeg** nel `PATH` — conversioni audio/video e registrazione dello schermo
- **Estensione Chrome** — percentuale dei download del browser (vedi sotto)
- **Helper temperatura CPU** — temperatura della CPU (vedi sotto)
- **Plugin OpenCode 2.x** — approvazioni nell'isola: aggiungi il percorso
  assoluto di `plugins/opencode-v2` alla chiave `plugins` in
  `~/.config/opencode/opencode.json` e ricarica OpenCode. Dettagli e fallback in
  [`plugins/opencode-v2/README.md`](plugins/opencode-v2/README.md).

### 5. Avvio automatico

Menu dell'icona nella tray → **Avvia all'accensione**.

### 6. Aggiornare

Da sorgente:

```powershell
git pull
.\install.ps1
```

Su Linux: `git pull && ./install.sh`.

Nella build installata: tray → **Controlla aggiornamenti…** (o il controllo
automatico ogni 12 ore). L'aggiornamento automatico richiede una release GitHub
con un asset il cui nome contiene `setup` o `install` e termina in `.exe`
(preferito) o `.msi`, più un digest SHA-256; senza questi dati l'app apre la
pagina delle release invece di scaricare. L'installer non è firmato: Windows può
mostrare SmartScreen.

### 7. Build e installer

```powershell
.\packaging\build.ps1
```

Lo script crea la one-folder PyInstaller e l'installer per-utente Inno Setup:

- `dist\DynamicIsland\DynamicIsland.exe`
- `dist\DynamicIsland-1.0.0-setup.exe` (versione da `dynamic_island\version.py`)

Servono PyInstaller 6.22.3 (installato dallo script) e Inno Setup 6.7.3+.
La build **non è firmata**: SmartScreen mostrerà l'avviso anche sul file
`setup.exe`. Non abbiamo il budget per un certificato di code signing Microsoft
(circa 100 €/anno); per una release pubblica ampia va firmata con un
certificato Authenticode/EV. Pubblica l'asset con nome
`DynamicIsland-<versione>-setup.exe` e il relativo `.sha256`.
Dettagli in [`packaging/README.md`](packaging/README.md).

## Linux

Serve **glibc ≥ 2.34**: Ubuntu 22.04+ / Debian 12+ (su ARM64: Ubuntu 24.04+).
Le wheel di PySide6 6.12 non esistono per distribuzioni più vecchie.

### Dipendenze di sistema (Debian/Ubuntu)

```bash
sudo apt install python3 python3-venv python3-pip \
  libxcb-cursor0 libxkbcommon-x11-0 libxcb-icccm4 libxcb-image0 \
  libxcb-keysyms1 libxcb-render-util0 libxcb-shape0 libxcb-xinerama0 \
  libxcb-randr0 libxcb-xfixes0 libxcb-sync1 libxcb-xkb1 libxcb-util1 \
  libx11-xcb1 libfontconfig1 libxrender1 libgl1 xdg-utils \
  playerctl bluez
sudo systemctl enable --now bluetooth
```

Per la tray su GNOME serve l'estensione **AppIndicator**
(`sudo apt install gnome-shell-extension-appindicator`, poi riattivala).
Senza tray puoi usare il menu col **tasto destro sull'isola** oppure
`pkill -f dynamic_island`.

### Installa e avvia

```bash
cd dynamic-island-windows
./install.sh
./run.sh
```

Se `./install.sh` dà "Permission denied": `bash install.sh`. Con
`./run.sh --demo` si parte con dati finti. Per staccare l'isola dal terminale:
`setsid ./run.sh`.

### Wayland

Su Wayland il compositore ignora sempre-in-alto, posizione e maschera dei click.
L'app forza automaticamente il backend **xcb** (XWayland) quando `DISPLAY` è
disponibile; per farlo a mano: `QT_QPA_PLATFORM=xcb ./run.sh`.

### Cosa cambia su Linux

- **Musica** — via MPRIS con `playerctl` (Spotify, browser, VLC…).
- **Bluetooth** — via `bluetoothctl` (BlueZ).
- **Temperatura CPU** — letta da `/sys/class/hwmon` o `/sys/class/thermal`:
  nessun helper elevato, la voce nel menu non serve.
- **Download** — cartella XDG (`~/Scaricati` o `~/Downloads`), Chrome / Chromium /
  Edge / Brave e Steam (`~/.steam`, `~/.local/share/Steam`, flatpak, snap).
- **Disco** — spazio libero di `/` invece di `C:`.
- **Avvio automatico** — `~/.config/autostart/dynamic-island.desktop`, creato al
  primo avvio (`autostart: true`); disattivalo dal menu se non lo vuoi.
- **Finestra** — su X11 sempre in alto e click-through; “Nascondi a schermo
  intero” e la chiusura al click fuori sono solo Windows.
- **Estensione Chrome** — identica a Windows (la pagina `chrome://extensions` va
  aperta a mano).
- **Nuove sezioni** — appunti, timer, testi, batteria, quote, calendario,
  approvazioni e telefono funzionano anche su Linux; OCR, registrazione,
  notifiche, HUD del volume e hotkey globale sono solo Windows.

## Uso

L'isola parte in alto al centro. Porta il cursore nella zona in alto per farla
comparire; passa sopra per vedere le icone delle attività, clicca per aprire il
pannello completo.

Il pannello si apre **in orizzontale**, su quattro colonne: a sinistra ora, data,
calendario, eventi ICS, meteo e file; al centro musica (con i testi), download e
agenti; poi sistema, batteria, quote AI, OpenCode, Bluetooth e Approvazioni; a
destra i processi. Se una colonna è vuota viene nascosta e il pannello si
restringe. Non allunga l'isola verso il basso. Nella colonna **Processi** clicca
CPU, RAM, GPU o Rete per cambiare l'ordinamento.

Sotto il calendario compaiono anche i prossimi eventi del calendario ICS e i link
**Appunti** (se attivo) e **Timer**; nella colonna Sistema il link **Approvazioni**
mostra quante richieste sono in attesa. I testi sincronizzati prendono il posto
dell'album sotto il brano quando la riga corrente è disponibile.

La **mappa del lavoro** si apre dal link sotto il calendario, dal menu della tray
o con `python -m dynamic_island --map`. È una vista a pannello intero: la colonna
destra elenca le chat recenti di OpenCode, Claude Code, Codex e Cursor; il chip
«Tutte» cicla il filtro per sorgente. Clicca una chat per fissarla oppure
«Automatica» per seguire l'ultima chat attiva. «Indietro» torna al pannello
normale; la scelta resta anche dopo un riavvio.

Cliccando la sezione **Agenti** nel pannello o la stazione **Agenti** nella mappa,
la colonna destra diventa **Subagenti**: per ognuno mostra agente, attività
corrente e tempo. «‹ Chat» torna all'elenco delle chat.

Dal menu dell'icona nella tray:

- Impostazioni…
- Appunti… (solo se attivato)
- Timer…
- Notifiche…
- Approvazioni… (con il conteggio delle richieste)
- Screenshot
- Registra schermo / Ferma registrazione
- Telefono…
- Record Wall…
- Comandi… (`Ctrl+Alt+Space`)
- Mostra / Nascondi
- Espandi / Comprimi
- Mappa del lavoro
- Modalità concentrazione
- Nascondi a schermo intero
- Nascondi dopo (30 s, 1 min, 2 min, 5 min, mai)
- Avvia all'accensione
- Sposta sul monitor attivo
- Aggiungi file… / Svuota file
- Prova notifica
- Estensione Chrome…
- Temperatura CPU…
- Controlla aggiornamenti… / Aggiorna a v…
- Esci

Nel pannello espanso il pulsante **Record wall** apre il pannello completo
sotto la pillola dell'isola, con copertine, lista brani, giradischi e puntina.
Puoi **cliccare o trascinare** una copertina (o il disco grande) sul piatto.
Un clic **fuori dall'isola** chiude il Record Wall e l'isola; in alternativa
**Chiudi** (o Esc) torna alla pillola.

`Ctrl+Alt+Space` apre la barra dei comandi su Windows; su Linux il tasto globale
non viene registrato e la barra si apre dal menu. Digita per filtrare, Invio
esegue, Esc chiude; la scorciatoia si cambia in **Impostazioni → Contenuti**.

Le **Impostazioni** si aprono dal tray o dalla barra. Il tema si applica subito;
la lingua viene applicata completamente al prossimo avvio, mentre molte voci dei
provider (notifiche, appunti, timer, testi, batteria, volume, quote, calendario,
approvazioni) richiedono comunque il riavvio. Nella finestra trovi anche porta e
timeout delle approvazioni, FPS di registrazione e copia OCR.

Gli **Appunti** sono opt-in: si attivano in **Impostazioni → Pannello → Appunti**.
La cronologia resta in `%LOCALAPPDATA%\DynamicIsland` (Linux:
`~/.local/share/dynamic-island`), non è cifrata e i gestori di password sono
esclusi; dalla finestra puoi cercare, fissare, copiare ed eliminare.

Le **Approvazioni** si aprono da sole su una nuova richiesta; in modalità
concentrazione la finestra non ruba il focus. Mostra comando, `cwd` e dettagli,
con Consenti / Nega / Nega tutte. Per Claude Code installa l'hook da
**Impostazioni → Approvazioni → Hook Claude Code** (scrive
`~/.claude/settings.json` con backup) e riavvia Claude Code. Per OpenCode 2.x
aggiungi la cartella `plugins/opencode-v2` alla chiave `plugins` della config
globale (`~/.config/opencode/opencode.json`); per OpenCode 1.x resta lo script
legacy `scripts/opencode_approval_plugin.js`. Se l'isola è chiusa o non
risponde, OpenCode mostra il proprio prompt.

**Telefono…** apre una finestra con QR e link: stessa Wi-Fi, server attivo solo
mentre la finestra è aperta, link valido 10 minuti; la connessione è HTTP e non
cifrata. I file caricati finiscono nella shelf.

**Screenshot** salva un PNG in Immagini/DynamicIsland (o nella cartella
temporanea) e nasconde l'isola per un attimo; l'OCR è disponibile su Windows.
**Registra schermo** usa ffmpeg e salva un MP4 in Video/DynamicIsland, solo video.

## Estensione Chrome (percentuale download)

Chrome non scrive la percentuale dei download in corso su disco: la tiene in
memoria e la salva solo a download finito. Per questo l'isola include una piccola
estensione che legge `chrome.downloads` e invia i dati all'isola su
`127.0.0.1:8765`.

1. Menu dell'isola → **Estensione Chrome…**
2. In `chrome://extensions` attiva **Modalità sviluppatore**
3. **Carica estensione non pacchettizzata** → cartella `extension`

Funziona anche su Edge (`edge://extensions`) e Brave (`brave://extensions`).
Istruzioni complete in [`extension/README.md`](extension/README.md).

Senza estensione l'isola mostra comunque una barra animata con MB e velocità.
Il bridge accetta solo richieste JSON provenienti da estensioni Chrome/Edge/Brave:
le normali pagine web non possono inviare download finti.

## Temperatura CPU

Windows espone la temperatura della CPU solo ai processi elevati. L'isola legge il
valore da `%TEMP%\DynamicIsland\cpu_temp.txt`, scritto da un piccolo helper
PowerShell avviato con un'attività pianificata.

1. Menu dell'isola → **Temperatura CPU…**
2. Approva il prompt di Windows (UAC)

L'attività `DynamicIslandCpuTemp` parte all'accesso e aggiorna il file ogni 3
secondi. Lo script viene copiato in `%ProgramData%\DynamicIsland` con permessi di
sola lettura per l'utente, così l'attività elevata non esegue un file modificabile
dalla cartella del progetto. La temperatura della GPU invece arriva da
`nvidia-smi` senza privilegi.

Su **Linux** non serve nulla: la temperatura viene letta automaticamente da
`/sys/class/hwmon` (coretemp, k10temp, zenpower) o `/sys/class/thermal`.

## Configurazione

Il file di configurazione è `%APPDATA%\DynamicIsland\config.json` su Windows e
`~/.config/dynamic-island/config.json` su Linux. Viene creato al primo avvio e
modificato dal menu della tray; si può anche modificare a mano.

| Chiave | Default | Significato |
| --- | --- | --- |
| `top_offset` | `10` | Distanza dal bordo superiore |
| `hide_fullscreen` | `true` | Nasconde l'isola a schermo intero |
| `auto_hide_ms` | `60000` | Auto-hide dopo N ms (`0` = mai) |
| `focus_mode` | `false` | Isola nascosta finché non la riattivi dal menu |
| `theme` | `"notte"` | Tema: `notte`, `chiaro` o `vetro` |
| `language` | `"it"` | Lingua: `it` o `en` |
| `hover_expand_ms` | `160` | Ritardo prima delle icone in hover |
| `hover_collapse_ms` | `480` | Ritardo prima di richiudere |
| `hotzone_px` | `10` | Altezza della zona attiva in alto |
| `hotzone_half_width` | `300` | Larghezza della zona attiva |
| `peek_ms` | `3000` | Durata della comparsa rapida |
| `notification_ms` | `3000` | Durata delle notifiche |
| `show_downloads` | `true` | Mostra i download |
| `show_steam` | `true` | Mostra gli aggiornamenti Steam |
| `show_agents` | `true` | Mostra gli agenti OpenCode |
| `show_external_agents` | `true` | Mostra agenti esterni (Claude Code, Codex…) |
| `show_workmap` | `true` | Mostra la mappa del lavoro OpenCode |
| `workmap_session` | `""` | Chat mostrata dalla mappa (OpenCode/Claude/Codex/Cursor); vuoto = automatica |
| `workmap_poll_ms` | `1500` | Ogni quanto la mappa rilegge la chat |
| `show_bluetooth` | `true` | Mostra il Bluetooth |
| `show_opencode` | `true` | Mostra i limiti OpenCode Go |
| `show_system` | `true` | Mostra CPU, GPU e RAM |
| `show_processes` | `true` | Mostra la colonna dei processi |
| `show_weather` | `true` | Mostra il meteo sotto il calendario |
| `weather_city` | `""` | Città del meteo (vuoto = posizione approssimativa via IP) |
| `weather_lat` / `weather_lon` | `null` | Coordinate del meteo, se impostate |
| `weather_poll_ms` | `600000` | Ogni quanto aggiornare il meteo |
| `processes_poll_ms` | `2500` | Ogni quanto aggiornare CPU, RAM e rete dei processi |
| `processes_gpu_poll_ms` | `8000` | Ogni quanto aggiornare la GPU per processo (Windows) |
| `max_process_rows` | `10` | Processi visibili nella colonna |
| `max_download_rows` | `2` | Righe download visibili |
| `max_agent_rows` | `2` | Righe agenti visibili |
| `max_file_rows` | `4` | Righe file visibili |
| `max_files` | `20` | File massimi nella shelf |
| `max_bluetooth_rows` | `2` | Righe Bluetooth visibili |
| `show_notifications` | `true` | Mostra le notifiche Windows |
| `notification_rows` | `30` | Notifiche lette e mostrate |
| `notifications_poll_ms` | `3000` | Ogni quanto rileggere il database notifiche |
| `show_clipboard` | `false` | Attiva la cronologia appunti (opt-in) |
| `clipboard_poll_ms` | `800` | Ogni quanto controllare gli appunti |
| `clipboard_max` | `60` | Elementi massimi nella cronologia (i fissati restano) |
| `show_timers` | `true` | Mostra timer e link Timer |
| `show_lyrics` | `true` | Mostra i testi sincronizzati |
| `lyrics_poll_ms` | `700` | Intervallo del worker testi |
| `show_battery` | `true` | Mostra batteria e stato di carica |
| `power_poll_ms` | `10000` | Ogni quanto leggere la batteria |
| `show_volume_hud` | `true` | Mostra l'HUD del volume |
| `volume_poll_ms` | `250` | Ogni quanto leggere il volume |
| `show_quotas` | `true` | Mostra le quote Codex/Claude/Cursor |
| `quotas_poll_ms` | `60000` | Ogni quanto rileggere le quote |
| `show_calendar_events` | `true` | Mostra i prossimi eventi ICS |
| `calendar_ics` | `""` | File `.ics` o URL (vuoto = disattivato) |
| `calendar_poll_ms` | `300000` | Ogni quanto rileggere il calendario |
| `max_calendar_rows` | `3` | Eventi visibili |
| `show_approvals` | `true` | Mostra il link Approvazioni |
| `approvals_port` | `8766` | Porta locale del server approvazioni |
| `approvals_timeout_s` | `55` | Timeout server; il client si ferma prima (max ~49 s) |
| `auto_update_check` | `true` | Controlla gli aggiornamenti all'avvio |
| `update_check_hours` | `12` | Intervallo del controllo automatico |
| `command_hotkey` | `"ctrl+alt+space"` | Scorciatoia globale della barra comandi (Windows) |
| `record_fps` | `30` | FPS della registrazione (15/30/60) |
| `record_audio` | `false` | Accettato ma ignorato: la registrazione è solo video |
| `ocr_copy` | `false` | Copia negli appunti il testo OCR |
| `autostart` | `true` | Avvio automatico con il sistema |

I log sono in `%APPDATA%\DynamicIsland\island.log` su Windows e in
`~/.config/dynamic-island/island.log` su Linux.

## File temporanei

I file trascinati sull'isola vengono **copiati** nella cartella temporanea di
sistema (`%TEMP%\DynamicIsland\Shelf` su Windows, `/tmp/DynamicIsland/Shelf` su
Linux): l'originale resta dov'è. Le copie vengono cancellate allo spegnimento (e
al primo avvio dopo un riavvio), quindi la shelf è una memoria temporanea su disco,
non in RAM. Rimuovendo un file o svuotando la lista, la copia viene cancellata
subito.

## Struttura del progetto

```
dynamic_island/
  app.py              avvio, tray, server locale, aggiornamenti
  bridge.py           endpoint 127.0.0.1:8765 per l'estensione Chrome
  capture.py          screenshot, OCR Windows e registrazione ffmpeg
  config.py           percorsi e configurazione
  i18n.py             traduzioni IT/EN e nomi di mesi/giorni
  platform.py         differenze Windows/Linux (percorsi, boot, autostart, click)
  convert.py          motore di conversione (Pillow, LibreOffice, FFmpeg, …)
  icons.py            icone a linee disegnate con QPainter
  shelf.py            shelf temporanea dei file
  spring.py           molle e fade per le animazioni
  theme.py            temi Notte/Chiaro/Vetro, colori e font
  transfer.py         server LAN temporaneo per il telefono
  updater.py          controllo release GitHub e download verificato
  version.py          versione e repository delle release
  providers/
    hub.py            aggrega tutti i provider
    media.py          controlli multimediali Windows (SMTC)
    downloads.py      download locali, browser e Steam
    steam.py          manifest Steam
    activities.py     sessioni OpenCode
    external_agents.py agenti esterni
    workmap.py        mappa del lavoro della chat scelta
    bluetooth.py      dispositivi Bluetooth
    opencode_usage.py limiti OpenCode Go
    processes.py      processi per CPU, RAM, GPU e rete
    system.py         CPU, GPU, RAM e temperature
    weather.py        meteo da Open-Meteo
    clipboard.py      cronologia appunti (opt-in)
    timers.py         countdown, Pomodoro e cronometro
    lyrics.py         testi sincronizzati da LRCLIB
    power.py          batteria
    volume.py         volume di sistema (pycaw)
    notifications.py  cronologia notifiche Windows
    quotas.py         quote Codex, Claude e Cursor
    calendar.py       eventi da ICS locale o URL
    approvals.py      server locale delle approvazioni
  ui/
    island.py         widget principale
    wheel.py          ruota radiale di conversione
    art.py            cache copertine
    settings.py       finestra impostazioni
    dialogs.py        stile comune dei dialoghi
    clipboard.py      cronologia appunti
    timers.py         timer e Pomodoro
    notifications.py  cronologia notifiche
    approvals.py      richieste di approvazione
    command.py        barra comandi e hotkey globale
    transfer.py       finestra Telefono (QR e link)
    actions.py        screenshot, OCR e registrazione
  assets/kubai/       icone Kubai (MIT) per meteo e processi
extension/            estensione Chrome (bridge)
scripts/              helper PowerShell e hook di approvazione
packaging/            build PyInstaller e installer Inno Setup
run.sh / install.sh   avvio e installazione su Linux
docs/preview.png      anteprima
```

## Limiti noti

- **Download browser** — la percentuale richiede l'estensione: senza, Chrome non
  espone i byte totali finché il download non è finito.
- **Temperatura CPU** — su Windows serve l'helper elevato; senza, la riga CPU
  mostra solo la percentuale. Su Linux viene letta dai sensori di sistema.
- **GPU** — GPU e temperatura GPU arrivano da `nvidia-smi`: su schede non NVIDIA
  la voce resta vuota.
- **Steam** — gli aggiornamenti dipendono dai manifest locali di Steam.
- **Processi** — la GPU per processo arriva dai contatori di Windows; su Linux la
  colonna GPU resta a zero. La rete per processo è il numero di connessioni aperte:
  Windows non espone i byte per singolo processo senza driver o ETW; la velocità
  totale è nel fondo della colonna.
- **Meteo** — richiede Internet: Open-Meteo per i dati e, se `weather_city` è
  vuota, `ipapi.co` per la posizione approssimativa.
- **Wayland** — il compositore può ignorare sempre-in-alto e la maschera dei click:
  meglio X11.
- **Notifiche** — solo Windows e in sola lettura dal database locale: niente
  risposta inline, dismiss o modifica della cronologia; «Nascondi» vale solo nella
  vista. L'apertura dell'app richiede un AUMID valido.
- **Volume** — l'HUD copre solo il volume master via `pycaw`; la luminosità non è
  disponibile. Senza `pycaw` o endpoint audio l'HUD non compare.
- **Telefono** — HTTP sulla LAN, senza TLS; il token è nell'URL e il link scade
  dopo 10 minuti; il server vive solo con la finestra aperta. I download sono
  interi (niente Range) e gli upload sono limitati a 1 GiB. Il rilevamento LAN è
  IPv4 e può scegliere una VPN o un adattatore virtuale: l'indirizzo si cambia a
  mano dalla finestra. Senza `qrcode` resta il link.
- **OCR** — solo Windows, opzionale, con `Windows.Media.Ocr` e il language pack
  installato; limiti 64 MB / 32 MP. La copia negli appunti avviene solo con
  `ocr_copy`.
- **Registrazione** — solo Windows, con `ffmpeg` e `gdigrab`; è solo video
  (`record_audio` è ignorato), senza pausa, con cap 2 GiB. Un file parziale viene
  eliminato se lo stop non riesce.
- **Approvazioni** — l'hook Claude Code va installato dalle impostazioni (scrive
  `~/.claude/settings.json` con backup) e Claude Code va riavviato; nella build
  pacchettizzata l'installazione dell'hook è disattivata. Il plugin OpenCode 2.x
  è manuale (`plugins/opencode-v2` nella config globale); il vecchio script V1
  resta per OpenCode 1.x. Il server vive solo mentre l'app è aperta e il timeout
  effettivo è al massimo ~49 s perché il client si ferma prima. Se l'isola non
  risponde, il plugin lascia il prompt nativo di OpenCode (nessun auto-allow).
  Il token è leggibile da qualsiasi processo dello stesso utente: il modello di
  minaccia è locale, stesso utente.
- **Appunti** — opt-in, locali e non cifrati; l'esclusione dei gestori di password
  è best-effort (formati Windows e processo in primo piano, hint KDE su Linux).
  Il testo è limitato a 10.000 caratteri; le immagini sono PNG. I fissati
  sopravvivono a trim e svuotamento.
- **Record Wall** — richiede un server Sonora/Navidrome/Subsonic raggiungibile
  oppure un'app Spotify in Development Mode. Con Sonora l'URL può essere HTTP o
  HTTPS e il token è salvato in `%APPDATA%\DynamicIsland\recordwall.json`
  (solo server, utente, salt e token; mai la password). Con Spotify servono
  Spotify Premium, un Client ID e il Redirect URI
  `http://127.0.0.1:8888/callback`; vengono letti solo gli album salvati e
  l'audio resta nell'app Spotify (nessuno stream dentro l'isola). Il Client ID
  Spotify sta in `Desktop\API keys\spotify\api.txt`; i token OAuth sono in
  `tokens.dat` nella stessa cartella, cifrati con DPAPI e protetti da ACL solo
  per l'utente corrente e SYSTEM. La guida per leggere entrambi i file è in
  `Desktop\API keys\spotify\GUIDA.txt`. La puntina sceglie il brano, non i
  secondi: non c'è seek. Se il codec del file non è supportato da
  QtMultimedia, aggiungi la transcodifica lato Sonora. Il Record Wall si apre
  sotto la pillola dell'isola, senza finestre separate, dal pulsante **Record
  wall**; un clic fuori dall'isola lo chiude (e nasconde l'isola), mentre
  **Chiudi** o Esc torna alla pillola. La sorgente Sonora/Spotify si sceglie
  nell'header del pannello.
- **Calendario** — solo `RRULE` `DAILY`/`WEEKLY`; `BYDAY` non viene espanso (una
  sola occorrenza), `RECURRENCE-ID` non è supportato e `EXDATE` è basico. Orizzonte
  30 giorni, file fino a 5 MB, URL senza autenticazione. Gli alias `TZID` Windows
  sono parziali; un `TZID` sconosciuto ricade sull'ora locale. Su Windows serve
  `tzdata` (incluso nel pacchetto).
- **Aggiornamenti** — solo release GitHub, solo host GitHub in HTTPS; servono un
  asset con `setup`/`install` nel nome, estensione `.exe` o `.msi`, dimensione e
  digest SHA-256. Senza digest l'app apre la pagina delle release. L'installer è
  non firmato e SmartScreen può avvisare; non c'è installazione silenziosa. La
  prima release pubblica deve essere `v1.0.0`.
- **Installer** — build non firmata, installazione per-utente; SmartScreen può
  mostrare un avviso al primo avvio.
- **Impostazioni** — il tema si applica subito e la lingua completamente al
  riavvio; molte voci dei provider richiedono il riavvio, e porta/timeout delle
  approvazioni pure.
- **Quote** — leggono solo file e database locali; Codex e Claude analizzano gli
  ultimi 2 MB delle sessioni, Cursor dipende dalle chiavi `usage`/`quota`, e
  l'API OpenCode resta *experimental*.
- **Testi** — solo LRCLIB, solo testi sincronizzati; senza Internet o senza
  corrispondenza la riga sparisce. La cache tiene 100 tracce.
- **Hotkey** — solo Windows; se la registrazione fallisce resta attiva la
  scorciatoia precedente e compare un avviso nella tray. La barra resta
  disponibile dal menu.
- **Batteria** — su desktop senza batteria la riga non compare.
- **Mappa del lavoro** — legge i dati locali di OpenCode (`session_v2`), Claude
  Code (`~/.claude/projects`), Codex (`~/.codex/sessions`) e Cursor
  (`state.vscdb`): le chat recenti sono le prime 9-12 per sorgente, e le conte dei
  tool coprono fino a 2000 chiamate recenti della chat scelta. Con un database
  OpenCode v1 la mappa OpenCode resta vuota e le altre sorgenti funzionano come
  prima.
- **Subagenti** — per OpenCode l'elenco legge le sessioni figlie e il loro ultimo
  tool. Per Claude Code e Codex mostra le chiamate Task/spawn con descrizione e
  stato: l'attività interna del subagente non è esposta dai rispettivi file.

## Privacy

Tutto gira in locale; questi sono i soli flussi di dati e le porte da conoscere:

- **Meteo** — Open-Meteo per i dati; se `weather_city` è vuota, `ipapi.co` ricava
  la posizione approssimativa.
- **Testi** — LRCLIB riceve titolo, artista e durata del brano; la cache resta in
  `lyrics.json`.
- **Calendario** — se `calendar_ics` è un URL, il file ICS viene scaricato da quel
  server.
- **Aggiornamenti** — GitHub API e release; il download avviene solo da host
  GitHub in HTTPS e con SHA-256.
- **Telefono** — la pagina LAN è servita solo mentre la finestra è aperta, con
  token e TTL; i file passano sulla rete locale in HTTP.
- **Approvazioni** — server solo su `127.0.0.1`; il token è in `approvals.token` e
  i dettagli restano in memoria. Il plugin OpenCode 2.x legge solo
  `approvals.token`, `approvals.url`, `approvals.json` e le variabili
  `DYNAMIC_ISLAND_APPROVAL_*`, e parla solo con `http://127.0.0.1:<porta>` senza
  redirect. `approvals.json` contiene solo URL e porta, non il token.
- **Notifiche** — lettura locale in sola lettura del database Windows; non lascia
  il PC.
- **Appunti** — cronologia locale opt-in, non cifrata.
- **Record Wall** — le richieste vanno solo al server Sonora/Navidrome
  configurato o all'API Spotify; `recordwall.json` contiene il token Subsonic
  (non la password). Il Client ID Spotify sta in `Desktop\API keys\spotify\api.txt`
  e i token OAuth in `tokens.dat`, cifrati con DPAPI e con ACL solo
  utente/SYSTEM: non sono nel profilo roaming né in chiaro.
- **Quote** — solo file e database locali.
- **Bridge download** — ascolta solo su `127.0.0.1:8765`.
- **Mappa del lavoro** — legge in sola lettura i dati locali di OpenCode, Claude
  Code, Codex e Cursor e mostra solo nomi di tool, code di percorso, host e prime
  righe dei comandi: non copia il testo dei messaggi né il contenuto dei file.

`nvidia-smi` e il servizio OpenCode restano locali.

## Licenza

MIT — Copyright (c) 2026 Lore11-P. Vedi [LICENSE](LICENSE).

Le icone Kubai in `dynamic_island/assets/kubai/` sono di Kubai087 e contributori,
licenza MIT (vedi `dynamic_island/assets/kubai/LICENSE.txt`).
