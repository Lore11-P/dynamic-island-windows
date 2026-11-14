# Estensione Chrome per Dynamic Island

Chrome non espone la percentuale dei download in corso su disco: la tiene in memoria
e la scrive nel database della cronologia solo a download finito. Questa estensione
legge i dati dall'API `chrome.downloads` e li invia all'isola su `127.0.0.1:8765`.

## Installazione (una volta sola)

1. Apri `chrome://extensions` (funziona anche su Edge: `edge://extensions`, e su Brave: `brave://extensions`).
2. Attiva **Modalità sviluppatore** in alto a destra.
3. Premi **Carica estensione non pacchettizzata**.
4. Seleziona questa cartella `extension`.

Fatto: da quel momento l'isola mostra la percentuale esatta dei download del browser.

## Note

- L'estensione parla solo con `127.0.0.1:8765`, quindi non esce dal computer.
- Se Dynamic Island non è in esecuzione l'estensione non fa nulla.
- Chrome può sospendere l'estensione in background: un allarme ogni minuto la risveglia
  e riprende il monitoraggio quando c'è un download attivo.
