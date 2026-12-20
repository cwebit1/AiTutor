"""Finestra tkinter per l'estrazione PDF (AiTutor M2.3).

Avviata da `scripts/estrai_pdf.py` quando il programma parte senza argomenti.
"""

from __future__ import annotations

import json
import os
import threading
import tkinter as tk
from tkinter import ttk, filedialog, messagebox

try:  # eseguita come script dentro scripts/
    from estrai_pdf import estrai, EstrazioneErrore
except ImportError:  # eseguita come modulo scripts.finestra
    from scripts.estrai_pdf import estrai, EstrazioneErrore  # type: ignore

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


class FinestraEstrazione:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title("AiTutor - Estrazione PDF")
        self.root.resizable(False, False)

        self.pdf_var = tk.StringVar(value="")
        self.workdir_var = tk.StringVar(value=_carica_workdir())
        self.stato_var = tk.StringVar(value="Pronto.")
        self.estraendo = False
        self.cartella_risultato = ""

        self._build_ui()

    # ------------------------------------------------------------------ UI
    def _build_ui(self) -> None:
        frame = ttk.Frame(self.root, padding=16)
        frame.grid(column=0, row=0, sticky="nsew")

        ttk.Label(frame, text="File PDF:").grid(column=0, row=0, sticky="w")
        self.entry_pdf = ttk.Entry(frame, textvariable=self.pdf_var, width=60)
        self.entry_pdf.grid(column=1, row=0, padx=(8, 4), pady=4, sticky="ew")
        ttk.Button(frame, text="Sfoglia…", command=self._scegli_pdf).grid(
            column=2, row=0, padx=4, pady=4
        )

        ttk.Label(frame, text="Cartella di lavoro:").grid(column=0, row=1, sticky="w")
        self.entry_dir = ttk.Entry(frame, textvariable=self.workdir_var, width=60)
        self.entry_dir.grid(column=1, row=1, padx=(8, 4), pady=4, sticky="ew")
        ttk.Button(frame, text="Sfoglia cartella", command=self._scegli_cartella).grid(
            column=2, row=1, padx=4, pady=4
        )

        self.progress = ttk.Progressbar(frame, orient="horizontal", length=430, mode="determinate")
        self.progress.grid(column=0, row=2, columnspan=3, pady=(14, 4), sticky="ew")

        ttk.Label(frame, textvariable=self.stato_var).grid(
            column=0, row=3, columnspan=3, sticky="w"
        )

        self.btn_apri = ttk.Button(
            frame, text="Apri cartella", command=self._apri_cartella, state="disabled"
        )
        self.btn_apri.grid(column=2, row=4, padx=4, pady=(10, 0), sticky="e")

        frame.columnconfigure(1, weight=1)

    # ---------------------------------------------------------------- azioni
    def _scegli_pdf(self) -> None:
        percorso = filedialog.askopenfilename(
            title="Seleziona un PDF",
            filetypes=[("PDF", "*.pdf")],
        )
        if not percorso:
            return
        self.pdf_var.set(percorso)
        if not self.workdir_var.get():
            self.workdir_var.set(os.path.dirname(percorso))
            _salva_workdir(self.workdir_var.get())
        self._avvia_estrazione()

    def _scegli_cartella(self) -> None:
        percorso = filedialog.askdirectory(title="Scegli la cartella di lavoro")
        if percorso:
            self.workdir_var.set(percorso)
            _salva_workdir(percorso)

    def _avvia_estrazione(self) -> None:
        if self.estraendo:
            return
        pdf = self.pdf_var.get().strip()
        root_dir = self.workdir_var.get().strip()
        if not pdf:
            messagebox.showwarning("AiTutor", "Seleziona un file PDF.")
            return
        if not root_dir or not os.path.isdir(root_dir):
            messagebox.showwarning("AiTutor", "Scegli una cartella di lavoro valida.")
            return
        if not pdf.lower().endswith(".pdf"):
            messagebox.showwarning("AiTutor", "Seleziona un file PDF valido.")
            return

        self.estraendo = True
        self.progress["value"] = 0
        self.btn_apri.state(["disabled"])
        self.stato_var.set("Avvio estrazione...")
        self.cartella_risultato = ""
        thread = threading.Thread(target=self._estrai_thread, args=(pdf, root_dir), daemon=True)
        thread.start()

    def _estrai_thread(self, pdf: str, root_dir: str) -> None:
        def progress(fatto: int, totale: int, msg: str) -> None:
            self.root.after(0, self._aggiorna_progress, fatto, totale, msg)

        try:
            risultato = estrai(pdf, root_dir, progress=progress)
        except EstrazioneErrore as err:
            self.root.after(0, self._errore, str(err))
            return
        except Exception as err:  # pragma: no cover - difensivo
            self.root.after(0, self._errore, f"Errore imprevisto: {err}")
            return
        self.root.after(0, self._completato, risultato)

    def _aggiorna_progress(self, fatto: int, totale: int, msg: str) -> None:
        if totale > 0:
            self.progress["maximum"] = totale
            self.progress["value"] = fatto
        self.stato_var.set(msg)

    def _errore(self, messaggio: str) -> None:
        self.estraendo = False
        self.progress["value"] = 0
        self.stato_var.set("Errore.")
        messagebox.showerror("AiTutor - Errore", messaggio)

    def _completato(self, risultato) -> None:
        self.estraendo = False
        self.progress["value"] = self.progress["maximum"]
        self.stato_var.set("Completato.")
        self.cartella_risultato = risultato.cartella_principale
        _salva_workdir(self.workdir_var.get())
        self.btn_apri.state(["!disabled"])
        parti = [f"Estrazione completata.\nCapitoli: {risultato.capitoli}", f"Immagini: {risultato.immagini}"]
        if risultato.avvisi:
            parti.append("\nAvvisi:\n" + "\n".join(f"• {a}" for a in risultato.avvisi))
        messagebox.showinfo("AiTutor - Completato", "\n".join(parti))

    def _apri_cartella(self) -> None:
        if not self.cartella_risultato:
            return
        try:
            os.startfile(self.cartella_risultato)  # type: ignore[attr-defined]
        except Exception as err:
            messagebox.showerror("AiTutor", f"Impossibile aprire la cartella: {err}")


def apri_finestra() -> None:
    root = tk.Tk()
    if os.environ.get("AITUTOR_FINESTRA_TEST"):
        root.after(200, root.destroy)
    FinestraEstrazione(root)
    root.mainloop()


if __name__ == "__main__":
    apri_finestra()
