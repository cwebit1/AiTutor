import os
import struct
import subprocess
import sys
import zlib

import fitz
import pytest

from estrai_pdf import (
    estrai_headless, EstrazioneErrore,
    rileva_capitoli, testo_pagina as pagina_testo, immagini_pagina,
    estrai_capitolo_into_main, scrivi_complessivo,
    capitoli_esistenti, prossimo_numero, leggi_frontmatter,
    CapitoloInfo, ImmagineInfo,
)

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _png(w: int, h: int, color=(255, 0, 0)) -> bytes:
    """PNG minimo RGB a tinta unita."""
    row = b"\x00" + bytes(color) * w
    raw = b"".join(row for _ in range(h))
    compressed = zlib.compress(raw, 6)

    def chunk(tipo: bytes, dati: bytes) -> bytes:
        c = struct.pack(">I", len(dati)) + tipo + dati
        crc = struct.pack(">I", zlib.crc32(c[4:]) & 0xFFFFFFFF)
        return c + crc

    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", compressed)
        + chunk(b"IEND", b"")
    )


def _salva_png(path: str, w: int, h: int, color=(255, 0, 0)) -> None:
    with open(path, "wb") as f:
        f.write(_png(w, h, color))


def _make_pdf(
    tmp_path,
    nome,
    pagine_testo,
    toc=None,
    immagini=None,  # {indice_pagina: [(x, y, w, h, percorso_png), ...]}
    password=None,
    titoli=None,  # {indice_pagina: titolo_testo} inserito con carattere grande
):
    percorso = os.path.join(tmp_path, nome)
    doc = fitz.open()
    for indice, testo in enumerate(pagine_testo):
        pagina = doc.new_page()
        if titoli and indice in titoli:
            pagina.insert_text((72, 72), titoli[indice], fontsize=20)
        pagina.insert_text((72, 100), testo)
        if immagini and indice in immagini:
            for x, y, w, h, png_path in immagini[indice]:
                pagina.insert_image(fitz.Rect(x, y, x + w, y + h), filename=png_path)
    if toc:
        doc.set_toc(toc)
    if password:
        doc.save(percorso, user_pw=password, encryption=fitz.PDF_ENCRYPT_AES_128)
    else:
        doc.save(percorso)
    doc.close()
    return percorso


