# Changelog

## Non rilasciato

### Added

- **Record Wall** — player Sonora/Navidrome nativo nell'isola: pannello
  integrato come la Mappa del lavoro, mensola di copertine, lista brani,
  giradischi dipinto con QPainter, puntina trascinabile per cambiare brano,
  coda dell'album, pausa e comandi da tray/isola. Credenziali con token, mai
  la password; `tools/check_recordwall.py` verifica tutto con un mock locale.
- **Record Wall Spotify** — seconda sorgente con OAuth PKCE e selettore
  Sonora/Spotify nell'header: legge gli album salvati della libreria Spotify e
  li mostra sulla stessa mensola; play, lista brani e puntina aprono
  album/brani nell'app Spotify. `tools/check_spotify.py` copre OAuth, album,
  copertine e interazioni con un mock locale.
- **Sicurezza Spotify** — Client ID in `Desktop\API keys\spotify\api.txt`;
  token OAuth in `tokens.dat` cifrati con DPAPI, cartella con ACL solo
  utente/SYSTEM. I vecchi file in `%APPDATA%\DynamicIsland` vengono migrati e
  rimossi.
- **Record Wall nell'isola** — pulsante centrale "Record wall" che apre il
  pannello completo **sotto la pillola** con giradischi, copertine e lista
  brani; puoi trascinare una copertina o il disco grande sul piatto. Un clic
  fuori dall'isola chiude tutto, "Chiudi" o Esc torna alla pillola. Nessuna
  finestra separata.
- **Approvazioni OpenCode V2** — plugin server nativo con
  `ctx.permission.hook("evaluate")`: Consenti/Nega dall'isola, fallback al prompt
  OpenCode se l'isola non risponde, nessun auto-allow; il vecchio script V1
  resta per OpenCode 1.x.
- **Attività OpenCode V2** — il pannello Agenti legge `session_v2` /
  `session_message` e mostra la sessione corrente e i subagenti.
- **Porting Linux** — avvio con `install.sh` / `run.sh`, musica via MPRIS
  (`playerctl`), Bluetooth via `bluetoothctl`, temperatura CPU da
  `/sys/class/hwmon`, percorsi XDG per config e download, autostart `.desktop`,
  click-through con maschera X11 e percorsi Chrome/Steam/Edge/Brave per Linux.
- **Processi** — nuova colonna con i 10 processi più attivi, ordinabili per CPU,
  RAM, GPU e rete, più il numero totale di processi e la velocità di rete.
- **Meteo** — temperatura, condizioni e città sotto il calendario, con icone Kubai.
- **Pannello orizzontale** — l'isola si apre su quattro colonne invece di allungarsi
  verso il basso: ora, data, meteo e mini calendario a sinistra, musica/download/agenti
  al centro, sistema/OpenCode/Bluetooth, poi i processi a destra. Se una colonna è vuota
  viene nascosta e il pannello si restringe.
- **Ora, data e calendario** — orologio, data in italiano, mini calendario del
  mese con oggi evidenziato e tempo di attività del PC.
- **Disco** — spazio libero e totale del disco di sistema nella sezione Sistema.
- **Mappa del lavoro** — una vista a pannello intero con la mappa radiale della
  chat scelta (stazioni, impulsi, rotta, feed, contesto) e l'elenco delle chat
  recenti di OpenCode, Claude Code, Codex e Cursor, con filtro per sorgente.
  «Automatica» segue l'ultima chat attiva. La mappa legge solo nomi di tool, code
  di percorso, host e prime righe dei comandi, mai il testo dei messaggi. Si apre
  dal link sotto il calendario, dal menu della tray o con
  `python -m dynamic_island --map`.
- **Subagenti** — cliccando la sezione Agenti o la stazione Agenti si apre
  l'elenco dei subagenti con stato e attività corrente: sessioni figlie e ultimo
  tool per OpenCode, chiamate Task/spawn per Claude Code e Codex.
- **Impostazioni GUI** — finestra con Aspetto, Pannello, Comportamento, Contenuti,
  Approvazioni, Avvio e Aggiornamenti; temi Notte/Chiaro/Vetro e lingua
  italiano/inglese.
- **Aggiornamenti e installer** — controllo delle release GitHub, download HTTPS
  con verifica SHA-256, Mark-of-the-Web e avviso per installer non firmato; build
  PyInstaller e installer per-utente Inno Setup in `packaging/build.ps1`.
- **Appunti** — cronologia opt-in di testo, immagini e file, con ricerca, pin,
  eliminazione e svuotamento dei non fissati; i gestori di password sono esclusi.
- **Timer** — countdown con preset e minuti personalizzati, Pomodoro 25/5,
  cronometro, massimo 4 attivi, persistenza e notifica/beep alla fine.
- **Testi sincronizzati** — riga corrente del brano da LRCLIB, con cache locale
  delle ultime 100 tracce.
- **Batteria e volume** — percentuale e stato di carica; HUD del volume master.
  La luminosità non è disponibile.
- **Notifiche Windows** — cronologia in sola lettura dal database locale, toast
  per le nuove notifiche e apertura dell'app.
