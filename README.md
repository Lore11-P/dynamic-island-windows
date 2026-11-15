# Dynamic Island per Windows

Una Dynamic Island in stile iPhone per Windows, scritta in Python con PySide6: un
widget flottante sempre in alto, senza cornice, che mostra musica, download,
agenti di coding, file e stato del sistema.

![Anteprima](docs/preview.png)

## Cosa fa

- **Musica** — legge i controlli multimediali di Windows (Spotify, browser, VLC,
  Media Player…), mostra copertina, titolo, artista, barra di avanzamento lineare
  e i pulsanti precedente / play-pausa / successivo.
- **Download** — file in download nella cartella Download, aggiornamenti Steam e
  download di Chrome / Edge / Brave con percentuale, MB scaricati, totale e velocità.
- **Agenti** — sessioni OpenCode attive e subagenti, con attività corrente, todo e
  tempo trascorso.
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
- **Sistema** — uso di CPU, GPU e RAM, spazio libero su `C:` e temperatura GPU e
  (opzionale) CPU.
- **Bluetooth** — dispositivi connessi e notifiche di connessione/disconnessione.
- **Animazioni** — molle smorzate, timer preciso a 8 ms, fade morbidi; passando il
  cursore compaiono solo le icone delle attività in corso, il pannello completo si
  apre al click.
- **Auto-hide** — si nasconde dopo un timeout configurabile e riappare portando il
  cursore in alto al centro.

## Requisiti

- Windows 10 o 11
- Python 3.11+ (testato con 3.14)
- PySide6 6.12 (installato da `requirements.txt`)
- **Opzionale** — LibreOffice per convertire i documenti con il layout intatto
- **Opzionale** — FFmpeg nel `PATH` per audio e video
- **Opzionale** — estensione Chrome per la percentuale dei download del browser
- **Opzionale** — helper con privilegi elevati per la temperatura della CPU
- Per GPU e temperatura GPU serve una scheda **NVIDIA** con `nvidia-smi` nel `PATH`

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

## Uso

L'isola parte in alto al centro. Porta il cursore nella zona in alto per farla
comparire; passa sopra per vedere le icone delle attività, clicca per aprire il
pannello completo.

Il pannello si apre **in orizzontale**, su tre colonne: a sinistra ora, data,
calendario e file; al centro musica, download e agenti; a destra sistema,
OpenCode e Bluetooth. Non allunga l'isola verso il basso.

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

## Temperatura CPU

Windows espone la temperatura della CPU solo ai processi elevati. L'isola legge il
valore da `%TEMP%\DynamicIsland\cpu_temp.txt`, scritto da un piccolo helper
PowerShell avviato con un'attività pianificata.

1. Menu dell'isola → **Temperatura CPU…**
2. Approva il prompt di Windows (UAC)

L'attività `DynamicIslandCpuTemp` parte all'accesso e aggiorna il file ogni 3
secondi. La temperatura della GPU invece arriva da `nvidia-smi` senza privilegi.

## Configurazione

Il file di configurazione è `%APPDATA%\DynamicIsland\config.json`. Viene creato al
primo avvio e modificato dal menu della tray; si può anche modificare a mano.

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
| `show_bluetooth` | `true` | Mostra il Bluetooth |
| `show_opencode` | `true` | Mostra i limiti OpenCode Go |
| `show_system` | `true` | Mostra CPU, GPU e RAM |
| `max_download_rows` | `2` | Righe download visibili |
| `max_agent_rows` | `2` | Righe agenti visibili |
| `max_file_rows` | `4` | Righe file visibili |
| `max_files` | `20` | File massimi nella shelf |
| `max_bluetooth_rows` | `2` | Righe Bluetooth visibili |
| `autostart` | `true` | Avvio automatico con Windows |

I log sono in `%APPDATA%\DynamicIsland\island.log`.

## File temporanei

I file trascinati sull'isola vengono **copiati** in
`%TEMP%\DynamicIsland\Shelf`: l'originale resta dov'è. Le copie vengono cancellate
allo spegnimento di Windows (e al primo avvio dopo un riavvio), quindi la shelf è
una memoria temporanea su disco, non in RAM. Rimuovendo un file o svuotando la
lista, la copia viene cancellata subito.

## Struttura del progetto

```
dynamic_island/
  app.py              avvio, tray, server locale
  bridge.py           endpoint 127.0.0.1:8765 per l'estensione Chrome
  config.py           percorsi e configurazione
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
    bluetooth.py      dispositivi Bluetooth
    opencode_usage.py limiti OpenCode Go
    system.py         CPU, GPU, RAM e temperature
  ui/
    island.py         widget principale
    wheel.py          ruota radiale di conversione
    art.py            cache copertine
extension/            estensione Chrome (bridge)
scripts/              helper PowerShell (media, Bluetooth, temperatura)
docs/preview.png      anteprima
```

## Limiti noti

- La percentuale dei download del browser richiede l'estensione: senza, Chrome non
  espone i byte totali finché il download non è finito.
- La temperatura della CPU richiede l'helper elevato; senza, la riga CPU mostra solo
  la percentuale.
- GPU e temperatura GPU sono lette con `nvidia-smi`: su schede non NVIDIA la voce
  GPU resta vuota.
- Gli aggiornamenti Steam dipendono dai manifest locali di Steam.
- L'API dei limiti OpenCode è marcata *experimental*: se cambia, la sezione sparisce
  senza rompere il resto.

## Privacy

Tutto gira in locale. L'unica rete è `nvidia-smi` (locale) e la chiamata al servizio
OpenCode già in esecuzione su `127.0.0.1`; il bridge ascolta solo su `127.0.0.1:8765`.

## Licenza

Nessuna licenza specificata: il codice è pubblicato per consultazione e uso
personale.
