import csv

from leadkit.csvio import read_leads, write_leads


def test_import_apify_and_outscraper_aliases(tmp_path):
    source = tmp_path / "input.csv"
    source.write_text(
        "title,phoneUnformatted,categoryName,totalScore,reviewsCount,city\n"
        "Clinic One,9876543210,dentist,4.5,30,Warangal\n",
        encoding="utf-8",
    )
    rows = read_leads(str(source))
    assert rows[0]["name"] == "Clinic One"
    assert rows[0]["phone"] == "9876543210"
    assert rows[0]["category"] == "dentist"
    assert rows[0]["rating"] == "4.5"
    assert rows[0]["reviews"] == "30"


def test_csv_export_neutralizes_formula_injection(tmp_path):
    target = tmp_path / "safe.csv"
    write_leads(str(target), [{"name": "=HYPERLINK(1)", "phone": "+919876543210",
                               "city": "@formula", "address": "-danger"}])
    with target.open(newline="", encoding="utf-8") as stream:
        row = next(csv.DictReader(stream))
    assert row["name"].startswith("'=")
    assert row["phone"].startswith("'+")
    assert row["city"].startswith("'@")
    assert row["address"].startswith("'-")
