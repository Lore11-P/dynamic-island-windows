# Changelog

## Non rilasciato

### Added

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

### Minor changes

- **Licenza MIT** — aggiunto `LICENSE` e aggiornata la sezione Licenza del README.
- **Sicurezza** — il bridge dei download accetta solo richieste JSON da
  estensioni Chrome/Edge/Brave, non più da qualsiasi pagina web; l'helper della
  temperatura CPU viene installato in `%ProgramData%` con permessi di sola
  lettura per l'utente, non eseguito dalla cartella del progetto.
- **Modalità concentrazione** — l'isola non compare più mentre la modalità è
  attiva: niente hover, niente notifiche, niente comparsa dalla zona in alto.
  Si riattiva solo dal menu della tray e lo stato resta attivo anche dopo un
  riavvio dell'app.
