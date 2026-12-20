"""Finestra tkinter per l'estrazione PDF con anteprima (AiTutor M5).

Da una finestra Windows si controllano capitoli, testo e immagini prima di
salvare. Avviata da `scripts/estrai_pdf.py` quando il programma parte senza
argomenti.
"""

from __future__ import annotations

import io
import json
import os
import shutil
import struct
import sys
import tempfile
import threading
import tkinter as tk
import zlib
import pymupdf as fitz
from tkinter import ttk, filedialog, messagebox
from datetime import datetime

# Nell'exe senza console (PyInstaller --windowed) sys.stdout e sys.stderr
# possono essere None: ogni print farebbe crashare l'app. Sostituiscili con
# un flusso nullo prima di importare il motore, che all'import stampa un
# suggerimento su pymupdf_layout. Gli errori veri vengono scritti su file
# con _scrivi_autotest_log, non su stdout/stderr.
if sys.stdout is None:
    sys.stdout = open(os.devnull, "w")
if sys.stderr is None:
    sys.stderr = open(os.devnull, "w")

try:  # eseguita come script dentro scripts/
    from estrai_pdf import (
        EstrazioneErrore,
        estrai_headless,
        rileva_capitoli,
        testo_pagina,
        immagini_pagina,
        estrai_capitolo_into_main,
        scrivi_complessivo,
        capitoli_esistenti,
        prossimo_numero,
        leggi_frontmatter,
        nome_valido,
    )
except ImportError:  # eseguita come modulo scripts.finestra
    from scripts.estrai_pdf import (  # type: ignore
        EstrazioneErrore,
        estrai_headless,
        rileva_capitoli,
        testo_pagina,
        immagini_pagina,
        estrai_capitolo_into_main,
        scrivi_complessivo,
        capitoli_esistenti,
        prossimo_numero,
        leggi_frontmatter,
        nome_valido,
    )

_APPDATA = os.environ.get("APPDATA") or os.path.expanduser("~")
CONFIG_FILE = os.path.join(_APPDATA, "AiTutor", "workdir.json")


def _carica_workdir() -> str:
    try:
        with open(CONFIG_FILE, "r", encoding="utf-8") as f:
            dati = json.load(f)
        percorso = dati.get("workdir", "")
        if percorso and os.path.isdir(percorso):
            return percorso
    except Exception:
        pass
    return ""


def _salva_workdir(percorso: str) -> None:
    try:
        os.makedirs(os.path.dirname(CONFIG_FILE), exist_ok=True)
        with open(CONFIG_FILE, "w", encoding="utf-8") as f:
            json.dump({"workdir": percorso}, f, ensure_ascii=False, indent=2)
    except Exception:
        pass


def _valida_sessione(valore: str) -> str | None:
    """Restituisce la sessione in formato ISO se valida, None se vuota.

    Solleva ValueError se non vuota e non e' una data valida.
    """
    valore = (valore or "").strip()
    if not valore:
        return None
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y"):
        try:
            return datetime.strptime(valore, fmt).strftime("%Y-%m-%d")
        except ValueError:
            continue
    raise ValueError("Data di sessione non valida (usa gg/mm/aaaa o aaaa-mm-gg).")


