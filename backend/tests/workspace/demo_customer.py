"""A small, clearly fictional second customer for showing onboarding live.

    cd backend && uv run python -m tests.workspace.demo_customer ../data/demo-customers/nordholz

Nordholz Möbelwerk GmbH does not exist. Every name, number and address here is
invented; addresses use the reserved .invalid domain so nothing can be mailed.
The layout is deliberately unlike the first customer's: German folder names,
semicolon CSVs with decimal commas and dd.mm.yyyy dates, a workbook, generated
PDF contracts and confirmations, one supplier writing in Danish.

It lives with the tests because rule 7 keeps fake data out of the application.
"""
from __future__ import annotations

import random
import sys
from datetime import date, timedelta
from pathlib import Path

import openpyxl
import pymupdf

COMPANY = "Nordholz Möbelwerk GmbH (fiktiv)"
FICTION = "Fiktives Beispielunternehmen für eine Demo. Alle Angaben sind erfunden."

ARTICLES = [  # id, description, unit, supplier, contract price EUR
    ("A-1001", "Eichenplatte 19 mm, 2800x2070", "Stk", "L-101", 62.40),
    ("A-1002", "Buchenleiste 40x20, 2 m", "Stk", "L-101", 3.15),
    ("A-2001", "Topfscharnier 110°, vernickelt", "Stk", "L-102", 1.85),
    ("A-2002", "Schubladenauszug 450 mm, Vollauszug", "Paar", "L-102", 7.90),
    ("A-3001", "Wasserlack seidenmatt, 10 l", "Gebinde", "L-103", 89.00),
]
SUPPLIERS = [  # id, folder name, name, country, city, language
    ("L-101", "L-101_Waldmann_Holzhandel", "Waldmann Holzhandel KG", "DE", "Lüneburg", "de"),
    ("L-102", "L-102_Krause_Beschlaege", "Krause Beschläge GmbH", "DE", "Bielefeld", "de"),
    ("L-103", "L-103_Soerensen_Lak", "Sørensen Lak ApS", "DK", "Kolding", "da"),
]
PRODUCTS = [("P-10", "Kommode Hedda, Eiche", {"A-1001": 2, "A-1002": 4, "A-2002": 3, "A-3001": 0.05}),
            ("P-20", "Sideboard Ole, Eiche", {"A-1001": 3, "A-1002": 6, "A-2001": 4, "A-3001": 0.08})]


def de_num(x: float, places: int = 2) -> str:
    return f"{x:,.{places}f}".replace(",", "X").replace(".", ",").replace("X", ".")


def de_date(d: date) -> str:
    return d.strftime("%d.%m.%Y")


