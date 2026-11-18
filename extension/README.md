# Guida: estensione Chrome per Dynamic Island

Serve a mostrare la **percentuale esatta** dei download di Chrome, Edge e Brave
nell'isola. Chrome non salva la percentuale su disco mentre scarica: la tiene in
memoria e la scrive solo a download finito. L'estensione legge quei dati
dall'API `chrome.downloads` e li invia all'isola su `127.0.0.1:8765`.

L'installazione va fatta **una volta sola** e richiede circa un minuto.

---

## Prima di iniziare

- Dynamic Island deve essere in esecuzione (icona nella tray).
- La cartella `extension` del progetto deve restare dove si trova: Chrome la carica
  da lì, se la sposti o la cancelli l'estensione smette di funzionare.

Il modo più rapido per aprire tutto: **menu dell'isola → Estensione Chrome…**
Si apre la cartella `extension`. Su Linux la pagina delle estensioni va aperta a
mano (`chrome://extensions`).

---

## Installazione su Chrome

1. Apri una nuova scheda e vai su `chrome://extensions`.
   (In alternativa: menu ⋮ → Estensioni → Gestisci estensioni.)

2. In alto a destra attiva **Modalità sviluppatore**.
   Compare una barra con i pulsanti "Carica estensione non pacchettizzata", "Pacchettizza estensione", ecc.

3. Premi **Carica estensione non pacchettizzata**.

4. Si apre la finestra per scegliere una cartella. Vai nella cartella del progetto
   e seleziona la cartella **`extension`**, poi premi **Seleziona cartella**.

5. Ora nella lista compare la scheda **Dynamic Island Bridge**.
   Non ha pulsanti da premere: lavora in background.

Fatto. La prossima volta che scarichi un file da Chrome, l'isola mostra
`Download · 42% · 12,3 MB / 29,4 MB · 3,1 MB/s`.

---

## Installazione su Edge

Identica, ma la pagina è `edge://extensions` (menu … → Estensioni → Gestisci estensioni).
La voce **Modalità sviluppatore** è in basso a sinistra nella barra laterale.

## Installazione su Brave

Pagina `brave://extensions`, per il resto identico a Chrome.

---

## Come verificare che funzioni

1. Lascia Dynamic Island aperta.
2. Scarica un file di qualche MB da Chrome (per esempio un'immagine grande o un archivio).
3. Passa il cursore in alto al centro per espandere l'isola: nella sezione
   **Download** deve apparire la percentuale che avanza, con MB scaricati/totali e velocità.

Se la percentuale non compare, controlla in ordine:

- **L'app è aperta?** Se Dynamic Island è chiusa l'estensione non ha a chi inviare i dati.
- **L'estensione è attiva?** In `chrome://extensions` la scheda *Dynamic Island Bridge*
  deve essere accesa (interruttore blu). Se è disattivata, riaccendila.
- **La cartella esiste ancora?** Se hai spostato `C:\Users\utente\DynamicIsland\extension`,
  ricarica l'estensione dalla nuova posizione (passo 3) oppure rimettila al suo posto.
- **Porta occupata?** L'isola usa `127.0.0.1:8765`. Se un altro programma la occupa,
  nel log `%APPDATA%\DynamicIsland\island.log` (Windows) o
  `~/.config/dynamic-island/island.log` (Linux) trovi
  `download bridge: port busy`. Chiudi il programma che la usa e riavvia l'isola.
- **Riavvia l'estensione:** in `chrome://extensions` premi l'icona ↻ sulla scheda
  *Dynamic Island Bridge*, poi riprova il download.

Puoi anche controllare a mano che l'isola risponda: apri nel browser
`http://127.0.0.1:8765/ping` → deve rispondere `{"ok": true, "app": "dynamic-island"}`.

---

## Note

- L'estensione parla solo con `127.0.0.1:8765`: nessun dato esce dal computer.
- Chrome può sospendere le estensioni in background; un allarme ogni minuto la risveglia
  e riprende il monitoraggio quando c'è un download attivo.
- Non serve alcuna configurazione nell'app: se l'estensione c'è, la percentuale compare;
  se non c'è, l'isola mostra comunque una barra animata con MB e velocità.
- Per disinstallarla: `chrome://extensions` → *Dynamic Island Bridge* → **Rimuovi**.
