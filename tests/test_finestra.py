"""Test di integrazione della finestra (AiTutor M5, blocco 9).

Apre davvero la finestra con un PDF finto, sceglie i capitoli ed estrae.
"""

from __future__ import annotations

import os

import fitz
import pytest

import finestra


def _make_pdf(tmp_path, nome, pagine_testo, toc=None):
    percorso = os.path.join(tmp_path, nome)
    doc = fitz.open()
    for indice, testo in enumerate(pagine_testo):
        pagina = doc.new_page()
        pagina.insert_text((72, 100), testo)
    if toc:
        doc.set_toc(toc)
    doc.save(percorso)
    doc.close()
    return percorso


class TestFinestra:
    def test_apre_finestra_seleziona_ed_estrae(self, tmp_path):
        os.environ["AITUTOR_FINESTRA_TEST"] = "1"
        pdf = _make_pdf(
            tmp_path,
            "libro.pdf",
            ["Introduzione.", "Capitolo uno p1.", "Capitolo uno p2.", "Capitolo due."],
            toc=[[1, "Capitolo Uno", 2], [1, "Capitolo Due", 4]],
        )
        workdir = os.path.join(str(tmp_path), "lavoro")
        os.makedirs(workdir, exist_ok=True)

        import tkinter as tk

        root = tk.Tk()
        try:
            app = finestra.FinestraApp(root)
            app.pdf_path = pdf
            app.workdir = workdir
            app.entry_sessione.insert(0, "2027-02-15")
            app._carica_pdf()

            # Prelettura: 2 capitoli, entrambi selezionati
            assert len(app.capitoli) == 2
            assert app.capitoli[0]["titolo"] == "Capitolo Uno"
            assert app.capitoli[0]["checked"] is True
            assert app.capitoli[1]["titolo"] == "Capitolo Due"
            assert app.capitoli[1]["checked"] is True

            # Estrazione dei capitoli selezionati
            app._estrai_comuni(solo_selezionati=True)
            thread = getattr(app, "_estrai_thread", None)
            assert thread is not None
            thread.join(timeout=60)
            assert not thread.is_alive()

            main_dir = os.path.join(workdir, "main")
            assert os.path.isdir(main_dir)

            # Verifica i capitoli estratti con frontmatter (sessione inclusa)
            capitoli_trovati = []
            for nome in sorted(os.listdir(main_dir)):
                cm = os.path.join(main_dir, nome, "capitolo.md")
                if os.path.isfile(cm):
                    testo = open(cm, encoding="utf-8").read()
                    capitoli_trovati.append(nome)
                    assert "sessione: 2027-02-15" in testo
                    assert "pdf: libro.pdf" in testo
                    assert "pagine:" in testo
            assert len(capitoli_trovati) == 2, capitoli_trovati

            # complessivo.md ricreato
            assert os.path.isfile(os.path.join(main_dir, "complessivo.md"))
        finally:
            root.destroy()