class FinestraApp:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title("AiTutor - Estrazione PDF")
        self.root.resizable(True, True)

        self.pdf_path = ""
        self.workdir = _carica_workdir()
        self.sessione = ""
        self.doc = None
        self.totale_pagine = 0
        self.capitoli: list[dict] = []  # {titolo,start,end,checked,origine,immagini_nomi}
        self.capitolo_sel: int | None = None
        self.pagina_corrente = 0
        self.viste: set = set()
        self.immagini_capitolo: list = []  # ImmagineInfo del capitolo selezionato
        self.img_vars: dict[str, tk.BooleanVar] = {}
        self.estraendo = False
        self.cartella_risultato = ""

        self._build_ui()
        self._aggiorna_stato("Pronto.")

    # ------------------------------------------------------------------ UI
    def _build_ui(self) -> None:
        outer = ttk.Frame(self.root, padding=10)
        outer.grid(column=0, row=0, sticky="nsew")
        self.root.columnconfigure(0, weight=1)
        self.root.rowconfigure(0, weight=1)

        # ---- barra superiore: PDF, lavoro, sessione
        top = ttk.Frame(outer)
        top.grid(column=0, row=0, sticky="ew", pady=(0, 8))
        top.columnconfigure(1, weight=1)
        top.columnconfigure(3, weight=1)

        ttk.Label(top, text="File PDF:").grid(column=0, row=0, sticky="w")
        self.entry_pdf = ttk.Entry(top, textvariable=tk.StringVar(value=""), width=52)
        self.entry_pdf.grid(column=1, row=0, padx=(6, 4), pady=2, sticky="ew")
        ttk.Button(top, text="Sfoglia PDF…", command=self._scegli_pdf).grid(
            column=2, row=0, padx=4, pady=2
        )

        ttk.Label(top, text="Cartella di lavoro:").grid(column=0, row=1, sticky="w")
        self.entry_dir = ttk.Entry(top, textvariable=tk.StringVar(value=self.workdir), width=52)
        self.entry_dir.grid(column=1, row=1, padx=(6, 4), pady=2, sticky="ew")
        ttk.Button(top, text="Cambia", command=self._scegli_cartella).grid(
            column=2, row=1, padx=4, pady=2
        )

        ttk.Label(top, text="Sessione:").grid(column=3, row=0, sticky="e", padx=(10, 2))
        self.entry_sessione = ttk.Entry(top, width=14)
        self.entry_sessione.insert(0, self.sessione)
        self.entry_sessione.grid(column=4, row=0, padx=2, pady=2)

        # ---- area centrale a 3 riquadri
        self.paned = ttk.PanedWindow(outer, orient=tk.HORIZONTAL)
        self.paned.grid(column=0, row=1, sticky="nsew")
        outer.columnconfigure(0, weight=1)
        outer.rowconfigure(1, weight=1)

        self._riquadro_capitoli()
        self._riquadro_pagina()
        self._riquadro_testo()

        # ---- immagini del capitolo selezionato
        img_frame = ttk.LabelFrame(outer, text="Immagini del capitolo selezionato")
        img_frame.grid(column=0, row=2, sticky="ew", pady=(8, 4))
        self.img_container = ttk.Frame(img_frame)
        self.img_container.pack(fill="x", padx=6, pady=4)
        btn_img = ttk.Frame(img_frame)
        btn_img.pack(fill="x", padx=6, pady=(0, 4))
        ttk.Button(btn_img, text="Allega tutte", command=self._allega_tutte).pack(side="left", padx=2)
        ttk.Button(btn_img, text="Salta tutte", command=self._salta_tutte).pack(side="left", padx=2)

        # ---- barra inferiore: avanzamento + estrazione
        bottom = ttk.Frame(outer)
        bottom.grid(column=0, row=3, sticky="ew", pady=(6, 0))
        bottom.columnconfigure(0, weight=1)

        self.progress = ttk.Progressbar(
            bottom, orient="horizontal", mode="determinate"
        )
        self.progress.grid(column=0, row=0, columnspan=2, sticky="ew", pady=(0, 4))

        btn_box = ttk.Frame(bottom)
        btn_box.grid(column=0, row=1, columnspan=2, sticky="e")
        self.btn_estrai_sel = ttk.Button(
            btn_box, text="Estrai selezionati", command=self._estrai_selezionati
        )
        self.btn_estrai_sel.pack(side="left", padx=4)
        self.btn_estrai_tutto = ttk.Button(
            btn_box, text="Estrai tutto", command=self._estrai_tutto
        )
        self.btn_estrai_tutto.pack(side="left", padx=4)

        self.stato_var = tk.StringVar(value="Pronto.")
        ttk.Label(bottom, textvariable=self.stato_var).grid(
            column=0, row=2, columnspan=2, sticky="w"
        )

        self._aggiorna_bottoni()

    def _riquadro_capitoli(self) -> None:
        frame = ttk.LabelFrame(self.paned, text="CAPITOLI")
        self.paned.add(frame, weight=1)
        frame.columnconfigure(0, weight=1)
        frame.rowconfigure(1, weight=1)

        cols = ("sel", "titolo", "pagine")
        self.tree = ttk.Treeview(frame, columns=cols, show="headings", selectmode="browse")
        self.tree.heading("sel", text="☐")
        self.tree.heading("titolo", text="Titolo")
        self.tree.heading("pagine", text="Pagine")
        self.tree.column("sel", width=40, anchor="center", stretch=False)
        self.tree.column("titolo", width=170)
        self.tree.column("pagine", width=70, anchor="center")
        self.tree.grid(column=0, row=1, sticky="nsew", padx=6, pady=6)
        self.tree.bind("<ButtonRelease-1>", self._on_tree_click)
        vsb = ttk.Scrollbar(frame, orient="vertical", command=self.tree.yview)
        vsb.grid(column=1, row=1, sticky="ns")
        self.tree.configure(yscrollcommand=vsb.set)

        bar = ttk.Frame(frame)
        bar.grid(column=0, row=2, columnspan=2, sticky="ew", padx=6, pady=(0, 6))
        ttk.Button(bar, text="+ nuovo cap.", command=self._nuovo_capitolo).pack(side="left", padx=2)
        ttk.Button(bar, text="Modifica", command=self._modifica_capitolo).pack(side="left", padx=2)
        ttk.Button(bar, text="Elimina", command=self._elimina_capitolo).pack(side="left", padx=2)

    def _riquadro_pagina(self) -> None:
        frame = ttk.LabelFrame(self.paned, text="PAGINA PDF")
        self.paned.add(frame, weight=1)
        frame.columnconfigure(0, weight=1)
        frame.rowconfigure(1, weight=1)

        self.page_label = ttk.Label(frame, anchor="center")
        self.page_label.grid(column=0, row=1, sticky="nsew", padx=6, pady=6)

        nav = ttk.Frame(frame)
        nav.grid(column=0, row=2, sticky="ew", padx=6, pady=(0, 6))
        ttk.Button(nav, text="◀", command=self._pagina_indietro).pack(side="left")
        self.pagina_var = tk.StringVar(value="pag. 0/0")
        ttk.Label(nav, textvariable=self.pagina_var).pack(side="left", padx=8)
        ttk.Button(nav, text="▶", command=self._pagina_avanti).pack(side="left")

    def _riquadro_testo(self) -> None:
        frame = ttk.LabelFrame(self.paned, text="TESTO ESTRATTO")
        self.paned.add(frame, weight=2)
        frame.columnconfigure(0, weight=1)
        frame.rowconfigure(1, weight=1)

        self.testo = tk.Text(frame, wrap="word", state="disabled", padx=6, pady=6)
        self.testo.grid(column=0, row=1, sticky="nsew", padx=6, pady=6)
        vsb = ttk.Scrollbar(frame, orient="vertical", command=self.testo.yview)
        vsb.grid(column=1, row=1, sticky="ns")
        self.testo.configure(yscrollcommand=vsb.set)

    # -------------------------------------------------------------- azioni
    def _aggiorna_stato(self, msg: str) -> None:
        self.stato_var.set(msg)

    def _aggiorna_bottoni(self) -> None:
        attivo = bool(self.pdf_path and self.workdir and os.path.isdir(self.workdir))
        self.btn_estrai_sel.configure(state="normal" if attivo and self.capitoli else "disabled")
        self.btn_estrai_tutto.configure(state="normal" if attivo and self.capitoli else "disabled")

    def _scegli_pdf(self) -> None:
        percorso = filedialog.askopenfilename(
            title="Seleziona un PDF", filetypes=[("PDF", "*.pdf")]
        )
        if not percorso:
            return
        self.pdf_path = percorso
        self.entry_pdf.configure(state="normal")
        self.entry_pdf.delete(0, "end")
        self.entry_pdf.insert(0, percorso)
        self.entry_pdf.configure(state="readonly")
        if not self.workdir:
            self.workdir = os.path.dirname(percorso)
            self.entry_dir.configure(state="normal")
            self.entry_dir.delete(0, "end")
            self.entry_dir.insert(0, self.workdir)
            self.entry_dir.configure(state="readonly")
            _salva_workdir(self.workdir)
        self._carica_pdf()

    def _scegli_cartella(self) -> None:
        percorso = filedialog.askdirectory(title="Scegli la cartella di lavoro")
        if percorso:
            self.workdir = percorso
            self.entry_dir.configure(state="normal")
            self.entry_dir.delete(0, "end")
            self.entry_dir.insert(0, percorso)
            self.entry_dir.configure(state="readonly")
            _salva_workdir(percorso)
        self._aggiorna_bottoni()

    def _carica_pdf(self) -> None:
        """Apre il PDF e rileva i capitoli (prelettura, niente salvataggio)."""
        try:
            self.doc = fitz_open(self.pdf_path)
        except Exception as exc:  # pragma: no cover - difensivo
            messagebox.showerror("AiTutor - Errore", f"Impossibile aprire il PDF: {exc}")
            return
        self.totale_pagine = len(self.doc)
        try:
            capitoli, avviso = rileva_capitoli(self.pdf_path)
        except EstrazioneErrore as exc:
            messagebox.showerror("AiTutor - Errore", str(exc))
            self.doc.close()
            self.doc = None
            return
        self.capitoli = [
            {
                "titolo": c.titolo,
                "start": c.start,
                "end": c.end,
                "checked": True,
                "origine": c.origine,
            }
            for c in capitoli
        ]
        self._riempi_tree()
        self.capitolo_sel = 0 if self.capitoli else None
        if self.capitolo_sel is not None:
            self.tree.selection_set(self.tree.get_children()[0])
            self._mostra_capitolo(0)
        self._aggiorna_bottoni()
        if avviso:
            self._aggiorna_stato(avviso)
        else:
            self._aggiorna_stato(f"{len(self.capitoli)} capitoli rilevati (prelettura).")

    def _riempi_tree(self) -> None:
        self.tree.delete(*self.tree.get_children())
        for c in self.capitoli:
            sel = "☑" if c["checked"] else "☐"
            pagine = f"{c['start'] + 1}-{c['end'] + 1}"
            self.tree.insert(
                "", "end", values=(sel, c["titolo"], pagine),
            )

    def _tree_item_index(self, item) -> int:
        return self.tree.index(item)

    def _on_tree_click(self, event) -> None:
        regione = self.tree.identify_region(event.x, event.y)
        if regione != "cell":
            return
        colonna = self.tree.identify_column(event.x)
        item = self.tree.identify_row(event.y)
        if not item:
            return
        idx = self._tree_item_index(item)
        if colonna == "#1":  # colonna di selezione
            self._toggle_check(idx)
        else:
            self._seleziona_capitolo(idx)

    def _toggle_check(self, idx: int) -> None:
        self.capitoli[idx]["checked"] = not self.capitoli[idx]["checked"]
        self._riempi_tree()
        if self.capitolo_sel == idx:
            self.tree.selection_set(self.tree.get_children()[idx])
        self._aggiorna_stato(
            f"Capitolo {'selezionato' if self.capitoli[idx]['checked'] else 'deselezionato'}."
        )

    def _seleziona_capitolo(self, idx: int) -> None:
        self.capitolo_sel = idx
        self.tree.selection_set(self.tree.get_children()[idx])
        self.tree.see(self.tree.get_children()[idx])
        self._mostra_capitolo(idx)

    def _mostra_capitolo(self, idx: int) -> None:
        c = self.capitoli[idx]
        self.pagina_corrente = c["start"]
        self._mostra_pagina(c["start"])
        self._mostra_immagini_capitolo()

    def _mostra_pagina(self, numero: int) -> None:
        if not self.doc:
            return
        self.pagina_corrente = numero
        self.pagina_var.set(f"pag. {numero + 1}/{self.totale_pagine}")
        # immagine della pagina
        try:
            pix = self.doc[numero].get_pixmap(dpi=90)
        except Exception:
            return
        fd, percorso = tempfile.mkstemp(suffix=".png")
        os.close(fd)
        try:
            pix.save(percorso)
            img = tk.PhotoImage(file=percorso)
            self.page_label.configure(image=img)
            self.page_label.image = img
        finally:
            try:
                os.remove(percorso)
            except Exception:
                pass
        # testo della pagina (read-only)
        testo = testo_pagina(self.doc, numero)
        self.testo.configure(state="normal")
        self.testo.delete("1.0", "end")
        self.testo.insert("1.0", testo)
        self.testo.configure(state="disabled")
        c = self.capitoli[self.capitolo_sel] if self.capitolo_sel is not None else None
        if c:
            c = self.capitoli[self.capitolo_sel] if self.capitolo_sel is not None else None
        titolo = c["titolo"] if c else ""
        self._aggiorna_stato(f"Capitolo: {titolo} — pagina {numero + 1}")

    def _pagina_indietro(self) -> None:
        if self.capitolo_sel is None or not self.doc:
            return
        c = self.capitoli[self.capitolo_sel]
        if self.pagina_corrente > c["start"]:
            self._mostra_pagina(self.pagina_corrente - 1)

    def _pagina_avanti(self) -> None:
        if self.capitolo_sel is None or not self.doc:
            return
        c = self.capitoli[self.capitolo_sel]
        if self.pagina_corrente < c["end"]:
            self._mostra_pagina(self.pagina_corrente + 1)

    def _mostra_immagini_capitolo(self) -> None:
        """Mostra le immagini del capitolo selezionato con checkbox allea/salta."""
        for w in self.img_container.winfo_children():
            w.destroy()
        self.img_vars = {}
        self.immagini_capitolo = []
        if self.capitolo_sel is None or not self.doc:
            return
        c = self.capitoli[self.capitolo_sel]
        viste_cap: set = set()
        for pagina in range(c["start"], c["end"] + 1):
            for info in immagini_pagina(self.doc, self.doc[pagina], tempfile.gettempdir(), viste_cap):
                self.immagini_capitolo.append(info)
                var = tk.BooleanVar(value=True)  # all'inizio tutte su "allega"
                self.img_vars[info.nome] = var
                fila = ttk.Frame(self.img_container)
                fila.pack(fill="x", pady=1)
                cb = ttk.Checkbutton(
                    fila, text=info.nome, variable=var,
                    command=lambda n=info.nome: self._toggle_immagine(n),
                )
                cb.pack(side="left")
                ttk.Label(fila, text=f"({info.larghezza}x{info.altezza})").pack(side="left", padx=(6, 0))
        if not self.immagini_capitolo:
            ttk.Label(self.img_container, text="(nessuna immagine)").pack(anchor="w")

    def _toggle_immagine(self, nome: str) -> None:
        pass  # stato tenuto in self.img_vars

    def _allega_tutte(self) -> None:
        for var in self.img_vars.values():
            var.set(True)

    def _salta_tutte(self) -> None:
        for var in self.img_vars.values():
            var.set(False)

    def _immagini_scelte_capitolo(self, idx: int) -> set:
        """Nomi delle immagini da allegare per il capitolo idx."""
        # Ricostruisce le immagini del capitolo per sapere i nomi validi.
        c = self.capitoli[idx]
        scelte: set = set()
        if self.capitolo_sel == idx and self.immagini_capitolo:
            for info in self.immagini_capitolo:
                if self.img_vars.get(info.nome, tk.BooleanVar(value=True)).get():
                    scelte.add(info.nome)
        else:
            # capitolo non selezionato: si allegano tutte le sue immagini
            viste_cap: set = set()
            for pagina in range(c["start"], c["end"] + 1):
                for info in immagini_pagina(self.doc, self.doc[pagina], tempfile.gettempdir(), viste_cap):
                    scelte.add(info.nome)
        return scelte

    def _nuovo_capitolo(self) -> None:
        if self.capitolo_sel is None or not self.doc:
            return
        c = self.capitoli[self.capitolo_sel]
        nuovo = {
            "titolo": "Nuovo capitolo",
            "start": self.pagina_corrente,
            "end": self.pagina_corrente,
            "checked": True,
            "origine": "manuale",
        }
        inserisci = self.capitolo_sel + 1
        self.capitoli.insert(inserisci, nuovo)
        self._riempi_tree()
        self.tree.selection_set(self.tree.get_children()[inserisci])
        self.capitolo_sel = inserisci
        self._mostra_capitolo(inserisci)
        self._aggiorna_stato("Nuovo capitolo aggiunto.")

    def _elimina_capitolo(self) -> None:
        if self.capitolo_sel is None:
            return
        if not messagebox.askyesno("AiTutor", "Eliminare il capitolo selezionato?"):
            return
        del self.capitoli[self.capitolo_sel]
        self._riempi_tree()
        if self.capitoli:
            self.capitolo_sel = min(self.capitolo_sel, len(self.capitoli) - 1)
            self.tree.selection_set(self.tree.get_children()[self.capitolo_sel])
            self._mostra_capitolo(self.capitolo_sel)
        else:
            self.capitolo_sel = None
            self.page_label.configure(image="")
            self.testo.configure(state="normal")
            self.testo.delete("1.0", "end")
            self.testo.configure(state="disabled")
        self._aggiorna_stato("Capitolo eliminato.")

    def _modifica_capitolo(self) -> None:
        if self.capitolo_sel is None:
            return
        c = self.capitoli[self.capitolo_sel]
        import tkinter.simpledialog as sd

        titolo = sd.askstring("AiTutor", "Titolo del capitolo:", initialvalue=c["titolo"], parent=self.root)
        if titolo is None:
            return
        titolo = titolo.strip() or c["titolo"]
        try:
            start = sd.askinteger("AiTutor", "Pagina di inizio:", initialvalue=c["start"] + 1, minvalue=1, maxvalue=self.totale_pagine, parent=self.root)
            if start is None:
                return
            end = sd.askinteger("AiTutor", "Pagina di fine:", initialvalue=c["end"] + 1, minvalue=start, maxvalue=self.totale_pagine, parent=self.root)
            if end is None:
                return
        except Exception:
            return
        c["titolo"] = titolo
        c["start"] = start - 1
        c["end"] = end - 1
        self._riempi_tree()
        if self.capitolo_sel is not None:
            self.tree.selection_set(self.tree.get_children()[self.capitolo_sel])
        self._avvisi_capitoli()
        self._aggiorna_stato("Capitolo modificato.")

    def _avvisi_capitoli(self) -> None:
        """Avvisa su sovrapposizioni o pagine scoperte senza bloccare."""
        avvisi = []
        ordinati = sorted(
            [(i, c) for i, c in enumerate(self.capitoli)], key=lambda x: x[1]["start"]
        )
        coperti = [False] * self.totale_pagine
        for i, c in ordinati:
            for p in range(c["start"], c["end"] + 1):
                if coperti[p]:
                    avvisi.append(f'Sovrapposizione alla pagina {p + 1} ("{c["titolo"]}")')
                coperti[p] = True
        for p in range(self.totale_pagine):
            if not coperti[p]:
                avvisi.append(f"Pagina {p + 1} non coperta da nessun capitolo")
                break
        if avvisi:
            self._aggiorna_stato("; ".join(avvisi[:3]))

    def _in_test_mode(self) -> bool:
        return bool(os.environ.get("AITUTOR_FINESTRA_TEST"))

    def _after(self, ms: int, func, *args) -> None:
        """Esegue func dopo ms; se il mainloop non e' attivo (test), lo chiama diretto."""
        try:
            self.root.after(ms, func, *args)
        except (RuntimeError, tk.TclError):
            try:
                func(*args)
            except Exception:
                pass

    def _estrai_comuni(self, solo_selezionati: bool) -> None:
        if self.estraendo:
            return
        if not self.pdf_path or not self.workdir or not os.path.isdir(self.workdir):
            messagebox.showwarning("AiTutor", "Seleziona PDF e cartella di lavoro validi.")
            return
        try:
            sessione = _valida_sessione(self.entry_sessione.get())
        except ValueError as exc:
            messagebox.showerror("AiTutor - Errore", str(exc))
            return
        self.sessione = sessione or ""

        main_dir = os.path.join(self.workdir, "main")
        try:
            os.makedirs(main_dir, exist_ok=True)
        except OSError:
            messagebox.showerror("AiTutor", "La cartella di lavoro non è scrivibile.")
            return

        da_estrarre = [
            (i, c) for i, c in enumerate(self.capitoli)
            if c["checked"] or not solo_selezionati
        ]
        if not da_estrarre:
            messagebox.showwarning("AiTutor", "Nessun capitolo da estrarre.")
            return

        # Conflitti: capitolo dello stesso PDF già presente -> conferma
        esistenti = capitoli_esistenti(main_dir)
        pdf_nome = os.path.basename(self.pdf_path)
        da_estrarre_confermati = []
        for i, c in da_estrarre:
            conflitto = [
                e for e in esistenti
                if e["pdf"] == pdf_nome and e["titolo"] == c["titolo"]
            ]
            if conflitto:
                if not messagebox.askyesno(
                    "AiTutor",
                    f'Il capitolo "{c["titolo"]}" del PDF "{pdf_nome}" esiste già. Sostituirlo?',
                ):
                    continue
            da_estrarre_confermati.append((i, c))

        if not da_estrarre_confermati:
            self._aggiorna_stato("Estrazione annullata.")
            return

        self.estraendo = True
        self.progress["maximum"] = len(da_estrarre_confermati)
        self.progress["value"] = 0
        self.btn_estrai_sel.configure(state="disabled")
        self.btn_estrai_tutto.configure(state="disabled")
        self.cartella_risultato = ""
        self._estrai_thread = threading.Thread(
            target=self._estrai_thread, args=(da_estrarre_confermati, pdf_nome, main_dir, sessione),
            daemon=True,
        )
        self._estrai_thread.start()

    def _estrai_selezionati(self) -> None:
        self._estrai_comuni(solo_selezionati=True)

    def _estrai_tutto(self) -> None:
        self._estrai_comuni(solo_selezionati=False)

    def _estrai_thread(self, da_estrarre, pdf_nome, main_dir, sessione) -> None:
        def avanzato(fatto: int, totale: int, msg: str) -> None:
            self._after(0, self._aggiorna_progress, fatto, totale, msg)

        try:
            viste: set = set()
            numero = prossimo_numero(main_dir)
            for fatto, (i, c) in enumerate(da_estrarre, start=1):
                scelte = self._immagini_scelte_capitolo(i)
                avanzato(fatto - 1, len(da_estrarre), f"Estrazione: {c['titolo']}")
                estrai_capitolo_into_main(
                    self.doc, pdf_nome, c["titolo"], c["start"], c["end"],
                    main_dir, numero, sessione, scelte, viste,
                )
                numero += 1
            scrivi_complessivo(main_dir)
            self._after(0, self._completato, main_dir)
        except EstrazioneErrore as exc:
            self._after(0, self._errore, str(exc))
        except Exception as exc:  # pragma: no cover - difensivo
            self._after(0, self._errore, f"Errore imprevisto: {exc}")
        finally:
            self._after(0, self._fine_estrazione)

    def _aggiorna_progress(self, fatto: int, totale: int, msg: str) -> None:
        if totale > 0:
            self.progress["maximum"] = totale
            self.progress["value"] = fatto
        self._aggiorna_stato(msg)

    def _errore(self, messaggio: str) -> None:
        self.estraendo = False
        self.progress["value"] = 0
        self._aggiorna_stato("Errore.")
        messagebox.showerror("AiTutor - Errore", messaggio)

    def _fine_estrazione(self) -> None:
        self.estraendo = False
        self.btn_estrai_sel.configure(state="normal")
        self.btn_estrai_tutto.configure(state="normal")

    def _completato(self, main_dir: str) -> None:
        self.estraendo = False
        self.progress["value"] = self.progress["maximum"]
        self._aggiorna_stato("Completato.")
        self.cartella_risultato = main_dir
        _salva_workdir(self.workdir)
        if self._in_test_mode():
            return
        try:
            import os as _os
            n_capitoli = sum(1 for n in _os.listdir(main_dir)
                             if _os.path.isdir(_os.path.join(main_dir, n)))
        except Exception:
            n_capitoli = 0
        messagebox.showinfo(
            "AiTutor - Completato",
            f"Estrazione completata.\nCapitoli: {n_capitoli}\nCartella: {main_dir}",
        )


