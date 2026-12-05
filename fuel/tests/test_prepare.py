import csv
from io import StringIO

from django.core.management import call_command

from fuel.prepare import clean_stops

HEADER = ["OPIS Truckstop ID", "Truckstop Name", "Address", "City", "State", "Rack ID", "Retail Price"]


def row(id_, name="STOP", address="I-1, EXIT 1", city="Town", state="TX", price="3.000"):
    return dict(zip(HEADER, [id_, name, address, city, state, "1", price]))


def test_trims_and_collapses_spaces_and_uppercases_state():
    stops, _ = clean_stops([row(" 7 ", "  PILOT   #1 ", "I-35,  EXIT 271", " Jarrell ", "tx")])
    assert stops == [{"id": "7", "name": "PILOT #1", "address": "I-35, EXIT 271", "city": "Jarrell", "state": "TX",
                      "price": 3.0}]


def test_same_id_keeps_lowest_price():
    stops, report = clean_stops([row("20", "PILOT TRAVEL CENTER #1243", price="3.899"),
                                 row("20", "PILOT #1243", address="other", price="3.799")])
    assert [(s["name"], s["price"]) for s in stops] == [("PILOT #1243", 3.799)]
    assert report["duplicates"] == 1


def test_same_address_different_id_keeps_lowest_price():
    stops, _ = clean_stops([row("1", price="3.50"), row("2", address="i-1,  exit 1", city="TOWN", price="3.40")])
    assert [s["id"] for s in stops] == ["2"]


def test_links_chain_through_id_and_address():
    # 1 and 2 share an address; 2 and 3 share an ID: all one stop.
    stops, report = clean_stops([row("1", address="A", price="3.3"), row("2", address="A", price="3.2"),
                                 row("2", address="B", price="3.1")])
    assert [(s["id"], s["address"], s["price"]) for s in stops] == [("2", "B", 3.1)]
    assert report["duplicates"] == 2


def test_different_stops_stay_separate():
    stops, report = clean_stops([row("1", address="A"), row("2", address="B"), row("3", address="A", city="Other")])
    assert [s["id"] for s in stops] == ["1", "2", "3"]
    assert report["duplicates"] == 0


def test_odd_prices_are_flagged_and_left_out():
    stops, report = clean_stops([row("1", price="abc"), row("2", price="0"), row("3", price="12.5"),
                                 row("4", price="nan"), row("5", price="2.999")])
    assert [s["id"] for s in stops] == ["5"]
    assert len(report["odd_prices"]) == 4


def test_odd_price_does_not_win_a_duplicate_group():
    stops, _ = clean_stops([row("1", price="0.01"), row("1", price="3.10")])
    assert [s["price"] for s in stops] == [3.10]


def test_non_us_rows_are_dropped():
    stops, report = clean_stops([row("1", state="ON"), row("2", state="DC")])
    assert [s["id"] for s in stops] == ["2"]
    assert report["non_us"] == 1


def test_command_writes_stops_and_reports(tmp_path):
    prices, out = tmp_path / "prices.csv", tmp_path / "stops.csv"
    with open(prices, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=HEADER)
        writer.writeheader()
        writer.writerows([row("1", price="3.5"), row("1", price="3.4"), row("2", state="QC"), row("3", price="x")])
    stdout = StringIO()
    call_command("prepare_stops", prices=prices, out=out, stdout=stdout)

    with open(out, newline="", encoding="utf-8") as f:
        written = list(csv.DictReader(f))
    assert [(r["id"], r["price"]) for r in written] == [("1", "3.4")]
    report = stdout.getvalue()
    assert "Rows read:           4" in report
    assert "Non-US rows dropped: 1" in report
    assert "Odd prices flagged:  1" in report
    assert "Duplicates merged:   1" in report
