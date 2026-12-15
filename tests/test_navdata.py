import io
import json

import pytest

from fpv.errors import NavdataError
from fpv.navdata import Navdata, default_navdata
from fpv.geo import FT_M


def test_loader_accepts_dict_and_list_values(testdata):
    mini = Navdata().add_json_file(testdata / "navdata/mini_navdata.json")
    fictitious = Navdata().add_json_file(testdata / "navdata/test_fictitious_navdata.json")
    # dict value -> one entry, list value -> several entries; always a list internally
    assert len(mini.candidates("GIVMI")) == 1
    assert len(fictitious.candidates("ZZAAA")) == 1
    assert len(fictitious.candidates("ZZDUP")) == 2
    assert all(isinstance(entries, list) for navdata in (mini, fictitious) for entries in navdata.points.values())
    assert mini.airways["Y101"] == ["GIVMI", "ERNAS", "TALAL", "ERMEL", "INBED"]
    assert "_note" not in fictitious.points


def test_lookup_picks_entry_closest_to_reference(testdata):
    navdata = Navdata().add_json_file(testdata / "navdata/test_fictitious_navdata.json")
    assert navdata.lookup("ZZDUP", (54.0, 3.0)).lat == 54.75
    assert navdata.lookup("ZZDUP", (-34.0, 151.0)).lat == -33.9
    assert navdata.lookup("NOPE") is None
    assert navdata.lookup("zzaaa").lat == 54.0


def test_airports_file_has_elevation(testdata):
    navdata = Navdata().add_json_file(testdata / "navdata/test_airports.json")
    assert navdata.lookup("EHAM").elev_m == -3.0
    assert navdata.lookup("LFPG").elev_m == 119.0


def test_merging_files_does_not_duplicate_the_same_point(testdata):
    navdata = Navdata()
    navdata.add_json_file(testdata / "navdata/mini_navdata.json")
    navdata.add_json_file(testdata / "navdata/test_airports.json")
    assert len(navdata.candidates("EDDM")) == 1
    assert navdata.lookup("EDDM").elev_m == 441.0  # elevation filled from the second file
    assert navdata.lookup("EHAM") is not None


def test_elevation_in_feet_and_bad_files(tmp_path):
    navdata = Navdata().add_dict({"points": {"AAAA": {"type": "airport", "lat": 1, "lon": 2, "elevation_ft": 100}}})
    assert navdata.lookup("AAAA").elev_m == pytest.approx(100 * FT_M)
    broken = tmp_path / "broken.json"
    broken.write_text("{not json", encoding="utf-8")
    with pytest.raises(NavdataError):
        Navdata().add_json_file(broken)
    with pytest.raises(NavdataError):
        Navdata().add_dict({"points": {"AAAA": {"lat": "x", "lon": 2}}})
    with pytest.raises(NavdataError):
        Navdata().add_dict({"points": {"AAAA": {"lat": 95, "lon": 2}}})
    with pytest.raises(NavdataError):
        Navdata().add_dict({"points": {"AAAA": "nope"}})


def test_ourairports_csv():
    csv_text = (
        '"id","ident","type","name","latitude_deg","longitude_deg","elevation_ft","gps_code","icao_code"\n'
        '1,"EHAM","large_airport","Schiphol",52.308601,4.76389,-11,"EHAM","EHAM"\n'
        '2,"XX-1","small_airport","No elevation",10.0,20.0,,"",""\n'
        '3,"OLD1","closed","Closed",1.0,2.0,5,"",""\n'
        '4,"BAD","small_airport","No coordinates",,,,"",""\n'
    )
    navdata = Navdata().add_ourairports_csv(io.StringIO(csv_text))
    eham = navdata.lookup("EHAM")
    assert (eham.type, eham.lat, eham.lon) == ("airport", 52.308601, 4.76389)
    assert eham.elev_m == pytest.approx(-11 * FT_M)
    assert navdata.lookup("XX-1").elev_m is None
    assert navdata.lookup("OLD1") is None and navdata.lookup("BAD") is None


def test_default_navdata_prefers_data_dir_and_flags_test_fallback(tmp_path):
    (tmp_path / "testdata" / "navdata").mkdir(parents=True)
    (tmp_path / "testdata" / "navdata" / "t.json").write_text(
        json.dumps({"points": {"TEST": {"type": "fix", "lat": 1, "lon": 1}}}), encoding="utf-8"
    )
    fallback = default_navdata(tmp_path)
    assert fallback.is_test and fallback.lookup("TEST") is not None

    (tmp_path / "data" / "navdata").mkdir(parents=True)
    assert default_navdata(tmp_path).is_test  # empty data dir still falls back
    (tmp_path / "data" / "navdata" / "real.json").write_text(
        json.dumps({"points": {"REAL": {"type": "fix", "lat": 2, "lon": 2}}}), encoding="utf-8"
    )
    real = default_navdata(tmp_path)
    assert not real.is_test and real.lookup("REAL") and real.lookup("TEST") is None


def test_default_navdata_of_the_repository_is_the_flagged_test_data(testdata):
    navdata = default_navdata(testdata.parent)
    assert navdata.is_test
    assert navdata.lookup("GIVMI") is not None and navdata.lookup("EHAM") is not None
