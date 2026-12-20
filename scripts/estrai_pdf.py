"""Motore di estrazione PDF -> capitoli Markdown + immagini (AiTutor M2.3).

Eseguito senza argomenti apre la finestra tkinter (vedi scripts/finestra.py).
"""

from __future__ import annotations

import hashlib
import os
import re
from dataclasses import dataclass, field
from typing import Callable, List, Optional, Tuple

import pymupdf as fitz  # PyMuPDF
import pymupdf4llm

ProgressCallback = Callable[[int, int, str], None]


@dataclass
class CapitoloInfo:
    """Capitolo rilevato in prelettura: titolo, pagine di inizio e fine (0-based, inclusi), origine."""
    titolo: str
    start: int
    end: int
    origine: str = "toc"


@dataclass
class ImmagineInfo:
    """Immagine rilevata in una pagina, pronta per essere mostrata e scelta."""
    nome: str
    dati: bytes
    larghezza: int
    altezza: int
    digest: str
    ref: str  # riferimento markdown da inserire nel testo solo se allegata


class EstrazioneErrore(Exception):
    """Errore di estrazione con messaggio già in italiano per l'utente."""


@dataclass
class EstrazioneResult:
    cartella_principale: str
    capitoli: int
    immagini: int
    avvisi: List[str] = field(default_factory=list)


_WIN_ILLEGAL = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_MULTI_WS = re.compile(r"\s+")
_NUMERO_ISOLATO = re.compile(r"^\d{1,4}$")
_RIGHE_VUOTE = re.compile(r"\n{3,}")
_PAROLA_SPEZZATA = re.compile(r"(\w)-\n(\w)")
_IMAGEMARKDOWN = re.compile(r"!\[[^\]]*\]\(image:\d+\)")

# Nomi di dispositivo riservati su Windows (non usabili come cartella/file).
_RISERVATI = {"CON", "PRN", "AUX", "NUL"}
_RISERVATI |= {f"COM{i}" for i in range(1, 10)}
_RISERVATI |= {f"LPT{i}" for i in range(1, 10)}


def nome_valido(nome: str, fallback: str = "Capitolo") -> str:
    """Restituisce un nome sicuro per cartelle/file Windows."""
    n = _WIN_ILLEGAL.sub(" ", nome or "")
    n = _MULTI_WS.sub(" ", n).strip().strip(" .")
    if not n:
        n = fallback
    if n.upper() in _RISERVATI:
        n = f"{n}_"
    return n[:120]


def cartella_disponibile(base: str) -> Tuple[str, bool]:
    """Se base esiste, restituisce base (2), base (3)... senza sovrascrivere.

    Restituisce (percorso, esiste_già).
    """
    if not os.path.exists(base):
        return base, False
    i = 2
    while True:
        candidato = f"{base} ({i})"
        if not os.path.exists(candidato):
            return candidato, True
        i += 1


def _pulizia(testo: str) -> str:
    """Pulisce il markdown di una pagina:
    - toglie numeri di pagina isolati
    - riunisce parole spezzate a fine riga ("spar-\\nla" -> "sparla")
    - collassa le righe vuote multiple
    Conserva i titoli Markdown, le note e la bibliografia.
    """
    righe = testo.split("\n")
    tenute = []
    for riga in righe:
        if _NUMERO_ISOLATO.match(riga.strip()):
            continue
        tenute.append(riga)
    testo = "\n".join(tenute)
    testo = _PAROLA_SPEZZATA.sub(r"\1\2", testo)
    testo = _RIGHE_VUOTE.sub("\n\n", testo)
    return testo.strip()


def immagini_pagina(doc: fitz.Document, pagina: fitz.Page, cartella_img: str,
                    viste: set) -> List[ImmagineInfo]:
    """Estrae le immagini di una pagina. Scarta quelle piccole e i doppioni.

    Restituisce le info di ogni immagine valida (con riferimento markdown).
    """
    infos: List[ImmagineInfo] = []
    for im in pagina.get_images(full=True):
        xref = int(im[0])
        larghezza = int(im[2])
        altezza = int(im[3])
        if larghezza < 100 or altezza < 100:
            continue
        try:
            img = doc.extract_image(xref)
        except Exception:
            continue
        dati = img["image"]
        digest = hashlib.md5(dati).hexdigest()
        if digest in viste:
            continue
        viste.add(digest)
        ext = img.get("ext", "png")
        nome = f"img_{digest[:12]}.{ext}"
        percorso = os.path.join(cartella_img, nome)
        with open(percorso, "wb") as f:
            f.write(dati)
        infos.append(ImmagineInfo(
            nome=nome, dati=dati, larghezza=larghezza, altezza=altezza,
            digest=digest, ref=f"![immagine](immagini/{nome})",
        ))
    return infos


