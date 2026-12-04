"""Minimal Italian/English translations.

Italian is the source language: t() returns the key unchanged unless the
active language is English and the key exists in EN.
"""
from __future__ import annotations

from . import config

_LANGUAGE = "it"

MONTHS_IT = ("gennaio", "febbraio", "marzo", "aprile", "maggio", "giugno",
             "luglio", "agosto", "settembre", "ottobre", "novembre", "dicembre")
MONTHS_EN = ("January", "February", "March", "April", "May", "June",
             "July", "August", "September", "October", "November", "December")
DAYS_IT = ("luned\u00ec", "marted\u00ec", "mercoled\u00ec", "gioved\u00ec",
           "venerd\u00ec", "sabato", "domenica")
DAYS_EN = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday",
           "Saturday", "Sunday")
WEEK_IT = ("L", "M", "M", "G", "V", "S", "D")
WEEK_EN = ("M", "T", "W", "T", "F", "S", "S")

EN: dict[str, str] = {
    # panel headers and labels
    "Sistema": "System",
    "Download": "Download",
    "Bluetooth": "Bluetooth",
    "OpenCode": "OpenCode",
    "Processi": "Processes",
    "Rete": "Net",
    "Mappa del lavoro": "Work map",
    "Agenti": "Agents",
    "Subagenti": "Subagents",
    "Subagente": "Subagent",
    "Chat": "Chat",
    "Tutte": "All",
    "Automatica": "Automatic",
    "Indietro": "Back",
    "Oggi": "Today",
    "Attivo da": "Active for",
    "in pausa": "paused",
    "in coda": "queued",
    "Sessione": "Session",
    "sessione": "session",
    "working": "working",
    "mappa": "map",
    "passi": "steps",
    "altri subagenti": "more subagents",
    "ora": "now",
    "g": "d",
    # compact / expanded panel
    "Sconosciuto": "Unknown",
    "Non trovato": "Not found",
    "Cartella": "Folder",
    "Conversione in": "Converting to",
    "Concentrazione attiva": "Focus mode active",
    "Clicca per disattivare": "Click to turn off",
    "Meteo in caricamento\u2026": "Weather loading\u2026",
    "Nessun processo": "No processes",
    "processi": "processes",
    "rete": "net",
    "Processo": "Process",
    "Disco C:": "Disk C:",
    "Disco /": "Disk /",
    "liberi": "free",
    "5 ore": "5 hours",
    "Settimana": "Week",
    "Mese": "Month",
    "piano": "plan",
    "piano {plan}": "{plan} plan",
    "contesto": "context",
    "token oggi": "tokens today",
    "token sessione": "session tokens",
    "token di contesto": "context tokens",
    "usati": "used",
    "reset": "resets",
    "Senza titolo": "Untitled",
    "Calendario": "Calendar",
    "Calendario non disponibile": "Calendar unavailable",
    "Domani": "Tomorrow",
    "In corso": "In progress",
    "spento": "off",
    "Connesso": "Connected",
    "Non connesso": "Not connected",
    "Dispositivo": "Device",
    "dispositivi connessi": "devices connected",
    "dispositivi disconnessi": "devices disconnected",
    "Dispositivo connesso": "Device connected",
    "Dispositivo disconnesso": "Device disconnected",
    "Conversione completata": "Conversion complete",
    "Conversione non riuscita": "Conversion failed",
    "Download completato": "Download complete",
    "Download Steam completato": "Steam download complete",
    # files
    "File": "File",
    "file": "file",
    "files": "files",
    "Aggiungi file": "Add files",
    "Aggiungi file\u2026": "Add files\u2026",
    "Tutti i file (*)": "All files (*)",
    "Rilascia per aggiungere": "Drop to add",
    "File e cartelle": "Files and folders",
    "Nessuna attivit\u00e0 in corso": "No activity in progress",
    "Trascina qui i file": "Drag files here",
    "Svuota file": "Clear files",
    # work map
    "nessuna chat": "no chat",
    "Nessuna chat OpenCode": "No OpenCode chat",
    "Nessuna attivit\u00e0 recente": "No recent activity",
    "Nessun subagente": "No subagents",
    "segue l'ultima chat attiva": "follows the latest active chat",
    # settings dialog
    "Impostazioni": "Settings",
    "Annulla": "Cancel",
    "Salva": "Save",
    "Aspetto": "Appearance",
    "Pannello": "Panel",
    "Comportamento": "Behavior",
    "Contenuti": "Content",
    "Avvio": "Startup",
    "Avvio automatico": "Launch at startup",
    "Tema": "Theme",
    "Lingua": "Language",
    "Notte": "Night",
    "Chiaro": "Light",
    "Vetro": "Glass",
    "Agenti esterni": "External agents",
    "Notifiche": "Notifications",
    "Notifiche\u2026": "Notifications\u2026",
    "Nessuna notifica": "No notifications",
    "Apri app": "Open app",
    "Rimuovi": "Remove",
    "Nascondi": "Hide",
    "Nascondi tutte": "Hide all",
    "Le notifiche nascoste restano solo in questa vista; la cronologia di "
    "Windows non viene modificata.":
        "Hidden notifications stay in this view only; the Windows history is "
        "not modified.",
    "Impossibile aprire l'app per questa notifica.":
        "The app for this notification cannot be opened.",
    "Volume": "Volume",
    "muto": "muted",
    "in carica": "charging",
    "Testi": "Lyrics",
    "La cronologia delle notifiche viene letta localmente da Windows e non "
    "lascia il PC.":
        "Notification history is read locally from Windows and stays on this PC.",
    "Appunti": "Clipboard",
    "Testi brano": "Lyrics",
    "Batteria": "Battery",
    "Quote": "Quotas",
    "Quote AI": "AI quotas",
    "Eventi calendario": "Calendar events",
    "Approvazioni": "Approvals",
    "Approvazioni\u2026": "Approvals\u2026",
    "Approvazione richiesta": "Approval requested",
    "Consenti": "Allow",
    "Nega": "Deny",
    "Nega tutte": "Deny all",
    "Nessuna richiesta in attesa": "No pending requests",
    "in attesa": "waiting",
    "rimasti": "left",
    "Tutto il giorno": "All day",
    "Agente": "Agent",
    "Hook Claude Code": "Claude Code hook",
    "Hook installato in {path}": "Hook installed in {path}",
    "Scrive ~/.claude/settings.json con backup. Continuare?":
        "Writes ~/.claude/settings.json with a backup. Continue?",
    "Riavvia Claude Code dopo l'installazione. File: {path}":
        "Restart Claude Code after installing. File: {path}",
    "Approvazioni non disponibili": "Approvals unavailable",
    "server non attivo (porta occupata)": "server unavailable (port busy)",
    "server non attivo": "server unavailable",
    "Richiesta scaduta o gi\u00e0 risolta.":
        "Request expired or already resolved.",
    "Il timeout effettivo \u00e8 al massimo ~49 s: il client interrompe prima.":
        "The effective timeout is at most ~49 s: the client gives up first.",
    "Per OpenCode 2.x aggiungi plugins/opencode-v2 alla chiave plugins "
    "della config globale e ricarica. Per OpenCode 1.x resta lo script legacy.":
        "For OpenCode 2.x add plugins/opencode-v2 to the global config's "
        "plugins key and reload. The legacy script remains for OpenCode 1.x.",
    "L'installazione dell'hook non \u00e8 disponibile nella build pacchettizzata.":
        "The hook cannot be installed in the packaged build.",
    "Porta approvazioni": "Approvals port",
    "Timeout approvazioni": "Approvals timeout",
    "Le approvazioni ascoltano solo 127.0.0.1; il token resta locale.":
        "Approvals only listen on 127.0.0.1; the token stays local.",
    "Plugin OpenCode": "OpenCode plugin",
    "Il plugin OpenCode 2.x \u00e8 manuale: aggiungi plugins/opencode-v2 "
    "alla chiave plugins della config globale.":
        "The OpenCode 2.x plugin is manual: add plugins/opencode-v2 "
        "to the global config's plugins key.",
    "Apri cartella script": "Open scripts folder",
    "Distanza dal bordo": "Distance from the edge",
    "Ritardo espansione": "Expand delay",
    "Ritardo chiusura": "Collapse delay",
    "Altezza hotzone": "Hotzone height",
    "Righe calendario": "Calendar rows",
    "Righe notifiche": "Notification rows",
    "Elementi appunti": "Clipboard items",
    "Citt\u00e0 meteo": "Weather city",
    "Citt\u00e0 (vuoto = automatico)": "City (empty = automatic)",
    "file .ics o URL https://": "file .ics or https:// URL",
    "Calendario ICS": "ICS calendar",
    "Scorciatoia comandi": "Command shortcut",
    "FPS registrazione": "Recording FPS",
    "prossimamente": "coming soon",
    "Disponibile in un prossimo aggiornamento": "Available in a future update",
    "Tema e lingua si applicano subito; gli altri valori, comprese le voci "
    "dei provider, al riavvio. Le voci disattivate arrivano con i prossimi "
    "aggiornamenti.":
        "Theme and language apply immediately; other values, including "
        "provider toggles, at restart. Disabled items are coming in a future "
        "update.",
    "Tema e lingua si applicano subito; quote, calendario e approvazioni "
    "richiedono il riavvio. Le voci disattivate arrivano con i prossimi "
    "aggiornamenti.":
        "Theme and language apply immediately; quotas, calendar and approvals "
        "need a restart. Disabled items are coming in a future update.",
    "Le modifiche a porta e timeout delle approvazioni richiedono il riavvio.":
        "Approval port and timeout changes need a restart.",
    # updates
    "Aggiornamenti": "Updates",
    "Controlla aggiornamenti all'avvio": "Check for updates at startup",
    "Intervallo controllo": "Check interval",
    "Versione": "Version",
    "Controlla aggiornamenti\u2026": "Check for updates\u2026",
    "Aggiorna a {version}\u2026": "Update to {version}\u2026",
    "Aggiornamento disponibile": "Update available",
    "Dynamic Island v{version} \u00e8 disponibile dal menu della tray.":
        "Dynamic Island v{version} is available from the tray menu.",
    "Hai gi\u00e0 l'ultima versione ({current}).":
        "You already have the latest version ({current}).",
    "La versione {version} \u00e8 disponibile. Versione installata: {current}.":
        "Version {version} is available. Installed version: {current}.",
    "Impossibile controllare gli aggiornamenti. Controlla la connessione "
    "o apri la pagina delle release.":
        "Could not check for updates. Check your connection or open the "
        "releases page.",
    "Scarica e installa": "Download and install",
    "Apri pagina": "Open page",
    "Apri pagina release": "Open releases page",
    "Chiudi": "Close",
    "Nessuna release pubblicata finora.": "No release published yet.",
    "Troppe richieste, riprova pi\u00f9 tardi.": "Too many requests, try again later.",
    "Controlla la connessione.": "Check your connection.",
    "Installer non firmato: Windows pu\u00f2 mostrare un avviso.":
        "Unsigned installer: Windows may show a warning.",
    "Download in corso\u2026": "Download in progress\u2026",
    "Download in corso\u2026 Installer non firmato: Windows pu\u00f2 mostrare "
    "un avviso.":
        "Download in progress\u2026 Unsigned installer: Windows may show a warning.",
    "Download non riuscito. Apro la pagina delle release.":
        "Download failed. Opening the releases page.",
    "Installer avviato. Segui le istruzioni per completare l'aggiornamento.":
        "Installer started. Follow the instructions to complete the update.",
    "Installer avviato. Segui le istruzioni per completare l'aggiornamento. "
    "Installer non firmato: Windows pu\u00f2 mostrare un avviso.":
        "Installer started. Follow the instructions to complete the update. "
        "Unsigned installer: Windows may show a warning.",
    # clipboard
    "Appunti\u2026": "Clipboard\u2026",
    "Cerca negli appunti": "Search clipboard",
    "Copia": "Copy",
    "Fissa": "Pin",
    "Non fissare": "Unpin",
    "Elimina": "Delete",
    "Svuota": "Clear",
    "Svuota non fissati": "Clear unpinned",
    "La cronologia resta su questo PC e non è cifrata; i gestori di password "
    "sono esclusi.":
        "History stays on this PC and is not encrypted; password managers are "
        "excluded.",
    "Nessun appunto": "No clipboard items",
    "Appunti non disponibili": "Clipboard unavailable",
    "Nessun risultato": "No results",
    "ieri": "yesterday",
    # timers
    "Timer": "Timer",
    "Timer\u2026": "Timer\u2026",
    "Timer completato": "Timer complete",
    "Pomodoro": "Pomodoro",
    "Pomodoro completato": "Pomodoro complete",
    "Pausa": "Pause",
    "Pausa terminata": "Break finished",
    "pausa": "break",
    "Lavoro": "Work",
    "Riprendi": "Resume",
    "Cronometro": "Stopwatch",
    "Stopwatch": "Stopwatch",
    "Avvia": "Start",
    "Minuti": "Minutes",
    "Etichetta (facoltativa)": "Label (optional)",
    "Attivi": "Active",
    "Nessun timer attivo": "No active timers",
    "Massimo 4 timer attivi": "Maximum 4 active timers",
    "Timer non disponibili": "Timers unavailable",
    "Annulla timer": "Cancel timer",
    "5 min": "5 min",
    "10 min": "10 min",
    "25 min": "25 min",
    "45 min": "45 min",
    "+5 min": "+5 min",
    "-5 min": "-5 min",
    # screenshot / recording / command bar / phone
    "Screenshot": "Screenshot",
    "Screenshot salvato": "Screenshot saved",
    "Screenshot non riuscito": "Screenshot failed",
    "Impossibile salvare l'immagine.": "Could not save the image.",
    "Testo riconosciuto/copiato": "Text recognized/copied",
    "Testo riconosciuto": "Text recognized",
    "Copia testo OCR": "Copy OCR text",
    "Registra schermo": "Record screen",
    "Ferma registrazione": "Stop recording",
    "Registrazione avviata": "Recording started",
    "Registrazione terminata": "Recording finished",
    "Registrazione non disponibile": "Recording unavailable",
    "Registrazione non salvata": "Recording not saved",
    "Registrazione interrotta": "Recording interrupted",
    "ffmpeg si \u00e8 chiuso prima del previsto.":
        "ffmpeg exited unexpectedly.",
    "ffmpeg non trovato o registrazione gi\u00e0 attiva.":
        "ffmpeg not found or recording already active.",
    "Nessun file registrato.": "No recorded file.",
    "Scorciatoia non valida (es. ctrl+alt+space).":
        "Invalid shortcut (e.g. ctrl+alt+space).",
    "Scorciatoia gi\u00e0 in uso da un altro programma.":
        "Shortcut already in use by another program.",
    "Scorciatoia globale non disponibile: {hotkey}":
        "Global shortcut unavailable: {hotkey}",
    "La registrazione \u00e8 solo video; l'OCR \u00e8 opzionale. Il collegamento "
    "telefono usa la LAN via HTTP.":
        "Recording is video only; OCR is optional. The phone link uses the LAN "
        "over HTTP.",
    "Comandi": "Commands",
    "Comandi\u2026": "Commands\u2026",
    "Digita un comando\u2026": "Type a command\u2026",
    "Apri le impostazioni": "Open settings",
    "Mappa": "Map",
    "Workmap e sessioni": "Workmap and sessions",
    "Cronologia appunti": "Clipboard history",
    "Timer, Pomodoro e cronometro": "Timers, Pomodoro and stopwatch",
    "Cronologia notifiche": "Notification history",
    "Cattura lo schermo": "Capture the screen",
    "Avvia o ferma la registrazione": "Start or stop recording",
    "Richieste di approvazione": "Approval requests",
    "Trasferisci file dal telefono": "Transfer files from your phone",
    # record wall (Navidrome)
    "Record Wall": "Record Wall",
    "Record wall": "Record wall",
    "Record Wall\u2026": "Record Wall\u2026",
    "Muro dei dischi Navidrome": "Navidrome record wall",
    "Connetti a Navidrome": "Connect to Navidrome",
    "Indirizzo del server, utente e password. Viene salvato solo il "
    "token Subsonic, mai la password.":
        "Server address, user and password. Only the Subsonic token is "
        "saved, never the password.",
    "Server": "Server",
    "Utente": "User",
    "Password": "Password",
    "Connetti": "Connect",
    "Connetti\u2026": "Connect\u2026",
    "Connessione\u2026": "Connecting\u2026",
    "Connessione non riuscita.": "Connection failed.",
    "Cambia server": "Change server",
    "Rimescola": "Shuffle",
    "Carica 24 dischi nuovi": "Load 24 new records",
    "Carico il muro\u2026": "Loading the wall\u2026",
    "Carico l'album\u2026": "Loading the album\u2026",
    "Nessun album nella libreria.": "No albums in the library.",
    "Questo album non ha brani.": "This album has no tracks.",
    "Scegli un disco dalla mensola": "Pick a record from the shelf",
    "Passa su un disco \u2014 clic per ascoltare":
        "Hover a record \u2014 click to listen",
    "Riproduci": "Play",
    "In pausa": "Paused",
    "Brano precedente": "Previous track",
    "Brano successivo": "Next track",
    "Fine lato A": "End of side A",
    "Errore di riproduzione": "Playback error",
    "Il tuo muro dei dischi": "Your record wall",
    "Chiudi": "Close",
    "Sorgente": "Source",
    "Connetti a Spotify": "Connect to Spotify",
    "Connetti a Sonora": "Connect to Sonora",
    "Server Sonora/Navidrome, utente e password. Viene salvato "
    "solo il token Subsonic, mai la password.":
        "Sonora/Navidrome server, user and password. Only the Subsonic "
        "token is saved, never the password.",
    "Scegli se gli album arrivano da Sonora o da Spotify":
        "Choose whether albums come from Sonora or Spotify",
    "Seleziona un disco": "Select a record",
    "Scegli": "Choose",
    "Carico i brani\u2026": "Loading tracks\u2026",
    "Nessun brano": "No tracks",
    "brani": "tracks",
    "brano": "track",
    "Passa su un disco \u2014 clic per selezionare":
        "Hover a record \u2014 click to select",
    "Passa su un disco \u2014 clic o trascina sul piatto":
        "Hover a record \u2014 click or drag it onto the deck",
    "Legge solo gli album salvati nella tua libreria Spotify. "
    "Nessuna password: l'accesso avviene nel browser.":
        "Reads only the albums saved in your Spotify library. No password: "
        "sign-in happens in the browser.",
    "Client ID Spotify": "Spotify Client ID",
    "Client ID dell'app Spotify": "Spotify app Client ID",
    "Crea un'app su developer.spotify.com, aggiungi il Redirect URI "
    "http://127.0.0.1:8888/callback e incolla qui il Client ID. "
    "Serve Spotify Premium; per aprire i brani serve l'app Spotify.":
        "Create an app on developer.spotify.com, add the Redirect URI "
        "http://127.0.0.1:8888/callback and paste the Client ID here. "
        "Spotify Premium is required; opening tracks uses the Spotify app.",
    "Connetti con Spotify": "Connect with Spotify",
    "Guida API": "API guide",
    "Cambia account": "Change account",
    "Apro Spotify\u2026": "Opening Spotify\u2026",
    "Apri": "Open",
    "Apri in Spotify": "Open in Spotify",
    "Aperto in Spotify": "Opened in Spotify",
    "Premi play o trascina la puntina per aprire in Spotify":
        "Press play or drag the needle to open in Spotify",
    "Inserisci il Client ID dell'app Spotify.":
        "Enter the Spotify app Client ID.",
    # phone transfer dialog (LAN)
    "Telefono": "Phone",
    "Telefono\u2026": "Phone\u2026",
    "Indirizzo di rete": "Network address",
    "Invia file all'isola o scarica quelli presenti.":
        "Send files to the island or download the ones already there.",
    "QR non disponibile: usa il link.": "QR unavailable: use the link.",
    "Copia link": "Copy link",
    "Link copiato": "Link copied",
    "Riavvia": "Restart",
    "Aggiorna": "Refresh",
    "Scade tra": "Expires in",
    "Sessione scaduta": "Session expired",
    "File ricevuto:": "File received:",
    "File sull'isola": "Files on the island",
    "Nessun file sull'isola.": "No files on the island.",
    "Scaricabile dalla pagina del telefono": "Downloadable from the phone page",
    "Impossibile avviare il server di trasferimento.":
        "Could not start the transfer server.",
    "Stessa Wi-Fi \u00b7 link valido 10 minuti \u00b7 server attivo solo con "
    "questa finestra aperta":
        "Same Wi-Fi \u00b7 link valid for 10 minutes \u00b7 server active only "
        "while this window is open",
    # LAN page (rendered by transfer.py in the UI language)
    "Trasferimento": "Transfer",
    "Scegli un file": "Choose a file",
    "oppure trascinalo qui": "or drag it here",
    "chiudi la finestra sull'isola per interrompere.":
        "close the window on the island to stop.",
    "Solo nella stessa rete Wi-Fi. La pagina scade da sola.":
        "Same Wi-Fi network only. The page expires on its own.",
    "La connessione non \u00e8 cifrata (HTTP): usala solo sulla tua rete.":
        "The connection is not encrypted (HTTP): use it only on your network.",
    "Invio": "Sending",
    "Errore:": "Error:",
    "troppo grande": "too large",
    "rete": "network",
    "scaduta": "expired",
    # tray / app
    "Mostra / Nascondi": "Show / Hide",
    "Espandi / Comprimi": "Expand / Collapse",
    "Modalit\u00e0 concentrazione": "Focus mode",
    "Nascondi a schermo intero": "Hide in fullscreen",
    "Nascondi dopo": "Hide after",
    "30 secondi": "30 seconds",
    "1 minuto": "1 minute",
    "2 minuti": "2 minutes",
    "5 minuti": "5 minutes",
    "Mai": "Never",
    "Avvia all'accensione": "Launch at startup",
    "Sposta sul monitor attivo": "Move to active monitor",
    "Prova notifica": "Test notification",
    "Estensione Chrome": "Chrome extension",
    "Estensione Chrome\u2026": "Chrome extension\u2026",
    "Temperatura CPU": "CPU temperature",
    "Temperatura CPU\u2026": "CPU temperature\u2026",
    "Impostazioni\u2026": "Settings\u2026",
    "Esci": "Quit",
    "Impossibile aggiornare l'avvio automatico": "Could not update launch at startup",
    "La lingua sar\u00e0 applicata completamente al prossimo avvio.":
        "The language will be fully applied at the next start.",
    "Su Linux la temperatura viene letta automaticamente da /sys.":
        "On Linux the temperature is read automatically from /sys.",
    "Script di configurazione non trovato.": "Setup script not found.",
    "Configurazione annullata.": "Setup cancelled.",
    "Conferma il prompt di Windows: tra qualche secondo compare la temperatura.":
        "Confirm the Windows prompt: the temperature will appear in a few seconds.",
    "Attiva Modalit\u00e0 sviluppatore, scegli \u201cCarica estensione non "
    "pacchettizzata\u201d e seleziona la cartella extension.":
        "Turn on Developer mode, choose \u201cLoad unpacked\u201d and select the "
        "extension folder.",
    "L'isola resta nascosta. Disattivala dal menu della tray.":
        "The island stays hidden. Turn it off from the tray menu.",
    "L'isola resta nascosta. Riattivala da menu \u2192 Modalit\u00e0 concentrazione.":
        "The island stays hidden. Turn it back on from menu \u2192 Focus mode.",
    "cursore in alto al centro per mostrarla":
        "move the cursor to the top centre to show it",
    # conversion wheel
    "scegli formato": "choose format",
    "nessun formato": "no format",
    "Immagine": "Image",
    "Documento": "Document",
    "Video": "Video",
    "Audio": "Audio",
    "Archivio": "Archive",
    # weather descriptions
    "Meteo": "Weather",
    "Sereno": "Clear",
    "Prev. sereno": "Mostly clear",
    "Parz. nuvoloso": "Partly cloudy",
    "Nuvoloso": "Cloudy",
    "Nebbia": "Fog",
    "Nebbia gelata": "Freezing fog",
    "Pioviggine": "Drizzle",
    "Pioviggine gelata": "Freezing drizzle",
    "Pioggia": "Rain",
    "Pioggia forte": "Heavy rain",
    "Pioggia gelata": "Freezing rain",
    "Neve": "Snow",
    "Neve forte": "Heavy snow",
    "Granelli di neve": "Snow grains",
    "Rovesci": "Showers",
    "Rovesci forti": "Heavy showers",
    "Rovesci di neve": "Snow showers",
    "Temporale": "Thunderstorm",
}


def language() -> str:
    return _LANGUAGE


def set_language(code: str) -> None:
    global _LANGUAGE
    _LANGUAGE = "en" if str(code).strip().lower().startswith("en") else "it"


def t(text: str) -> str:
    if _LANGUAGE == "en":
        return EN.get(text, text)
    return text


def _months() -> tuple[str, ...]:
    return MONTHS_EN if _LANGUAGE == "en" else MONTHS_IT


def _days() -> tuple[str, ...]:
    return DAYS_EN if _LANGUAGE == "en" else DAYS_IT


def month_name(index: int, capitalize: bool = False) -> str:
    name = _months()[int(index) % 12]
    return name[:1].upper() + name[1:] if capitalize else name


def day_name(index: int) -> str:
    return _days()[int(index) % 7]


def week_letters() -> tuple[str, ...]:
    return WEEK_EN if _LANGUAGE == "en" else WEEK_IT


def init_from_config(cfg: dict) -> None:
    set_language(str(cfg.get("language") or config.DEFAULT_CONFIG["language"]))