- **Approvazioni agenti** — server locale su `127.0.0.1`, Consenti/Nega/Nega
  tutte, dettagli e `cwd`; hook Claude Code installabile con backup e plugin
  OpenCode V1 manuale.
- **Quote AI** — Codex, Claude e Cursor dai dati locali, più i limiti OpenCode.
- **Eventi calendario** — prossimi eventi da file `.ics` o URL, ricorrenze
  giornaliere/settimanali semplici e link di partecipazione.
- **Screenshot, OCR e registrazione** — PNG dello schermo, OCR Windows.Media.Ocr
  con copia opzionale, registrazione ffmpeg solo video con cap 2 GiB.
- **Telefono** — pagina LAN con QR, token e TTL di 10 minuti, upload e download
  dalla shelf.
- **Barra comandi e hotkey** — barra filtrabile e scorciatoia globale
  `Ctrl+Alt+Space` su Windows.

### Changed

- **Licenza MIT** — aggiunto `LICENSE` e aggiornata la sezione Licenza del README.
- **Tema e lingua** — tema predefinito Notte e lingua predefinita italiano; il
  tema si applica subito, la lingua completamente al riavvio.
- **Pannello** — nuove righe per eventi calendario, quote, batteria, testi e link
  Appunti/Timer/Approvazioni; le colonne vuote restano nascoste.
- **Configurazione** — nuove chiavi per notifiche, appunti, timer, testi, batteria,
  volume, quote, calendario, approvazioni, aggiornamenti, hotkey, registrazione e
  OCR.
- **Tray** — nuove voci Screenshot, Registra/Ferma, Telefono…, Comandi…, Notifiche…,
  Appunti…, Timer…, Approvazioni…, Impostazioni…, Controlla aggiornamenti…; Mappa
  del lavoro spostata nel gruppo principale.
- **Modalità concentrazione** — l'isola resta nascosta e le approvazioni si aprono
  senza rubare il focus.
- **Provider** — la maggior parte delle voci del pannello richiede il riavvio;
  porta e timeout delle approvazioni richiedono il riavvio.
- **Build** — versione 1.0.0 in `version.py`, output
  `dist\DynamicIsland\DynamicIsland.exe` e `dist\DynamicIsland-1.0.0-setup.exe`.

### Security

- **Appunti** — l'esclusione resta agganciata al numero di sequenza: un contenuto
  marcato come privato o copiato da un gestore di password non viene salvato
  nemmeno dopo che il focus è cambiato; se gli appunti sono occupati si riprova.
- **Aggiornamenti** — download solo HTTPS dagli host GitHub, controllo di redirect,
  dimensione, Content-Type e SHA-256; Mark-of-the-Web; nessuna installazione
  silenziosa.
- **Approvazioni** — dettagli completi e `cwd` nel dialogo, token obbligatorio,
  Host/Origin validati, body massimo 64 KiB, coda massima 5, timeout massimo 300 s;
  l'hook Claude Code usa `onFailure: continue` per non bloccare il prompt normale.
- **Telefono** — token nel percorso con confronto constant-time, TTL e watchdog,
  upload atomico con nome sanificato, rifiuto di symlink/junction, `Content-Length`
  obbligatorio, CSP e header difensivi, nessun log di client o nomi file.
- **Screenshot/OCR** — il testo OCR non sovrascrive gli appunti senza `ocr_copy`;
  un risultato OCR vecchio non vince su quello nuovo; limiti 64 MB/32 MP.
- **Registrazione** — Job Object `KILL_ON_JOB_CLOSE` per fermare ffmpeg se l'app
  termina; i file parziali vengono eliminati.
- **Hotkey** — la nuova scorciatoia viene registrata prima di rilasciare la
  vecchia; se fallisce resta attiva la precedente.

### Fixed

- **Appunti** — cronologia duplicata, immagini orfane, svuotamento ripetuto e
  cattura di contenuti esclusi.
- **Aggiornamenti** — body troncato, dimensione errata, digest errato, redirect
  fuori da GitHub, ordinamento prerelease e nome file non sicuro.
- **Approvazioni** — porta occupata, coda piena, timeout, richieste scadute e
  dialogo in modalità concentrazione.
- **Telefono** — sessioni scadute, upload interrotti, nomi duplicati, path
  traversal, symlink/junction e flood di connessioni.
- **Registrazione** — stop pulito, file vuoto/parziale e ffmpeg chiuso prima del
  previsto.
- **Timer** — timer scaduti mentre l'app era chiusa, pausa/ripresa e limite di 4
  attivi.
- **Testi** — risultato di una traccia precedente scartato dopo un cambio brano.
- **Notifiche** — la cronologia iniziale non genera toast; le nuove vengono
  confrontate con l'ultima vista.
- **Volume** — HUD limitato a una notifica ogni 500 ms e recupero dell'endpoint
  dopo un cambio di dispositivo.
- **Finestra** — lo screenshot nasconde l'isola e la ripristina; registrazione e
  OCR non bloccano la GUI.
