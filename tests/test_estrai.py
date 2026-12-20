import os
import struct
import subprocess
import sys
import zlib

import fitz
import pytest

from estrai_pdf import estrai_headless, EstrazioneErrore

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
