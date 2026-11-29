# Dynamic Island per Windows e Linux

[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

Una Dynamic Island in stile iPhone per il desktop, scritta in Python con PySide6:
un widget flottante sempre in alto, senza cornice, che mostra musica, download,
agenti di coding, file e stato del sistema. Funziona su Windows e Linux (X11).

![Anteprima](docs/preview.png)

## Cosa fa

- **Musica** — legge i controlli multimediali di Windows (Spotify, browser, VLC,
  Media Player…), mostra copertina, titolo, artista, barra di avanzamento lineare
  e i pulsanti precedente / play-pausa / successivo.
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
- **File** — trascini un file sull'isola e resta lì: anteprima, dimensione,
  apertura, rimozione e trascinamento fuori verso Explorer.
- **Conversione file** — ruota radiale per scegliere il formato: immagini, documenti
  (LibreOffice), audio/video (FFmpeg), ebook, modelli 3D e RAW.
- **Modalità concentrazione** — l'isola sparisce del tutto (niente hover, niente
  notifiche) e si riattiva solo dal menu della tray; resta attiva anche dopo un
  riavvio.
- **Limiti OpenCode** — consumo della quota OpenCode Go (5 ore, settimana, mese) e
  budget del workspace Console.
- **Ora e calendario** — orologio, data in italiano e mini calendario del mese con
  oggi evidenziato, più il tempo di attività del PC.
- **Meteo** — temperatura, condizioni e città sotto il calendario (Open-Meteo).
- **Processi** — i 10 processi più attivi, ordinabili per CPU, RAM, GPU o rete,
  con il numero totale di processi e la velocità di rete complessiva.
- **Sistema** — uso di CPU, GPU e RAM, spazio libero del disco di sistema e
  temperatura GPU e (opzionale su Windows) CPU.
- **Bluetooth** — dispositivi connessi e notifiche di connessione/disconnessione.
- **Animazioni** — molle smorzate, timer preciso a 8 ms, fade morbidi; passando il
  cursore compaiono solo le icone delle attività in corso, il pannello completo si
  apre al click.
- **Auto-hide** — si nasconde dopo un timeout configurabile e riappare portando il
  cursore in alto al centro.

## Requisiti

- Windows 10 o 11, oppure Linux con X11 (Wayland: funzioni limitate)
- Python 3.11+ (testato con 3.14)
- PySide6 6.12 (installato da `requirements.txt`)
- **Opzionale** — LibreOffice per convertire i documenti con il layout intatto
- **Opzionale** — FFmpeg nel `PATH` per audio e video
- **Opzionale** — estensione Chrome per la percentuale dei download del browser
- **Opzionale** — helper con privilegi elevati per la temperatura della CPU (solo Windows)
- Per GPU e temperatura GPU serve una scheda **NVIDIA** con `nvidia-smi` nel `PATH`
- Su Linux: `playerctl` per la musica, `bluetoothctl` (BlueZ) per il Bluetooth

## Installazione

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
(PySide6, Pillow, psutil, pypdf, pypandoc, trimesh, rawpy…).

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
- **FFmpeg** nel `PATH` — conversioni audio/video
- **Estensione Chrome** — percentuale dei download del browser (vedi sotto)
- **Helper temperatura CPU** — temperatura della CPU (vedi sotto)

### 5. Avvio automatico

Menu dell'icona nella tray → **Avvia all'accensione**.

### 6. Aggiornare

```powershell
git pull
.\install.ps1
```

Su Linux: `git pull && ./install.sh`.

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

## Uso

L'isola parte in alto al centro. Porta il cursore nella zona in alto per farla
comparire; passa sopra per vedere le icone delle attività, clicca per aprire il
pannello completo.

Il pannello si apre **in orizzontale**, su quattro colonne: a sinistra ora, data,
calendario, meteo e file; al centro musica, download e agenti; poi sistema,
OpenCode e Bluetooth; a destra i processi. Se una colonna è vuota viene nascosta
e il pannello si restringe. Non allunga l'isola verso il basso. Nella colonna
**Processi** clicca CPU, RAM, GPU o Rete per cambiare l'ordinamento.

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