def write_csv(path: Path, header: list[str], rows: list[list]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = [";".join(header)] + [";".join(str(c) for c in r) for r in rows]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def write_pdf(path: Path, pages: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    doc = pymupdf.open()
    for text in pages:
        page = doc.new_page()
        page.insert_textbox(pymupdf.Rect(56, 56, 540, 790), text, fontsize=10)
    doc.save(path)
    doc.close()


def contract_text(sup: tuple, start: date, end: date, clauses: str) -> list[str]:
    sid, _, name, country, city, _ = sup
    items = [a for a in ARTICLES if a[3] == sid]
    annex = "\n".join(f"{a[0]}  {a[1]}  {de_num(a[4])} EUR / {a[2]}" for a in items)
    return [
        (f"RAHMENLIEFERVERTRAG\n\nzwischen {COMPANY}, Industriestraße 4, 24999 Nordholz (\"Käufer\")\n"
        f"und {name}, {city}, {country} (\"Lieferant\")\n\nVertragsnummer RV-{sid}-{start.year}\n\n"
        f"§ 1 Gegenstand. Der Lieferant liefert die in Anlage A genannten Artikel auf Abruf des Käufers.\n\n"
        f"§ 2 Laufzeit. Der Vertrag gilt vom {de_date(start)} bis zum {de_date(end)}.\n\n{clauses}\n\n"
        f"§ 9 Schlussbestimmungen. Änderungen bedürfen der Schriftform.\n\n{FICTION}"),
        f"Anlage A – Artikel und Preise (netto, frei Werk Nordholz)\n\n{annex}\n\n{FICTION}",
    ]


def build(root: Path, seed: int = 7) -> list[Path]:
    rnd = random.Random(seed)
    root.mkdir(parents=True, exist_ok=True)
    today = date(2026, 12, 11)

    (root / "Unternehmen").mkdir(exist_ok=True)
    (root / "Unternehmen" / "Firmenprofil.md").write_text(
        f"# {COMPANY}\n\n{FICTION}\n\nMöbelhersteller mit 85 Beschäftigten in Nordholz. Fertigt Kommoden und "
        "Sideboards aus Eiche. Einkauf: eine Einkäuferin, ein Lagerleiter. Freigaben: Bestellungen bis 5.000 EUR "
        "die Einkäuferin, darüber die Geschäftsführung.\n", encoding="utf-8")
    write_csv(root / "Unternehmen" / "Ansprechpartner.csv", ["Name", "Funktion", "E-Mail", "Telefon"], [
        ["Greta Fiktiv", "Einkauf", "greta.fiktiv@nordholz.invalid", "+49 0000 1001"],
        ["Jens Beispiel", "Lagerleitung", "jens.beispiel@nordholz.invalid", "+49 0000 1002"],
        ["Dr. Ute Muster", "Geschäftsführung", "ute.muster@nordholz.invalid", "+49 0000 1000"],
    ])

    write_csv(root / "Stammdaten" / "Artikel.csv", ["Artikelnr", "Bezeichnung", "Einheit", "Lieferant", "Mindestbestand"],
              [[a[0], a[1], a[2], a[3], m] for a, m in zip(ARTICLES, (40, 300, 800, 200, 12))])
    write_csv(root / "Stammdaten" / "Stueckliste.csv", ["Produkt", "Bezeichnung", "Artikelnr", "Menge je Stück"],
              [[p, d, a, de_num(q, 2)] for p, d, bom in PRODUCTS for a, q in bom.items()])

    # Orders over 2026. The hinge price rises in October although the contract fixes it for the year.
    orders, receipts = [], []
    po = 26000
    for month in range(1, 13):
        for art in ARTICLES:
            if rnd.random() < 0.35:
                continue
            po += 1
            ordered = date(2026, month, rnd.randint(1, 26))
            qty = {"Stk": rnd.choice([100, 200, 400, 800]), "Paar": rnd.choice([100, 200]),
                   "Gebinde": rnd.choice([10, 20])}[art[2]]
            price = art[4] + (0.20 if art[0] == "A-2001" and month >= 10 else 0.0)
            due = ordered + timedelta(days=rnd.choice([10, 14, 21]))
            status = "offen" if due > today else "geliefert"
            orders.append([f"B-{po}", art[3], art[0], qty, de_num(price), "EUR", de_date(ordered), de_date(due), status])
            if status == "geliefert":
                late = rnd.choice([0, 0, 0, 2, 5, 9]) if art[3] == "L-101" else rnd.choice([0, 0, 1])
                receipts.append([f"WE-{po}", f"B-{po}", art[0], qty, de_date(due + timedelta(days=late)), "J. Beispiel"])
    write_csv(root / "Einkauf" / "Bestellungen_2026.csv",
              ["Bestellnr", "Lieferant", "Artikelnr", "Menge", "Preis", "Währung", "Bestelldatum", "Liefertermin", "Status"],
              orders)
    write_csv(root / "Einkauf" / "Wareneingaenge.csv",
              ["WE-Nr", "Bestellnr", "Artikelnr", "Menge", "Eingangsdatum", "Geprüft von"], receipts)

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Bestand"
    ws.append([f"Lagerbestand KW 50/2026 – {COMPANY}"])
    ws.append([])
    ws.append(["Artikelnr", "Bezeichnung", "Bestand", "Mindestbestand", "Lagerort"])
    for (aid, desc, *_), stock, minimum in zip(ARTICLES, (55, 410, 520, 260, 6), (40, 300, 800, 200, 12)):
        ws.append([aid, desc, stock, minimum, rnd.choice(["Halle 1", "Halle 2"])])
    notes = wb.create_sheet("Hinweise")
    notes.append(["Hinweis"])
    notes.append(["Bestand laut Warenwirtschaft, nicht gezählt."])
    notes.append([FICTION])
    (root / "Lager").mkdir(exist_ok=True)
    wb.save(root / "Lager" / "Bestand_KW50.xlsx")

    clauses = {
        "L-101": "§ 4 Preise. Die Preise der Anlage A gelten bis Vertragsende.\n\n§ 5 Verlängerung. Eine Verlängerung "
                 "muss bis zum 15.12.2026 schriftlich vereinbart werden; sonst endet der Vertrag.\n\n§ 7 Verzug. "
                 "Je angefangene Woche Lieferverzug 1 % des Bestellwerts, höchstens 5 %.",
        "L-102": "§ 4 Preise. Die Preise der Anlage A sind für das Kalenderjahr 2026 fest. Preisänderungen gelten "
                 "nur nach schriftlicher Vereinbarung und frühestens ab dem 01.01.2027.\n\n§ 7 Verzug. Je "
                 "angefangene Woche Lieferverzug 0,5 % des Bestellwerts, höchstens 5 %.",
        "L-103": "§ 4 Preise. Preisänderungen sind mit einer Frist von 90 Tagen schriftlich anzukündigen.\n\n§ 7 "
                 "Verzug. Keine Vertragsstrafe vereinbart.",
    }
    starts = {"L-101": date(2024, 1, 1), "L-102": date(2026, 1, 1), "L-103": date(2025, 4, 1)}
    ends = {"L-101": date(2026, 12, 31), "L-102": date(2027, 12, 31), "L-103": date(2028, 3, 31)}
    for sup in SUPPLIERS:
        sid, folder, name, country, city, lang = sup
        d = root / "Lieferanten" / folder
        write_csv(d / "Stammblatt.csv", ["Lieferantennr", "Name", "Land", "Ort", "Sprache", "E-Mail", "Zahlungsziel"],
                  [[sid, name, country, city, lang, f"vertrieb@{folder.split('_', 1)[1].lower()}.invalid", "30 Tage"]])
        write_pdf(d / "Vertraege" / f"Rahmenvertrag_{sid}_{starts[sid].year}.pdf",
                  contract_text(sup, starts[sid], ends[sid], clauses[sid]))

    waldmann = root / "Lieferanten" / SUPPLIERS[0][1] / "Auftragsbestaetigungen"
    for row in [o for o in orders if o[1] == "L-101"][-2:]:
        write_pdf(waldmann / f"AB_{row[0]}.pdf", [
            (f"AUFTRAGSBESTÄTIGUNG\n\nWaldmann Holzhandel KG, Lüneburg\n\nIhre Bestellung {row[0]} vom {row[6]}\n\n"
            f"Artikel {row[2]}   Menge {row[3]}   Preis {row[4]} EUR\n\nLiefertermin: {row[7]}*\n\n"
            f"* Liefertermin unter Vorbehalt der Verfügbarkeit beim Sägewerk.\n\n{FICTION}")])

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Prisliste"
    ws.append(["Varenummer", "Beskrivelse", "Nuværende pris", "Ny pris", "Valuta", "Gyldig fra"])
    ws.append(["A-3001", "Vandbaseret lak, silkemat, 10 l", 89.00, 94.34, "EUR", "01.01.2027"])
    ws.append(["Begrundelse: højere råvarepriser. Meddelt 01.12.2026.", None, None, None, None, None])
    ws.append(["Fiktivt eksempel til en demo. Alle oplysninger er opdigtede.", None, None, None, None, None])
    notices = root / "Lieferanten" / SUPPLIERS[2][1] / "Meddelelser"
    notices.mkdir(parents=True, exist_ok=True)
    wb.save(notices / "Prisliste_2027.xlsx")
    return sorted(p for p in root.rglob("*") if p.is_file())


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("usage: python -m tests.workspace.demo_customer <target folder>")
    target = Path(sys.argv[1]).expanduser().resolve()
    if target.exists() and any(target.iterdir()):
        sys.exit(f"{target} is not empty; remove it first or pick another folder")
    made = build(target)
    print(f"{len(made)} files in {target}")
    for p in made:
        print("  " + p.relative_to(target).as_posix())
