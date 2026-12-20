# Roadmap

Current: M2 · Updated: 2026-12-20

## M1 · Progettazione [done]
Goal: flusso di studio, strumenti e requisiti decisi.
- [x] M1.1 Definire il flusso: estrazione → Progetto Claude → ciclo per capitolo → ripasso
- [x] M1.2 Scegliere gli strumenti (Jellypod, Xmind, draw.io, Quiz Me, quiz e voce di Claude)
- [x] M1.3 Definire requisiti dell'app di estrazione e struttura delle cartelle
- [x] M1.4 Stimare tempi e ordine dei lavori

## M2 · Estrazione PDF [in progress]
Goal: da un PDF si ottengono un .md per capitolo e le immagini scelte, con un .exe scaricabile.
- [ ] M2.1 Verificare che i PDF abbiano testo selezionabile
- [x] M2.2 Creare il repository pubblico AiTutor
- [x] M2.3 Scrivere il motore di estrazione (capitoli, pulizia, immagini, complessivo.md)

## M5 · App con interfaccia [planned]
Goal: l'estrazione si fa da una finestra Windows con anteprima.
- [x] M5.1 Rivedere la grafica della finestra
- [x] M5.2 Aggiungere root di lavoro e data di sessione per ogni PDF
- [x] M5.3 Aggiungere prelettura e capitoli creati a mano
- [x] M5.4 Aggiungere anteprima pagina/testo e scelta immagini allega/salta
- [ ] M5.5 Convertire e caricare tutti i PDF con l'app

- [ ] M2.4 Configurare GitHub Actions per creare l'.exe nelle Release
- [ ] M2.5 Scrivere il README con l'avviso di Windows

## M3 · Prova su un capitolo [planned]
Goal: il ciclo completo funziona su un capitolo reale.
- [ ] M3.1 Creare il Progetto Claude e caricare un capitolo
- [ ] M3.2 Scrivere le istruzioni del Progetto (tutor, protocollo orale, Registro)
- [ ] M3.3 Installare Jellypod e Quiz Me, collegare Xmind e draw.io
- [ ] M3.4 Eseguire il ciclo completo su un capitolo
- [ ] M3.5 Verificare Quiz Me su claude.ai, orale con istruzioni del Progetto e Registro
- [ ] M3.6 Correggere ciò che non funziona

## M4 · Skill AiTutor [planned]
Goal: un comando esegue il ciclo di studio di un capitolo.
- [ ] M4.1 Scrivere il comando "studia capitolo N" con creazione della dispensa
- [ ] M4.2 Scrivere il comando "ripasso" basato sul Registro
- [ ] M4.3 Scrivere il comando "simulazione esame"
- [ ] M4.4 Scrivere il comando "piano di studio" sulle date di sessione
- [ ] M4.5 Aggiungere il link di download dell'.exe al primo avvio
- [ ] M4.6 Confermare la grafica dei materiali e creare il Design System