- Mostra / Nascondi
- Espandi / Comprimi
- Modalità concentrazione
- Nascondi a schermo intero
- Nascondi dopo (30 s, 1 min, 2 min, 5 min, mai)
- Avvia all'accensione
- Sposta sul monitor attivo
- Aggiungi file… / Svuota file
- Prova notifica
- Estensione Chrome…
- Temperatura CPU…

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
  app.py              avvio, tray, server locale
  bridge.py           endpoint 127.0.0.1:8765 per l'estensione Chrome
  config.py           percorsi e configurazione
  platform.py         differenze Windows/Linux (percorsi, boot, autostart, click)
  convert.py          motore di conversione (Pillow, LibreOffice, FFmpeg, …)
  icons.py            icone a linee disegnate con QPainter
  shelf.py            shelf temporanea dei file
  spring.py           molle e fade per le animazioni
  theme.py            colori e font
  providers/
    hub.py            aggrega tutti i provider
    media.py          controlli multimediali Windows (SMTC)
    downloads.py      download locali, browser e Steam
    steam.py          manifest Steam
    agents.py         sessioni OpenCode
    external_agents.py agenti esterni
    workmap.py        mappa del lavoro della chat OpenCode scelta
    bluetooth.py      dispositivi Bluetooth
    opencode_usage.py limiti OpenCode Go
    processes.py      processi per CPU, RAM, GPU e rete
    system.py         CPU, GPU, RAM e temperature
    weather.py        meteo da Open-Meteo
  ui/
    island.py         widget principale
    wheel.py          ruota radiale di conversione
    art.py            cache copertine
  assets/kubai/       icone Kubai (MIT) per meteo e processi
extension/            estensione Chrome (bridge)
scripts/              helper PowerShell (media, Bluetooth, temperatura)
run.sh / install.sh   avvio e installazione su Linux
docs/preview.png      anteprima
```

## Limiti noti

- La percentuale dei download del browser richiede l'estensione: senza, Chrome non
  espone i byte totali finché il download non è finito.
- La temperatura della CPU su Windows richiede l'helper elevato; senza, la riga CPU
  mostra solo la percentuale. Su Linux viene letta dai sensori di sistema.
- GPU e temperatura GPU sono lette con `nvidia-smi`: su schede non NVIDIA la voce
  GPU resta vuota.
- Gli aggiornamenti Steam dipendono dai manifest locali di Steam.
- La GPU per processo arriva dai contatori di prestazioni di Windows; su Linux la
  colonna GPU resta a zero. La rete per processo è il numero di connessioni aperte:
  Windows non espone i byte per singolo processo senza un driver o ETW; la velocità
  totale è nel fondo della colonna.
- Il meteo richiede Internet: Open-Meteo per i dati e, se `weather_city` è vuota,
  `ipapi.co` per la posizione approssimativa.
- Su Linux con Wayland il compositore può ignorare sempre-in-alto e la maschera dei
  click: meglio X11.
- L'API dei limiti OpenCode è marcata *experimental*: se cambia, la sezione sparisce
  senza rompere il resto.
- La mappa del lavoro legge i dati locali di OpenCode (`session_v2`), Claude Code
  (`~/.claude/projects`), Codex (`~/.codex/sessions`) e Cursor
  (`state.vscdb`): le chat recenti sono le prime 9-12 per sorgente, e le conte dei
  tool coprono fino a 2000 chiamate recenti della chat scelta. Con un database
  OpenCode v1 la mappa OpenCode resta vuota e le altre sorgenti funzionano come
  prima.
- Per OpenCode l'elenco dei subagenti legge le sessioni figlie e il loro ultimo
  tool. Per Claude Code e Codex mostra le chiamate Task/spawn con descrizione e
  stato: l'attività interna del subagente non è esposta dai rispettivi file.

## Privacy

Tutto gira in locale, tranne il meteo: se `weather_city` è vuota una richiesta a
`ipapi.co` ricava la posizione approssimativa, poi Open-Meteo fornisce i dati.
L'unica altra rete è `nvidia-smi` (locale) e la chiamata al servizio OpenCode già
in esecuzione su `127.0.0.1`; il bridge ascolta solo su `127.0.0.1:8765`.
La mappa del lavoro legge in sola lettura i dati locali di OpenCode, Claude Code,
Codex e Cursor e mostra solo nomi di tool, code di percorso, host e prime righe dei
comandi: non copia il testo dei messaggi né il contenuto dei file.

## Licenza

MIT — Copyright (c) 2026 Lore11-P. Vedi [LICENSE](LICENSE).

Le icone Kubai in `dynamic_island/assets/kubai/` sono di Kubai087 e contributori,
licenza MIT (vedi `dynamic_island/assets/kubai/LICENSE.txt`).