class TestEstrai:
    def test_con_segnalibri(self, tmp_path):
        pdf = _make_pdf(
            tmp_path,
            "con_toc.pdf",
            [
                "Testo introduzione prima del primo capitolo.",
                "Testo capitolo uno pagina 1.",
                "Testo capitolo uno pagina 2.",
                "Testo capitolo due.",
            ],
            toc=[[1, "Capitolo Uno", 2], [1, "Capitolo Due", 4]],
        )
        res = estrai_headless(pdf, str(tmp_path))

        main = res.cartella_principale
        assert os.path.isdir(main)
        assert os.path.isfile(os.path.join(main, "complessivo.md"))
        assert os.path.isdir(os.path.join(main, "00 - Introduzione"))
        assert os.path.isdir(os.path.join(main, "01 - Capitolo Uno"))
        assert os.path.isdir(os.path.join(main, "02 - Capitolo Due"))
        assert res.capitoli == 3

    def test_solo_con_titoli(self, tmp_path):
        pdf = _make_pdf(
            tmp_path,
            "solo_titoli.pdf",
            [
                "Testo A",
                "Testo A cont.",
                "Testo B",
                "Testo B cont.",
            ],
            titoli={0: "Capitolo A", 2: "Capitolo B"},
        )
        res = estrai_headless(pdf, str(tmp_path))
        main = res.cartella_principale
        assert res.capitoli >= 2
        assert os.path.isfile(os.path.join(main, "complessivo.md"))

    def test_senza_capitoli(self, tmp_path):
        pdf = _make_pdf(
            tmp_path,
            "senza_capitoli.pdf",
            [
                "Solo paragrafo piccolo.",
                "Altro paragrafo piccolo.",
            ],
        )
        res = estrai_headless(pdf, str(tmp_path))
        main = res.cartella_principale
        assert res.capitoli == 1
        assert os.path.isdir(os.path.join(main, "01 - Capitolo 1"))
        assert any("Nessun titolo rilevato" in a for a in res.avvisi)

    def test_intestazioni_ripetute_rimosse(self, tmp_path):
        pdf = _make_pdf(
            tmp_path,
            "ripetute.pdf",
            [
                "INTESTAZIONE DI PROVA\nTesto pagina uno.",
                "INTESTAZIONE DI PROVA\nTesto pagina due.",
                "INTESTAZIONE DI PROVA\nTesto pagina tre.",
            ],
        )
        res = estrai_headless(pdf, str(tmp_path))
        main = res.cartella_principale
        contenuto = ""
        for d in os.listdir(main):
            cm = os.path.join(main, d, "capitolo.md")
            if os.path.isfile(cm):
                contenuto += open(cm, encoding="utf-8").read()
        assert "INTESTAZIONE DI PROVA" not in contenuto
        assert "Testo pagina uno" in contenuto

    def test_immagini(self, tmp_path):
        png_grande = os.path.join(tmp_path, "grande.png")
        png_piccolo = os.path.join(tmp_path, "piccolo.png")
        _salva_png(png_grande, 200, 200, (0, 128, 255))
        _salva_png(png_piccolo, 50, 50, (255, 0, 0))
        pdf = _make_pdf(
            tmp_path,
            "con_immagini.pdf",
            ["Pagina con immagini e testo."],
            immagini={
                0: [
                    (72, 140, 200, 200, png_grande),   # valida
                    (72, 360, 50, 50, png_piccolo),    # scartata (troppo piccola)
                    (280, 140, 200, 200, png_grande),  # duplicata (scartata)
                ]
            },
        )
        res = estrai_headless(pdf, str(tmp_path))
        assert res.immagini == 1
        main = res.cartella_principale
        cartella = os.path.join(main, "01 - Capitolo 1")
        immagini_dir = os.path.join(cartella, "immagini")
        file_immagini = os.listdir(immagini_dir)
        assert len(file_immagini) == 1
        md = open(os.path.join(cartella, "capitolo.md"), encoding="utf-8").read()
        assert "immagini/" in md

    def test_senza_testo_selezionabile(self, tmp_path):
        png = os.path.join(tmp_path, "solo_img.png")
        _salva_png(png, 200, 200)
        pdf = _make_pdf(
            tmp_path,
            "scansione.pdf",
            [""],  # nessuna pagina ha testo
            immagini={0: [(72, 72, 200, 200, png)]},
        )
        with pytest.raises(EstrazioneErrore) as e:
            estrai_headless(pdf, str(tmp_path))
        assert "testo selezionabile" in str(e.value).lower() or "scansione" in str(e.value).lower()

    def test_con_password(self, tmp_path):
        pdf = _make_pdf(
            tmp_path,
            "protetto.pdf",
            ["Testo protetto."],
            password="prova123",
        )
        with pytest.raises(EstrazioneErrore) as e:
            estrai_headless(pdf, str(tmp_path))
        assert "password" in str(e.value).lower()

    def test_finestra_si_apre_senza_errori(self, tmp_path):
        """Lancia davvero scripts/estrai_pdf.py in un processo separato e
        controlla che la finestra si apra senza errori."""
        script = os.path.join(PROJECT_ROOT, "scripts", "estrai_pdf.py")
        env = os.environ.copy()
        env["AITUTOR_FINESTRA_TEST"] = "1"
        completed = subprocess.run(
            [sys.executable, script],
            cwd=PROJECT_ROOT,
            env=env,
            capture_output=True,
            text=True,
            timeout=30,
        )
        assert completed.returncode == 0, completed.stderr

    def test_main_già_esistente(self, tmp_path):
        pdf = _make_pdf(tmp_path, "a.pdf", ["Testo."])
        r1 = estrai_headless(pdf, str(tmp_path))
        r2 = estrai_headless(pdf, str(tmp_path))
        assert "main (2)" in r2.cartella_principale
        assert os.path.isdir(r1.cartella_principale)
        assert os.path.isdir(r2.cartella_principale)
        assert r1.cartella_principale != r2.cartella_principale

    def test_autotest_processo_separato(self):
        """Lancia scripts/finestra.py --autotest in un processo separato e
        controlla che esca con codice 0."""
        script = os.path.join(PROJECT_ROOT, "scripts", "finestra.py")
        env = os.environ.copy()
        completed = subprocess.run(
            [sys.executable, script, "--autotest"],
            cwd=PROJECT_ROOT,
            env=env,
            capture_output=True,
            text=True,
            timeout=60,
        )
        assert completed.returncode == 0, completed.stderr


