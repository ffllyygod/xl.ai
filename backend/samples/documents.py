"""Write the demo PDFs. Every document is invented and says so on each page.

Run from backend/: uv run python samples/documents.py
"""
from datetime import datetime, timezone
from pathlib import Path

from fpdf import FPDF
from generate import RATES, SUPPLIERS

HERE = Path(__file__).parent
UNITS = {"Shipping carton": "carton", "Pallet wrap": "roll", "Pallet freight": "pallet", "Solvent drum": "drum",
         "Adhesive tub": "tub", "Bearing set": "set", "Drive belt": "belt", "Paper box": "box",
         "Technician hour": "hour"}
# Notice in days, late interest per month, liability cap in EUR, delivery promise.
TERMS = {
    "Northwind Packaging": (60, "0.8%", "150,000", "within 5 working days of the order"),
    "Alder & Finch Logistics": (90, "1.0%", "250,000", "by the collection date stated in the booking"),
    "Brightwater Chemicals": (120, "0.9%", "500,000", "within 10 working days, with a safety data sheet"),
    "Kestrel Components": (90, "0.7%", "200,000", "within 15 working days of the order"),
    "Orchard Office Supply": (30, "0.5%", "25,000", "within 2 working days of the order"),
    "Tidewell Maintenance": (45, "0.8%", "100,000", "on site within 24 hours for urgent faults"),
}


class Document(FPDF):
    def __init__(self, title):
        super().__init__()
        self.set_title(title)
        self.set_creation_date(datetime(2026, 1, 1, tzinfo=timezone.utc))
        self.set_margins(22, 20)
        self.set_auto_page_break(True, 22)

    def footer(self):
        self.set_y(-15)
        self.set_font("helvetica", size=8)
        self.cell(0, 6, f"Invented document for the xl.ai demo. Page {self.page_no()}", align="C")

    def heading(self, text, size=12):
        self.ln(3)
        self.set_font("helvetica", "B", size)
        self.multi_cell(0, 7, text, new_x="LMARGIN", new_y="NEXT")

    def text_block(self, text):
        self.set_font("helvetica", size=11)
        self.multi_cell(0, 6, text, new_x="LMARGIN", new_y="NEXT")
        self.ln(2)


def contract(number, supplier, category, country, days):
    notice, interest, cap, delivery = TERMS[supplier]
    pdf = Document(f"Supply agreement {supplier}")
    pdf.add_page()
    pdf.heading(f"Supply agreement SA-2026-{number:02d}", 17)
    pdf.text_block(f"Between Harrow Lane Manufacturing (the Buyer) and {supplier}, {country} (the Supplier). "
                   f"Category: {category}.")
    pdf.heading("1. Term")
    pdf.text_block("This agreement runs from 1 January 2026 to 31 December 2026. Either party may end it with "
                   f"{notice} days of written notice.")
    pdf.heading("2. Orders and delivery")
    pdf.text_block(f"The Supplier delivers {delivery}. The Buyer may refuse goods or services that do not match "
                   "the order.")
    pdf.heading("3. Payment")
    pdf.text_block(f"Invoices are due {days} days after the invoice date. Late payments carry interest of {interest} "
                   "per month on the open amount.")
    pdf.add_page()
    pdf.heading("4. Contract prices")
    pdf.text_block("The following unit prices are fixed for the full term. They exclude VAT. The Supplier may not "
                   "invoice a higher unit price without a signed amendment.")
    for (name, item), rate in RATES.items():
        if name == supplier:
            pdf.text_block(f"{item}: EUR {rate} per {UNITS[item]}")
    pdf.heading("5. Price corrections")
    pdf.text_block("If an invoice exceeds a contract price, the Supplier credits the difference within 14 days of "
                   "a written claim.")
    pdf.heading("6. Liability")
    pdf.text_block(f"The liability of each party is limited to EUR {cap} per contract year.")
    pdf.output(HERE / f"contract-{supplier.split()[0].lower()}.pdf")


def policy():
    pdf = Document("Purchasing policy")
    pdf.add_page()
    pdf.heading("Purchasing policy 2026", 17)
    pdf.text_block("Harrow Lane Manufacturing. Applies to every purchase and supplier invoice.")
    pdf.heading("1. Approval limits")
    pdf.text_block("Invoices up to EUR 5,000 need approval from the team lead. Invoices above EUR 5,000 need the team "
                   "lead and the finance manager. Invoices above EUR 20,000 also need the managing director.")
    pdf.heading("2. Choosing suppliers")
    pdf.text_block("Purchases above EUR 10,000 per year require quotes from three suppliers. The buyer records the "
                   "reason for the choice.")
    pdf.add_page()
    pdf.heading("3. Price differences")
    pdf.text_block("Compare the invoiced unit price with the contract price before approval. A difference of up to 5% "
                   "above the contract price may be paid and is raised at the next supplier review. A difference of "
                   "more than 5% must be disputed before payment.")
    pdf.heading("4. Late payment")
    pdf.text_block("Pay invoices by the due date. Report any payment that is more than 10 days late to the finance "
                   "manager, with the reason.")
    pdf.output(HERE / "purchasing-policy.pdf")


if __name__ == "__main__":
    for i, row in enumerate(SUPPLIERS, 1):
        contract(i, *row)
    policy()