def _rimuovi_ripetuti(testi_per_pagina: List[str]) -> List[str]:
    """Toglie intestazioni, piè di pagina e righe identiche che ricorrono
    sulla maggior parte delle pagine (boilerplate del documento)."""
    from collections import Counter

    conta: Counter = Counter()
    for testo in testi_per_pagina:
        righe = {riga.strip() for riga in testo.split("\n") if riga.strip()}
        for riga in righe:
            conta[riga] += 1
    totale = len(testi_per_pagina)
    if totale == 0:
        return []
    soglia = max(2, totale // 2)  # presente su almeno metà delle pagine
    da_rimuovere = {
        riga
        for riga, count in conta.items()
        if count >= soglia and 1 <= len(riga) <= 80
    }
    risultato: List[str] = []
    for testo in testi_per_pagina:
        righe = [riga for riga in testo.split("\n") if riga.strip() not in da_rimuovere]
        risultato.append("\n".join(righe))
    return risultato


def _toc_capitoli(doc: fitz.Document) -> List[Tuple[str, int]]:
    """Capitoli dai segnalibri di primo livello: [(titolo, pagina_inizio_0based)]."""
    capitoli: List[Tuple[str, int]] = []
    try:
        toc = doc.get_toc() or []
    except Exception:
        return capitoli
    for livello, titolo, pagina in toc:
        if livello == 1:
            capitoli.append((str(titolo), max(int(pagina) - 1, 0)))
    # deduplica mantenendo l'ordine e ordina per pagina
    visti = set()
    unici: List[Tuple[str, int]] = []
    for titolo, pagina in capitoli:
        if (titolo, pagina) in visti:
            continue
        visti.add((titolo, pagina))
        unici.append((titolo, pagina))
    unici.sort(key=lambda t: t[1])
    return unici


def testo_pagina(doc: fitz.Document, numero: int) -> str:
    """Markdown di una pagina tramite il motore pymupdf4llm."""
    try:
        md = pymupdf4llm.to_markdown(doc, pages=[numero])
    except TypeError:
        # fallback su API diversa
        md = pymupdf4llm.to_markdown(doc, page_numbers=[numero])
    md = _IMAGEMARKDOWN.sub("", md)
    return _pulizia(md)


def _body_font_size(doc: fitz.Document) -> float:
    """Dimensione del carattere più ricorrente (testo corpo)."""
    conteggi: dict = {}
    for pagina in doc:
        try:
            d = pagina.get_text("dict")
        except Exception:
            continue
        for blocco in d.get("blocks", []):
            for linea in blocco.get("lines", []):
                for span in linea.get("spans", []):
                    size = round(float(span.get("size", 0)), 1)
                    testo = span.get("text", "").strip()
                    if testo:
                        conteggi[size] = conteggi.get(size, 0) + len(testo)
    if not conteggi:
        return 12.0
    return max(conteggi, key=conteggi.get)


def _titoli_capitoli(doc: fitz.Document) -> List[Tuple[str, int]]:
    """Rileva i capitoli dai titoli (fallback quando mancano i segnalibri).

    Una pagina inizia un nuovo capitolo se contiene un testo breve in un
    carattere significativamente più grande del corpo.
    """
    body = _body_font_size(doc)
    soglia = body + 2.0
    capitoli: List[Tuple[str, int]] = []
    for numero in range(len(doc)):
        try:
            d = doc[numero].get_text("dict")
        except Exception:
            continue
        migliore: Tuple[float, str] | None = None
        for blocco in d.get("blocks", []):
            for linea in blocco.get("lines", []):
                for span in linea.get("spans", []):
                    testo = span.get("text", "").strip()
                    if not testo or len(testo) > 90:
                        continue
                    size = float(span.get("size", 0))
                    if size >= soglia and (migliore is None or size > migliore[0]):
                        migliore = (size, testo)
        if migliore is not None:
            capitoli.append((migliore[1], numero))
    # una pagina non genera due capitoli consecutivi con lo stesso titolo
    puliti: List[Tuple[str, int]] = []
    for titolo, pagina in capitoli:
        if puliti and puliti[-1][1] == pagina:
            continue
        puliti.append((titolo, pagina))
    return puliti


def _scrivi_capitolo(cartella: str, titolo: str, parti: List[str],
                     immagini: int) -> None:
    os.makedirs(os.path.join(cartella, "immagini"), exist_ok=True)
    intestazione = f"# {titolo}\n"
    testo = "\n\n".join(p for p in parti if p).strip()
    percorso = os.path.join(cartella, "capitolo.md")
    with open(percorso, "w", encoding="utf-8") as f:
        f.write(intestazione)
        if testo:
            f.write(testo + "\n")


def estrai(pdf_path: str, root_dir: str,
           progress: Optional[ProgressCallback] = None) -> EstrazioneResult:
    """Esegue l'estrazione completa. Solleva EstrazioneErrore in caso di fallimento."""

    def avanza(fatto: int, totale: int, msg: str) -> None:
        if progress:
            progress(fatto, totale, msg)

    if not os.path.isfile(pdf_path):
        raise EstrazioneErrore("Il file PDF non esiste.")

    if not os.path.isdir(root_dir):
        try:
            os.makedirs(root_dir, exist_ok=True)
        except OSError:
            raise EstrazioneErrore("La cartella di lavoro non è scrivibile.")

    # --- apertura PDF -------------------------------------------------
    try:
        doc = fitz.open(pdf_path)
    except Exception as exc:
        raise EstrazioneErrore(f"Il PDF è danneggiato e non può essere letto: {exc}")

    try:
        if doc.needs_pass:
            if not doc.authenticate(""):
                raise EstrazioneErrore(
                    "Il PDF è protetto da password. Fornisci una versione senza password."
                )
    except EstrazioneErrore:
        raise
    except Exception as exc:
        raise EstrazioneErrore(f"Impossibile aprire il PDF: {exc}")

    totale_pagine = len(doc)
    if totale_pagine == 0:
        doc.close()
        raise EstrazioneErrore("Il PDF non contiene pagine.")

    # --- rilevamento capitoli -----------------------------------------
    capitoli = _toc_capitoli(doc)
    if not capitoli:
        capitoli = _titoli_capitoli(doc)
        avvisi_titoli = "Nessun segnalibro trovato: i capitoli sono stati rilevati dai titoli."
    else:
        avvisi_titoli = None

    if not capitoli:
        # un solo capitolo con tutto il documento
        capitoli = [("Capitolo 1", 0)]
        avvisi_titoli = (avvisi_titoli or "") + " Nessun titolo rilevato: tutto il PDF in un unico capitolo."

    avvisi: List[str] = []
    if avvisi_titoli:
        avvisi.append(avvisi_titoli)

    # --- cartella di output --------------------------------------------
    base_main = os.path.join(root_dir, "main")
    try:
        main_dir, main_rinominata = cartella_disponibile(base_main)
    except OSError:
        doc.close()
        raise EstrazioneErrore("La cartella di lavoro non è scrivibile.")
    if main_rinominata:
        avvisi.append(f'La cartella "main" esiste già: ho usato "{os.path.basename(main_dir)}".')

    # --- testi per pagina: motore pymupdf4llm, poi pulizia -------------
    raw: List[str] = []
    for numero in range(totale_pagine):
        avanza(numero, totale_pagine, f"Lettura pagina {numero + 1} di {totale_pagine}")
        raw.append(testo_pagina(doc, numero))
    senza_ripetuti = _rimuovi_ripetuti(raw)
    testi: List[str] = [_pulizia(t) for t in senza_ripetuti]

    if not any(t.strip() for t in testi):
        doc.close()
        raise EstrazioneErrore(
            "Il PDF non contiene testo selezionabile (potrebbe essere una scansione)."
        )

    immagini_totali = 0
    capitoli_completi: List[Tuple[str, str, List[str]]] = []  # (titolo, cartella, righe md)

    # --- pagine prima del primo capitolo -> Introduzione ---------------
    prima_pagina_capitolo = capitoli[0][1]
    parti_introduzione: List[str] = []
    for numero in range(0, prima_pagina_capitolo):
        if testi[numero].strip():
            parti_introduzione.append(testi[numero])
    if parti_introduzione:
        cartella_intro = os.path.join(main_dir, nome_valido("00 - Introduzione"))
        try:
            _scrivi_capitolo(cartella_intro, "00 - Introduzione", parti_introduzione, 0)
        except OSError:
            doc.close()
            raise EstrazioneErrore("La cartella di lavoro non è scrivibile.")
        capitoli_completi.append(("00 - Introduzione", cartella_intro, parti_introduzione))

    # --- ogni capitolo --------------------------------------------------
    for indice, (titolo, start_page) in enumerate(capitoli):
        end_page = capitoli[indice + 1][1] if indice + 1 < len(capitoli) else totale_pagine
        cartella_cap = os.path.join(main_dir, f"{indice + 1:02d} - {nome_valido(titolo)}")
        cartella_img = os.path.join(cartella_cap, "immagini")
        try:
            os.makedirs(cartella_img, exist_ok=True)
        except OSError:
            doc.close()
            raise EstrazioneErrore("La cartella di lavoro non è scrivibile.")

        viste: set = set()
        parti: List[str] = []
        for numero in range(start_page, end_page):
            avanza(numero, totale_pagine,
                   f"Capitolo {indice + 1} / {len(capitoli)} - pagina {numero + 1} di {totale_pagine}")
            infos_img = immagini_pagina(doc, doc[numero], cartella_img, viste)
            immagini_totali += len(infos_img)
            refs_img = [i.ref for i in infos_img]
            if testi[numero].strip():
                parti.append(testi[numero])
            if refs_img:
                parti.append("\n".join(refs_img))
        try:
            _scrivi_capitolo(cartella_cap, titolo, parti, immagini_totali)
        except OSError:
            doc.close()
            raise EstrazioneErrore("La cartella di lavoro non è scrivibile.")
        capitoli_completi.append((titolo, cartella_cap, parti))

    doc.close()

    # --- complessivo.md --------------------------------------------------
    blocchi: List[str] = []
    for titolo, cartella, _ in capitoli_completi:
        nome_file = os.path.basename(cartella)
        rel = os.path.join(nome_file, "capitolo.md").replace("\\", "/")
        blocchi.append(f"## {titolo}\n\nVedi [{titolo}]({rel}).")
    complessivo = "\n\n".join(blocchi)
    try:
        with open(os.path.join(main_dir, "complessivo.md"), "w", encoding="utf-8") as f:
            f.write("# Tutti i capitoli\n\n" + complessivo + "\n")
    except OSError:
        raise EstrazioneErrore("La cartella di lavoro non è scrivibile.")

    avanza(totale_pagine, totale_pagine, "Completato.")
    return EstrazioneResult(
        cartella_principale=main_dir,
        capitoli=len(capitoli_completi),
        immagini=immagini_totali,
        avvisi=avvisi,
    )


def estrai_headless(pdf_path: str, root_dir: str) -> EstrazioneResult:
    """Entry point headless (senza finestra)."""
    return estrai(pdf_path, root_dir)


def _frontmatter(capitolo: str, pdf: str, pagine: str,
                 sessione: str | None) -> str:
    """Frontmatter YAML minimale scritto in testa a ogni capitolo.md."""
    righe = [
        f"capitolo: {capitolo}",
        f"pdf: {pdf}",
        f"pagine: {pagine}",
    ]
    if sessione:
        righe.append(f"sessione: {sessione}")
    return "---\n" + "\n".join(righe) + "\n---\n\n"


def leggi_frontmatter(percorso: str) -> dict:
    """Legge il frontmatter YAML minimale di un capitolo.md (nessuna dipendenza)."""
    dati: dict = {}
    try:
        with open(percorso, "r", encoding="utf-8") as f:
            if f.readline().strip() != "---":
                return dati
            righe = []
            while True:
                riga = f.readline()
                if not riga or riga.strip() == "---":
                    break
                righe.append(riga.rstrip("\n"))
    except Exception:
        return dati
    for riga in righe:
        if ":" in riga:
            chiave, valore = riga.split(":", 1)
            dati[chiave.strip()] = valore.strip()
    return dati


def rileva_capitoli(pdf_path: str) -> tuple[List[CapitoloInfo], str | None]:
    """Rileva i capitoli di un PDF senza estrarre nulla (prelettura).

    Restituisce (capitoli, avviso). Ogni capitolo ha titolo, start/end
    (0-based, inclusi) e origine ('toc' o 'titoli').
    """
    try:
        doc = fitz.open(pdf_path)
    except Exception as exc:
        raise EstrazioneErrore(f"Il PDF è danneggiato e non può essere letto: {exc}")
    try:
        totale = len(doc)
        if totale == 0:
            raise EstrazioneErrore("Il PDF non contiene pagine.")
        base = _toc_capitoli(doc)
        if base:
            origine = "toc"
        else:
            base = _titoli_capitoli(doc)
            origine = "titoli"
        avviso = None
        if not base:
            base = [("Capitolo 1", 0)]
            avviso = "Nessun titolo rilevato: tutto il PDF in un unico capitolo."
        elif origine == "titoli":
            avviso = "Nessun segnalibro trovato: i capitoli sono stati rilevati dai titoli."
        capitoli: List[CapitoloInfo] = []
        for i, (titolo, pagina) in enumerate(base):
            start = max(int(pagina), 0)
            end = (base[i + 1][1] - 1) if i + 1 < len(base) else totale - 1
            end = max(end, start)
            capitoli.append(CapitoloInfo(
                titolo=str(titolo), start=start, end=end, origine=origine,
            ))
        return capitoli, avviso
    finally:
        doc.close()


def capitoli_esistenti(main_dir: str) -> List[dict]:
    """Info dei capitoli già presenti in main (cartella, titolo, pdf)."""
    result: List[dict] = []
    if os.path.isdir(main_dir):
        for nome in sorted(os.listdir(main_dir)):
            cartella = os.path.join(main_dir, nome)
            cm = os.path.join(cartella, "capitolo.md")
            if os.path.isdir(cartella) and os.path.isfile(cm):
                fm = leggi_frontmatter(cm)
                result.append({
                    "cartella": nome,
                    "titolo": fm.get("capitolo") or nome,
                    "pdf": fm.get("pdf") or "",
                })
    return result


def scrivi_complessivo(main_dir: str) -> None:
    """Ricrea complessivo.md con tutti i capitoli presenti in main."""
    blocchi: List[str] = []
    if os.path.isdir(main_dir):
        for nome in sorted(os.listdir(main_dir)):
            cartella = os.path.join(main_dir, nome)
            cm = os.path.join(cartella, "capitolo.md")
            if os.path.isdir(cartella) and os.path.isfile(cm):
                titolo = leggi_frontmatter(cm).get("capitolo") or nome
                rel = os.path.join(nome, "capitolo.md").replace("\\", "/")
                blocchi.append(f"## {titolo}\n\nVedi [{titolo}]({rel}).")
    complessivo = "\n\n".join(blocchi)
    with open(os.path.join(main_dir, "complessivo.md"), "w", encoding="utf-8") as f:
        f.write("# Tutti i capitoli\n\n" + complessivo + "\n")


def prossimo_numero(main_dir: str) -> int:
    """Numero progressivo successivo per una nuova cartella capitolo in main."""
    massimo = 0
    if os.path.isdir(main_dir):
        for nome in os.listdir(main_dir):
            try:
                n = int(nome.split(" - ")[0])
                massimo = max(massimo, n)
            except (ValueError, IndexError):
                continue
    return massimo + 1


def estrai_capitolo_into_main(
    doc: fitz.Document,
    pdf_nome: str,
    titolo: str,
    start: int,
    end: int,
    main_dir: str,
    numero: int,
    sessione: str | None,
    immagini_scelte: set,
    viste: set,
) -> tuple[str, int]:
    """Estrae un singolo capitolo in main/NN - Titolo.

    Restituisce (cartella_capitolo, num_immagini_salvate).
    immagini_scelte contiene i nomi delle immagini da allegare per questo capitolo.
    """
    cartella_cap = os.path.join(main_dir, f"{numero:02d} - {nome_valido(titolo)}")
    cartella_img = os.path.join(cartella_cap, "immagini")
    os.makedirs(cartella_img, exist_ok=True)

    parti: List[str] = []
    salvate = 0
    for pagina in range(start, end + 1):
        testo = testo_pagina(doc, pagina)
        if testo.strip():
            parti.append(testo)
        page_refs: List[str] = []
        for info in immagini_pagina(doc, doc[pagina], cartella_img, viste):
            if info.nome in immagini_scelte:
                page_refs.append(info.ref)
                salvate += 1
        if page_refs:
            parti.append("\n".join(page_refs))

    testo = "\n\n".join(p for p in parti if p).strip()
    with open(os.path.join(cartella_cap, "capitolo.md"), "w", encoding="utf-8") as f:
        f.write(_frontmatter(titolo, pdf_nome, f"{start + 1}-{end + 1}", sessione))
        f.write("# " + titolo + "\n")
        if testo:
            f.write(testo + "\n")
    return cartella_cap, salvate


if __name__ == "__main__":
    import sys

    if len(sys.argv) == 3:
        res = estrai_headless(sys.argv[1], sys.argv[2])
        print(f"Capitoli: {res.capitoli} | Immagini: {res.immagini}")
        print(f"Cartella: {res.cartella_principale}")
        for a in res.avvisi:
            print("AVVISO:", a)
    else:
        try:  # eseguito come script dentro scripts/
            from finestra import apri_finestra
        except ImportError:  # eseguito come modulo scripts.estrai_pdf
            from scripts.finestra import apri_finestra  # type: ignore

        apri_finestra()