def _safe_print(msg: str) -> None:
    """Stampa solo se stdout esiste: nell'exe senza console e' None."""
    try:
        if sys.stdout is not None:
            print(msg)
    except Exception:
        pass


def _scrivi_autotest_log(messaggio: str) -> None:
    try:
        cartella = os.path.join(_APPDATA, "AiTutor")
        os.makedirs(cartella, exist_ok=True)
        with open(os.path.join(cartella, "autotest.log"), "a", encoding="utf-8") as f:
            f.write(messaggio + "\n")
    except Exception:
        pass


def autotest() -> int:
    """Autotest senza finestra: genera un PDF di prova (2 capitoli, 1 immagine),
    lo estrae col motore, verifica capitolo.md / immagini/ / complessivo.md,
    pulisce la cartella temporanea, restituisce 0 o 1."""
    tmp = tempfile.mkdtemp(prefix="aitutor_autotest_")
    codice = 0
    try:
        pdf_path = os.path.join(tmp, "prova.pdf")
        png_path = os.path.join(tmp, "img.png")

        # Immagine di prova (PNG minimo RGB a tinta unita).
        w, h = 200, 200
        color = (0, 128, 255)
        row = b"\x00" + bytes(color) * w
        raw = b"".join(row for _ in range(h))
        compresso = zlib.compress(raw, 6)

        def chunk(tipo: bytes, dati: bytes) -> bytes:
            c = struct.pack(">I", len(dati)) + tipo + dati
            crc = struct.pack(">I", zlib.crc32(c[4:]) & 0xFFFFFFFF)
            return c + crc

        png = (
            b"\x89PNG\r\n\x1a\n"
            + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", compresso)
            + chunk(b"IEND", b"")
        )
        with open(png_path, "wb") as f:
            f.write(png)

        doc = fitz.open()
        pagina = doc.new_page()
        pagina.insert_text((72, 72), "Capitolo Uno", fontsize=20)
        pagina.insert_text((72, 100), "Testo capitolo uno.")
        pagina.insert_image(fitz.Rect(72, 140, 272, 340), filename=png_path)
        pagina2 = doc.new_page()
        pagina2.insert_text((72, 72), "Capitolo Due", fontsize=20)
        pagina2.insert_text((72, 100), "Testo capitolo due.")
        doc.set_toc([[1, "Capitolo Uno", 1], [1, "Capitolo Due", 3]])
        doc.save(pdf_path)
        doc.close()

        workdir = os.path.join(tmp, "lavoro")
        os.makedirs(workdir, exist_ok=True)

        # Nell'exe senza console stdout/stderr sono None: una stampa di una
        # libreria (es. pymupdf4llm) non deve far crashare l'app.
        vecchio_stdout, vecchio_stderr = sys.stdout, sys.stderr
        sys.stdout = sys.stderr = io.StringIO()
        try:
            res = estrai_headless(pdf_path, workdir)
        except EstrazioneErrore as exc:
            sys.stdout, sys.stderr = vecchio_stdout, vecchio_stderr
            _safe_print(f"AUTOTEST KO: {exc}")
            _scrivi_autotest_log(f"AUTOTEST KO: {exc}")
            return 1
        finally:
            sys.stdout, sys.stderr = vecchio_stdout, vecchio_stderr

        main_dir = res.cartella_principale
        ok = True
        if not os.path.isfile(os.path.join(main_dir, "complessivo.md")):
            ok = False
            _safe_print("AUTOTEST KO: manca complessivo.md")
        trovato_capitolo = False
        for nome in os.listdir(main_dir):
            cartella = os.path.join(main_dir, nome)
            cm = os.path.join(cartella, "capitolo.md")
            immagini_dir = os.path.join(cartella, "immagini")
            if os.path.isdir(cartella) and os.path.isfile(cm):
                trovato_capitolo = True
                if not os.path.isdir(immagini_dir):
                    ok = False
                    _safe_print(f"AUTOTEST KO: manca immagini/ in {nome}")
        if not trovato_capitolo:
            ok = False
            _safe_print("AUTOTEST KO: nessun capitolo trovato")

        codice = 0 if ok else 1
        if ok:
            _safe_print("AUTOTEST OK")
        return codice
    except Exception as exc:  # pragma: no cover - difensivo
        _safe_print(f"AUTOTEST KO: eccezione {exc}")
        _scrivi_autotest_log(f"AUTOTEST KO: eccezione {exc}")
        return 1
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def fitz_open(path: str):
    import pymupdf as fitz
    return fitz.open(path)


def apri_finestra() -> None:
    root = tk.Tk()
    if os.environ.get("AITUTOR_FINESTRA_TEST"):
        root.after(200, root.destroy)
    FinestraApp(root)
    root.mainloop()


if __name__ == "__main__":
    if "--autotest" in sys.argv:
        sys.exit(autotest())
    apri_finestra()
