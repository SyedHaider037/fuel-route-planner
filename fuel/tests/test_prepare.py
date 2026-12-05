import csv
from io import StringIO

import pytest
from django.core.management import CommandError, call_command

from fuel.prepare import add_coordinates, census_names, clean_stops, load_census_places, normalize_place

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


CENSUS_HEADER = "USPS|GEOID|GEOIDFQ|ANSICODE|NAME|LSAD|FUNCSTAT|ALAND|AWATER|ALAND_SQMI|AWATER_SQMI|INTPTLAT|INTPTLONG"


def write_census(path, rows):
    """rows: (state, NAME, aland, lat, lng)"""
    lines = [CENSUS_HEADER] + [f"{st}|1|x|1|{name}|25|A|{aland}|0|0|0|{lat}|{lng}" for st, name, aland, lat, lng in rows]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


@pytest.mark.parametrize("a, b", [("St. Louis", "Saint Louis"), ("Ft Worth", "Fort Worth"), ("Mt Vernon", "Mount Vernon"),
                                  ("Mc Calla", "McCalla"), ("Winston-Salem", "Winston Salem"), ("O'Fallon", "OFallon")])
def test_normalize_place_matches_spelling_variants(a, b):
    assert normalize_place(a) == normalize_place(b)


def test_normalize_place_keeps_different_towns_apart():
    assert normalize_place("Salem") != normalize_place("Winston-Salem")


@pytest.mark.parametrize("raw, main, aliases", [
    ("Abbeville city", "Abbeville", []),
    ("Abanda CDP", "Abanda", []),
    ("Redford charter township", "Redford", []),
    ("Autaugaville CCD", "Autaugaville", []),
    ("Carson City", "Carson City", ["Carson"]),
    ("Boise City city", "Boise City", ["Boise"]),
    ("Town of Pecos city", "Town of Pecos", ["Pecos"]),
    ("San Buenaventura (Ventura) city", "San Buenaventura", ["Ventura"]),
    ("Louisville/Jefferson County metro government (balance)", "Louisville/Jefferson County",
     ["Louisville", "Jefferson County"]),
])
def test_census_names(raw, main, aliases):
    assert census_names(raw) == (main, aliases)


def test_load_census_places(tmp_path):
    census = tmp_path / "places.txt"
    write_census(census, [
        ("TX", "Springfield CDP", 10, 1.0, 1.0),
        ("TX", "Springfield city", 99, 2.0, 2.0),          # larger land area wins
        ("TN", "Nashville-Davidson metropolitan government (balance)", 5, 3.0, 3.0),
        ("TN", "Nashville CDP", 1, 4.0, 4.0),              # a real name beats an alias
        ("PR", "San Juan zona urbana", 5, 5.0, 5.0),       # not a US state
    ])
    places = load_census_places(census)
    assert places[("springfield", "TX")] == (2.0, 2.0)
    assert places[("nashville", "TN")] == (4.0, 4.0)
    assert places[("nashvilledavidson", "TN")] == (3.0, 3.0)
    assert not any(state == "PR" for _, state in places)


def test_add_coordinates_uses_census_then_fallback():
    stops = [{"id": "1", "name": "A", "city": "St Louis", "state": "MO"},
             {"id": "2", "name": "B", "city": "Raphine", "state": "VA"},
             {"id": "3", "name": "C", "city": "Nowhere", "state": "VA"}]
    located, report = add_coordinates(stops, {("saintlouis", "MO"): (38.6, -90.2)}, {("raphine", "VA"): (37.9, -79.2)})
    assert [(s["id"], s["lat"], s["lng"]) for s in located] == [("1", 38.6, -90.2), ("2", 37.9, -79.2)]
    assert (report["census"], report["fallback"]) == (1, 1)
    assert [s["id"] for s in report["unmatched"]] == ["3"]


def test_command_writes_stops_places_and_report(tmp_path):
    prices, census, fallbacks = tmp_path / "prices.csv", tmp_path / "census.txt", tmp_path / "fallbacks.csv"
    cousubs = tmp_path / "cousubs.txt"
    out, places_out, unplaced_out = tmp_path / "stops.csv", tmp_path / "us_places.csv", tmp_path / "unplaced.csv"
    with open(prices, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=HEADER)
        writer.writeheader()
        writer.writerows([row("1", price="3.5"), row("1", price="3.4"), row("2", state="QC"), row("3", price="x"),
                          row("4", address="B", city="Raphine", state="VA"), row("5", address="C", city="Lost"),
                          row("6", address="D", city="Edison", state="NJ")])
    write_census(census, [("TX", "Town city", 1, 31.5, -97.1)])
    write_census(cousubs, [("NJ", "Edison township", 1, 40.5, -74.4), ("TX", "Town CCD", 1, 9.0, 9.0)])
    fallbacks.write_text("city,state,lat,lng\nRaphine,VA,37.93,-79.23\n", encoding="utf-8")
    stdout = StringIO()
    call_command("prepare_stops", prices=prices, census=census, cousubs=cousubs, fallbacks=fallbacks, out=out,
                 places_out=places_out, unplaced_out=unplaced_out, stdout=stdout)

    with open(out, newline="", encoding="utf-8") as f:
        written = list(csv.DictReader(f))
    # Stop 1 gets the Census place, not the same-named county subdivision; stop 6 is found as a township.
    assert [(r["id"], r["price"], r["lat"], r["lng"]) for r in written] == [("1", "3.4", "31.5", "-97.1"),
                                                                           ("4", "3.0", "37.93", "-79.23"),
                                                                           ("6", "3.0", "40.5", "-74.4")]
    with open(places_out, newline="", encoding="utf-8") as f:
        assert [(r["name"], r["state"]) for r in csv.DictReader(f)] == [("edison", "NJ"), ("town", "TX"),
                                                                       ("raphine", "VA")]
    report = stdout.getvalue()
    for expected in ["Rows read:           7", "Non-US rows dropped: 1", "Odd prices flagged:  1",
                     "Duplicates merged:   1", "Census matches:      2", "Fallback matches:    1",
                     "Unplaced (left out): 1", "5 STOP (Lost, TX)", "Located 75.0% of stops"]:
        assert expected in report
    with open(unplaced_out, newline="", encoding="utf-8") as f:
        assert [(r["id"], r["city"], r["state"]) for r in csv.DictReader(f)] == [("5", "Lost", "TX")]


def test_command_explains_a_missing_census_file(tmp_path):
    with pytest.raises(CommandError, match="2026_Gaz_place_national.zip"):
        call_command("prepare_stops", census=tmp_path / "missing.txt", out=tmp_path / "s.csv",
                     places_out=tmp_path / "p.csv", stdout=StringIO())
    census = tmp_path / "census.txt"
    write_census(census, [])
    with pytest.raises(CommandError, match="2026_Gaz_cousubs_national.zip"):
        call_command("prepare_stops", census=census, cousubs=tmp_path / "missing.txt", out=tmp_path / "s.csv",
                     places_out=tmp_path / "p.csv", stdout=StringIO())
