# AiTutor

AiTutor è un'app per Windows che estrae da un PDF i capitoli, il testo e le immagini
scelte, salvando ogni capitolo in un file `.md` (con frontmatter YAML) insieme a un
`complessivo.md` che riassume tutto. Utile per preparare materiali di studio da
caricare in un progetto Claude.

## Scaricare e aprire

1. Vai alla pagina Release di AiTutor su GitHub:
   https://github.com/cwebit1/AiTutor/releases
2. Scarica l'ultimo `AiTutor.exe`.
3. Eseguilo: non serve installare Python.

### Avviso di Windows (SmartScreen)

L'exe non è firmato digitalmente, quindi Windows SmartScreen potrebbe mostrare
"PC protetto da Windows". Per aprirlo:

1. Clicca su "Ulteriori informazioni".
2. Clicca su "Esegui comunque".

Fall **solo se il file scaricato proviene da questa pagina Release ufficiale**.
Per verificare che il file non sia stato alterato, confronta il suo SHA-256 con
quello pubblicato nella Release:

```powershell
Get-FileHash .\AiTutor.exe -Algorithm SHA256
```

Confronta il valore ottenuto con il contenuto di `AiTutor.exe.sha256` allegato alla
Release. I due hash devono coincidere.

Non consigliamo mai di disattivare l'antivirus o SmartScreen.

## Uso in pochi passi

1. Avvia `AiTutor.exe`.
2. Scegli il PDF da elaborare ("Scegli PDF").
3. Scegli la cartella di lavoro dove salvare i risultati ("Cartella di lavoro").
4. Controlla i capitoli rilevati nella lista a sinistra (puoi aggiungerli,
   modificarli o eliminarli a mano).
5. Seleziona una pagina per vederne l'anteprima e il testo estratto.
6. Per ogni capitolo scegli quali immagini allegare o saltare (checkbox
   "allea"/"salta", più "allea tutte"/"salta tutte").
7. Imposta la data di sessione (opzionale) e clicca su "Estrai selezionati"
   oppure "Estrai tutto".

I risultati vengono salvati nella cartella di lavoro sotto `main/`:

```
main/
  01 - Capitolo Uno/
    capitolo.md
    immagini/
  02 - Capitolo Due/
    capitolo.md
    immagini/
  complessivo.md
```

Ogni `capitolo.md` inizia con un frontmatter YAML (`capitolo`, `pdf`, `pagine` e,
se impostata, `sessione`).

## Limiti

- Serve un PDF con testo selezionabile. Non funziona su scansioni o immagini
  senza strato di testo (serve prima un OCR).
- L'app è pensata per l'estrazione di testi di studio, non per elaborazione
  massiva di documenti.

## Avvio dal sorgente (sviluppatori)

1. Clona il repository: `git clone https://github.com/cwebit1/AiTutor.git`
2. Crea un ambiente virtuale e installa le dipendenze:
   ```powershell
   python -m pip install -r requirements.txt
   ```
3. Avvia l'app: `python scripts/estrai_pdf.py` (apre la finestra) oppure
   `python scripts/finestra.py --autotest` per l'autotest senza finestra.

I test si eseguono con `pytest` (dipendenza di sviluppo in `requirements-dev.txt`).

## Licenza

AiTutor è distribuito sotto licenza AGPL-3.0 (vedi file `LICENSE`).
Utilizza PyMuPDF e PyMuPDF4LLM, anch'essi AGPL.

## Note

- Il repository è pubblico: non inserire mai PDF, testi estratti o percorsi
  personali nei commit.
- Non pubblicare screenshot che contengano dati personali.