class TestPrelettura:
    def test_rileva_capitoli_con_toc(self, tmp_path):
        pdf = _make_pdf(
            tmp_path, "a.pdf",
            ["Intro", "Cap uno p1", "Cap uno p2", "Cap due"],
            toc=[[1, "Capitolo Uno", 2], [1, "Capitolo Due", 4]],
        )
        caps, avviso = rileva_capitoli(pdf)
        assert len(caps) == 2
        assert caps[0] == CapitoloInfo("Capitolo Uno", 1, 2, "toc")
        assert caps[1] == CapitoloInfo("Capitolo Due", 3, 3, "toc")
        assert avviso is None

    def test_rileva_capitoli_senza_toc(self, tmp_path):
        pdf = _make_pdf(
            tmp_path, "b.pdf",
            ["Testo A", "Testo A cont.", "Testo B", "Testo B cont."],
            titoli={0: "Capitolo A", 2: "Capitolo B"},
        )
        caps, avviso = rileva_capitoli(pdf)
        assert len(caps) == 2
        assert caps[0].titolo == "Capitolo A"
        assert caps[0].start == 0
        assert caps[1].titolo == "Capitolo B"
        assert caps[1].start == 2
        assert caps[0].origine == "titoli"
        assert "segnalibro" in avviso

    def test_rileva_capitoli_unico(self, tmp_path):
        pdf = _make_pdf(tmp_path, "c.pdf", ["Solo paragrafo piccolo."])
        caps, avviso = rileva_capitoli(pdf)
        assert len(caps) == 1
        assert caps[0].titolo == "Capitolo 1"
        assert caps[0].start == 0
        assert caps[0].end == 0
        assert "Nessun titolo rilevato" in avviso

    def test_testo_pagina(self, tmp_path):
        pdf = _make_pdf(tmp_path, "d.pdf", ["Prima pagina", "Seconda pagina"])
        doc = fitz.open(pdf)
        try:
            t = pagina_testo(doc, 0)
            assert "Prima pagina" in t
            t2 = pagina_testo(doc, 1)
            assert "Seconda pagina" in t2
        finally:
            doc.close()

    def test_immagini_pagina_scarta_piccole_e_dup(self, tmp_path):
        png_grande = os.path.join(tmp_path, "g.png")
        png_piccolo = os.path.join(tmp_path, "p.png")
        _salva_png(png_grande, 200, 200)
        _salva_png(png_piccolo, 50, 50)
        pdf = _make_pdf(
            tmp_path, "e.pdf", ["Pagina"],
            immagini={0: [(72, 140, 200, 200, png_grande), (72, 360, 50, 50, png_piccolo)]},
        )
        doc = fitz.open(pdf)
        try:
            infos = immagini_pagina(doc, doc[0], tmp_path, set())
            assert len(infos) == 1
            assert infos[0].larghezza == 200
            assert infos[0].ref == "![immagine](immagini/" + infos[0].nome + ")"
            assert isinstance(infos[0], ImmagineInfo)
        finally:
            doc.close()

    def test_estrai_capitolo_into_main_frontmatter(self, tmp_path):
        pdf = _make_pdf(tmp_path, "f.pdf", ["Testo capitolo.", "Altro testo."])
        main_dir = os.path.join(tmp_path, "main")
        doc = fitz.open(pdf)
        try:
            cartella, n = estrai_capitolo_into_main(
                doc, "f.pdf", "Il Mio Capitolo", 0, 1, main_dir, 1,
                "2027-02-15", set(), set(),
            )
        finally:
            doc.close()
        assert os.path.isdir(cartella)
        assert cartella.endswith(os.path.join("main", "01 - Il Mio Capitolo"))
        cm = os.path.join(cartella, "capitolo.md")
        testo = open(cm, encoding="utf-8").read()
        assert testo.startswith("---\n")
        assert "capitolo: Il Mio Capitolo" in testo
        assert "pdf: f.pdf" in testo
        assert "pagine: 1-2" in testo
        assert "sessione: 2027-02-15" in testo
        assert "# Il Mio Capitolo" in testo
        assert "Testo capitolo." in testo

    def test_estrai_capitolo_senza_sessione(self, tmp_path):
        pdf = _make_pdf(tmp_path, "g.pdf", ["Solo testo."])
        main_dir = os.path.join(tmp_path, "main")
        doc = fitz.open(pdf)
        try:
            estrai_capitolo_into_main(
                doc, "g.pdf", "Cap", 0, 0, main_dir, 1, None, set(), set(),
            )
        finally:
            doc.close()
        cm = os.path.join(main_dir, "01 - Cap", "capitolo.md")
        testo = open(cm, encoding="utf-8").read()
        assert "sessione:" not in testo

    def test_prossimo_numero_e_complessivo(self, tmp_path):
        main_dir = os.path.join(tmp_path, "main")
        os.makedirs(main_dir)
        for n, tit in [("01 - Alfa", "Alfa"), ("02 - Beta", "Beta")]:
            c = os.path.join(main_dir, n)
            os.makedirs(os.path.join(c, "immagini"))
            open(os.path.join(c, "capitolo.md"), "w", encoding="utf-8").write(
                "---\ncapitolo: " + tit + "\npdf: x.pdf\npagine: 1-1\n---\n\n# " + tit + "\n"
            )
        assert prossimo_numero(main_dir) == 3
        scrivi_complessivo(main_dir)
        comp = open(os.path.join(main_dir, "complessivo.md"), encoding="utf-8").read()
        assert "## Alfa" in comp and "## Beta" in comp
        assert comp.count("Vedi [") == 2

    def test_capitoli_esistenti(self, tmp_path):
        main_dir = os.path.join(tmp_path, "main")
        os.makedirs(main_dir)
        c = os.path.join(main_dir, "01 - Alfa")
        os.makedirs(os.path.join(c, "immagini"))
        open(os.path.join(c, "capitolo.md"), "w", encoding="utf-8").write(
            "---\ncapitolo: Alfa\npdf: libro.pdf\npagine: 1-1\n---\n\n# Alfa\n"
        )
        esistenti = capitoli_esistenti(main_dir)
        assert len(esistenti) == 1
        assert esistenti[0]["cartella"] == "01 - Alfa"
        assert esistenti[0]["titolo"] == "Alfa"
        assert esistenti[0]["pdf"] == "libro.pdf"
