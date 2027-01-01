import unittest
from datetime import datetime
from bba_local_notices import notice_documents, document_signals
from bba_procurement_watch import scan


class LocalTests(unittest.TestCase):
    def test_press_links(self):
        source = "https://bakercountypress.com/wp-content/uploads/2026/12/land-use.pdf"
        data = [{"source_url": url, "date": date} for date, url in [
            ("2026-12-03", source), ("2026-12-04", source),
            ("2026-01-01", source.replace("land-use", "rezoning")),
            ("2026-12-30", source.replace("land-use", "newsletter")),
            ("2026-12-30", source.replace(".com/", ".com.invalid/"))]]
        self.assertEqual(notice_documents(data, datetime(2027, 1, 1)), [source])

    def test_planning(self):
        item = document_signals("Ordinance 2026-32 Special use for a communication tower 02-1S-20-0000-0000-0080")
        self.assertEqual(item["categoryHints"], ["plans", "utilities"])
        self.assertEqual(len(item["parcels"]), 1)
        self.assertFalse(item["publicationAllowed"])

    def test_nassau(self):
        html = '<a href="/home/park">Beach walkover repairs</a><a href="/home/park#comments">Repairs</a>'
        item, = scan("https://www.thecountyinsider.com/home/category/recreation", html, [])["local_projects_for_review"]
        self.assertEqual(item["categoryHints"], ["community"])
        self.assertFalse(item["publicationAllowed"])

    def test_agenda(self):
        result = scan("https://www.cityofmacclenny.com/AgendaCenter",
                      '<a href="/AgendaCenter/ViewFile/Agenda/_01012027-42">Agenda</a>', [])
        self.assertEqual(len(result["board_document_urls"]), 1)

    def test_procurement(self):
        result = scan("https://www.palmcoast.gov/procurement", "".join(
            f"<div><div>School improvements</div><div><div>Issued: 12/01/2026 <strong>Due:</strong> 01/01/{year} 02:00 PM</div> Details</div></div>"
            for year in [2000, 2099]), [])
        item, = result["local_projects_for_review"]
        self.assertEqual(item["title"], "School improvements")

    def test_manufacturing_news(self):
        row, = scan("https://www.flaglercounty.gov/News-articles",
                    '<a href="/News-articles/new">County welcomes manufacturer Published on January 1. New manufacturing facility</a>', [])["local_projects_for_review"]
        self.assertEqual(row["title"], "County welcomes manufacturer")
