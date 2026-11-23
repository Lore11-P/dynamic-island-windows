# Changelog

## Non rilasciato

### Added

- **Porting Linux** — avvio con `install.sh` / `run.sh`, musica via MPRIS
  (`playerctl`), Bluetooth via `bluetoothctl`, temperatura CPU da
  `/sys/class/hwmon`, percorsi XDG per config e download, autostart `.desktop`,
  click-through con maschera X11 e percorsi Chrome/Steam/Edge/Brave per Linux.
- **Pannello orizzontale** — l'isola si apre su tre colonne invece di allungarsi
  verso il basso: ora, data e mini calendario a sinistra, musica/download/agenti
  al centro, sistema/OpenCode/Bluetooth a destra. Se una colonna è vuota viene
  nascosta e il pannello si restringe.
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

### Minor changes

- **Modalità concentrazione** — l'isola non compare più mentre la modalità è
  attiva: niente hover, niente notifiche, niente comparsa dalla zona in alto.
  Si riattiva solo dal menu della tray e lo stato resta attivo anche dopo un
  riavvio dell'app.
