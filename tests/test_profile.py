"""Step 4: estimated vertical profile and times for FPL2012 models."""
from math import sqrt

import pytest

from app import app
from fpv.geo import FT_M, KT_MPS, NM_M, distance_m
from fpv.model import point_label
from fpv.navdata import Navdata
from fpv.parse_fixm import parse_fixm
from fpv.parse_fpl2012 import parse_fpl2012
from fpv.profile import ProfileConfig, estimate_profile, isa_temperature_k, mach_to_tas_mps
from fpv.timing import flight_timing

CLIMB = 400 * FT_M / NM_M        # m per m
DESCENT = 318 * FT_M / NM_M


def nav(testdata, *names):
    navdata = Navdata()
    for name in names:
        navdata.add_json_file(testdata / "navdata" / name)
    return navdata


def plan(route, item18="DEP/5000N00300E DEST/5800N00300E DOF/261215", dest="ZZZZ0300", navdata=None, dep="ZZZZ1200"):
    text = f"(FPL-TST1-IS\n-A320/M-S/S\n-{dep}\n-{route}\n-{dest}\n-{item18})"
    return parse_fpl2012(text, navdata)


def edge(testdata, name):
    return parse_fpl2012(testdata / "fpl2012/edge" / name, nav(testdata, "test_fictitious_navdata.json"))


def estimated_points(model):
    return [p for p in model.points if p.source == "estimated"]


def leg_lengths(model):
    return [distance_m(a.lat, a.lon, b.lat, b.lon) for a, b in zip(model.points, model.points[1:])]


def fly_time(model, s0, s1, tas, step=10.0):
    """Independent numerical oracle: 250 kt (or tas if lower) below FL100 on the model's own profile, else tas."""
    stations = [(p.along_route_m, p.alt_m) for p in model.points if p.along_route_m is not None]
    xs, ys = zip(*stations)

    def altitude(s):
        for (a, alt_a), (b, alt_b) in zip(stations, stations[1:]):
            if s <= b:
                return alt_a if b == a else alt_a + (alt_b - alt_a) * (s - a) / (b - a)
        return ys[-1]

    n = max(1, int((s1 - s0) / step))
    ds = (s1 - s0) / n
    return sum(
        ds / (min(tas, 250 * KT_MPS) if altitude(s0 + (k + 0.5) * ds) < 10000 * FT_M else tas) for k in range(n)
    )


# ---------------------------------------------------------------- case 1 (README)

@pytest.fixture
def case1(testdata):
    navdata = nav(testdata, "mini_navdata.json", "test_airports.json")
    parsed = parse_fpl2012(testdata / "fpl2012/EDDM-EDDL_UFO001.fpl", navdata)
    return parsed, estimate_profile(parsed)


def test_case1_monotonic_climb_to_fl320_cruise_then_descent(case1):
    _, model = case1
    altitudes = [p.alt_m for p in model.points]
    level = 32000 * FT_M
    top = [i for i, a in enumerate(altitudes) if a == pytest.approx(level)]
    assert top, "FL320 is reached"
    assert altitudes[: top[0] + 1] == sorted(altitudes[: top[0] + 1])               # monotonic climb
    assert altitudes[top[-1]:] == sorted(altitudes[top[-1]:], reverse=True)         # monotonic descent
    assert max(altitudes) == pytest.approx(level)
    assert altitudes[0] == pytest.approx(441.0) and altitudes[-1] == pytest.approx(41.0)  # aerodrome elevations


def test_case1_toc_and_tod_are_inserted_and_flagged_estimated(case1):
    parsed, model = case1
    toc, tod = estimated_points(model)
    assert (toc.estimated_properties, tod.estimated_properties) == (["TOP_OF_CLIMB"], ["TOP_OF_DESCENT"])
    assert toc.properties == [] and tod.properties == []     # properties only holds values read from a file
    for p in (toc, tod):
        assert (p.name, p.kind, p.role, p.filed, p.via_airway) == (None, "trajectory_point", "enroute", False, None)
        assert p.resolved and p.alt_is_estimated and p.time_is_estimated
        assert p.alt_m == pytest.approx(32000 * FT_M)
    assert [point_label(p) for p in (toc, tod)] == ["TOC", "TOD"]
    assert len(model.points) == len(parsed.points) + 2
    # geometry: climb 441 m -> FL320 at 400 ft/NM, descent FL320 -> 41 m at 318 ft/NM
    total = model.points[-1].along_route_m
    assert toc.along_route_m == pytest.approx((32000 * FT_M - 441.0) / CLIMB, abs=1.0)
    assert tod.along_route_m == pytest.approx(total - (32000 * FT_M - 41.0) / DESCENT, abs=1.0)
    # the inserted points lie on the route leg they were inserted into
    for p in (toc, tod):
        index = model.points.index(p)
        before, after = model.points[index - 1], model.points[index + 1]
        assert distance_m(before.lat, before.lon, p.lat, p.lon) + distance_m(p.lat, p.lon, after.lat, after.lon) \
            == pytest.approx(distance_m(before.lat, before.lon, after.lat, after.lon), abs=1.0)


def test_case1_flags_and_input_is_not_modified(case1):
    parsed, model = case1
    assert all(p.alt_m is None and p.along_route_m is None for p in parsed.points)
    assert all(p.alt_is_estimated and p.time_is_estimated for p in model.points[1:-1])
    assert not model.points[0].alt_is_estimated and not model.points[-1].alt_is_estimated  # known elevations
    assert all(p.time_is_estimated for p in model.points)
    assert [p.name for p in model.points if p.filed] == [p.name for p in parsed.points if p.filed]
    assert any("ESTIMATED" in w for w in model.warnings)


def test_case1_times_are_eobt_plus_taxi_then_250kt_below_fl100_and_filed_tas_above(case1):
    _, model = case1
    tas = 395 * KT_MPS
    assert model.points[0].time_utc.isoformat() == "2024-06-20T00:10:00+00:00"
    times = [p.time_utc for p in model.points]
    assert times == sorted(times) and len(set(times)) == len(times)
    total = model.points[-1].along_route_m
    assert total == pytest.approx(sum(leg_lengths(model)), abs=1.0)
    flown = (model.points[-1].time_utc - model.points[0].time_utc).total_seconds()
    assert flown == pytest.approx(fly_time(model, 0, total, tas), abs=2.0)
    assert total / tas + 3 * 60 < flown < 52 * 60           # slower than a flat 395 kt (44:03), still under FIXM
    assert 48 * 60 < flown < 49 * 60                          # 48:40 (FIXM trajectory 52:26, filed EET 0053)


# ---------------------------------------------------------------- e03: per-segment levels

def test_e03_profile_uses_per_segment_levels(testdata):
    parsed = edge(testdata, "e03_speed_level_change.fpl")
    model = estimate_profile(parsed)
    total = model.points[-1].along_route_m
    # peak where climb and descent meet; elevations unknown -> 0 m
    s_peak = DESCENT * total / (CLIMB + DESCENT)
    names = [p.name for p in model.points]
    zzbbb = model.points[names.index("ZZBBB")]
    (peak,) = estimated_points(model)
    assert peak.estimated_properties == ["TOP_OF_CLIMB", "TOP_OF_DESCENT"]
    assert peak.along_route_m == pytest.approx(s_peak, abs=1.0)
    assert peak.alt_m == pytest.approx(CLIMB * s_peak, abs=1.0)
    # F250 is still not reached at ZZBBB (24 000 ft); only because the level changes to F310 there does the
    # profile keep climbing through 25 000 ft
    assert zzbbb.alt_m < 25000 * FT_M < peak.alt_m < 31000 * FT_M
    assert zzbbb.along_route_m < s_peak
    # without the change the aircraft levels off at F250
    unchanged = estimate_profile(parse_fpl2012(
        (testdata / "fpl2012/edge/e03_speed_level_change.fpl").read_text().replace("/N0420F310", ""),
        nav(testdata, "test_fictitious_navdata.json"),
    ))
    assert max(p.alt_m for p in unchanged.points) == pytest.approx(25000 * FT_M)
    assert [p.estimated_properties for p in estimated_points(unchanged)] == [["TOP_OF_CLIMB"], ["TOP_OF_DESCENT"]]
    # speed group: 400 kt up to ZZBBB, 420 kt from ZZBBB (250 kt below FL100 in both)
    by_name = {p.name: p for p in model.points}
    seconds = lambda a, b: (b.time_utc - a.time_utc).total_seconds()
    assert seconds(by_name["ZZAAA"], by_name["ZZBBB"]) == pytest.approx(
        fly_time(model, by_name["ZZAAA"].along_route_m, by_name["ZZBBB"].along_route_m, 400 * KT_MPS), abs=2.0)
    assert seconds(by_name["ZZBBB"], peak) == pytest.approx(
        fly_time(model, by_name["ZZBBB"].along_route_m, peak.along_route_m, 420 * KT_MPS), abs=2.0)
    assert seconds(by_name["ZZCCC"], model.points[-1]) == pytest.approx(
        fly_time(model, by_name["ZZCCC"].along_route_m, total, 420 * KT_MPS), abs=2.0)


def test_level_change_on_a_long_route_gives_two_cruise_levels():
    model = estimate_profile(plan("N0400F250 DCT 5100N00300E DCT 5200N00300E DCT 5300N00300E/N0420F310 DCT 5500N00300E"))
    toc1, toc2, tod = estimated_points(model)
    assert [p.estimated_properties for p in (toc1, toc2, tod)] == [["TOP_OF_CLIMB"], ["TOP_OF_CLIMB"], ["TOP_OF_DESCENT"]]
    assert toc1.alt_m == pytest.approx(25000 * FT_M) and toc1.along_route_m == pytest.approx(62.5 * NM_M, abs=1.0)
    assert toc2.alt_m == pytest.approx(31000 * FT_M)
    change = next(p for p in model.points if p.change)
    assert toc2.along_route_m == pytest.approx(change.along_route_m + 6000 * FT_M / CLIMB, abs=1.0)
    total = model.points[-1].along_route_m
    assert tod.alt_m == pytest.approx(31000 * FT_M)
    assert tod.along_route_m == pytest.approx(total - 31000 * FT_M / DESCENT, abs=1.0)
    levels = [round(p.alt_m / FT_M) for p in model.points if p.name in ("5200N00300E", "5300N00300E")]
    assert levels == [25000, 25000]
    # two TAS groups: 400 kt before the change, 420 kt after
    expected = fly_time(model, 0, change.along_route_m, 400 * KT_MPS) \
        + fly_time(model, change.along_route_m, total, 420 * KT_MPS)
    assert (model.points[-1].time_utc - model.points[0].time_utc).total_seconds() == pytest.approx(expected, abs=1.0)


# ---------------------------------------------------------------- Mach -> TAS (ISA)

def test_isa_and_mach_conversion():
    assert isa_temperature_k(0) == 288.15
    assert isa_temperature_k(11000) == pytest.approx(288.15 - 0.0065 * 11000)
    assert isa_temperature_k(15000) == 216.65
    assert mach_to_tas_mps(1.0, 0) == pytest.approx(661.47 * KT_MPS)
    assert mach_to_tas_mps(1.0, 12000) == pytest.approx(661.47 * sqrt(216.65 / 288.15) * KT_MPS)
    assert mach_to_tas_mps(0.82, 35000 * FT_M) / KT_MPS == pytest.approx(472.65, abs=0.1)


def test_e10_mach_time_uses_tas_at_the_filed_level(testdata, expected):
    model = estimate_profile(edge(testdata, "e10_mach.fpl"))
    assert expected["e10_mach"]["initial"]["mach"] == 0.82
    tas = 0.82 * 661.47 * sqrt((288.15 - 0.0065 * 35000 * FT_M) / 288.15) * KT_MPS
    total = model.points[-1].along_route_m
    assert (model.points[-1].time_utc - model.points[0].time_utc).total_seconds() == pytest.approx(
        fly_time(model, 0, total, tas), abs=2.0)


def test_mach_change_uses_the_new_level():
    model = estimate_profile(plan("M082F300 DCT 5100N00300E DCT 5300N00300E/M084F390 DCT 5500N00300E"))
    change = next(p for p in model.points if p.change)
    total = model.points[-1].along_route_m
    first = mach_to_tas_mps(0.82, 30000 * FT_M)
    second = mach_to_tas_mps(0.84, 39000 * FT_M)
    expected = fly_time(model, 0, change.along_route_m, first) + fly_time(model, change.along_route_m, total, second)
    assert (model.points[-1].time_utc - model.points[0].time_utc).total_seconds() == pytest.approx(expected, abs=2.0)


# ---------------------------------------------------------------- short routes, edge cases

def test_short_route_peaks_where_climb_and_descent_meet():
    model = estimate_profile(plan("N0400F320 DCT 5020N00300E", dest="ZZZZ0020",
                                  item18="DEP/5000N00300E DEST/5040N00300E DOF/261215"))
    (peak,) = estimated_points(model)
    total = model.points[-1].along_route_m
    assert peak.estimated_properties == ["TOP_OF_CLIMB", "TOP_OF_DESCENT"]
    assert peak.along_route_m == pytest.approx(DESCENT * total / (CLIMB + DESCENT), abs=1.0)
    assert peak.alt_m == pytest.approx(CLIMB * peak.along_route_m, abs=1.0)
    assert peak.alt_m < 32000 * FT_M
    assert point_label(peak) == "TOC/TOD"
    # the whole flight stays below FL100: 250 kt throughout (filed 400 kt is not used)
    assert peak.alt_m < 10000 * FT_M
    assert (model.points[-1].time_utc - model.points[0].time_utc).total_seconds() == pytest.approx(
        total / (250 * KT_MPS), abs=1.0)


def test_custom_config_and_validation():
    route = "N0400F320 DCT 5100N00300E"
    model = estimate_profile(plan(route), ProfileConfig(climb_ft_per_nm=800, descent_ft_per_nm=400, taxi_s=0))
    assert model.points[0].time_utc.isoformat() == "2026-12-15T12:00:00+00:00"   # EOBT, no taxi
    assert estimated_points(model)[0].along_route_m == pytest.approx(32000 * FT_M / (800 * FT_M / NM_M), abs=1.0)
    for bad in ({"climb_ft_per_nm": 0}, {"descent_ft_per_nm": -1}, {"taxi_s": -5}, {"climb_ft_per_nm": float("nan")}):
        with pytest.raises(ValueError):
            ProfileConfig(**bad)


def test_elevation_from_navdata_and_assumed_zero_with_warning(testdata):
    known = estimate_profile(parse_fpl2012(
        testdata / "fpl2012/EDDM-EDDL_UFO001.fpl", nav(testdata, "mini_navdata.json", "test_airports.json")))
    assert known.departure.elev_m == 441.0 and not any("unknown" in w for w in known.warnings)
    unknown = estimate_profile(plan("N0400F320 DCT 5100N00300E"))
    assert sum("Elevation of ZZZZ unknown" in w for w in unknown.warnings) == 2
    assert unknown.points[0].alt_m == 0.0 and unknown.points[0].alt_is_estimated


def test_truncated_route_has_no_descent(testdata):
    model = estimate_profile(edge(testdata, "e08_truncated.fpl"))
    assert [p.alt_m for p in model.points] == sorted(p.alt_m for p in model.points)
    assert not any("TOP_OF_DESCENT" in p.estimated_properties for p in model.points)
    assert any("no descent" in w for w in model.warnings)


def test_unresolved_point_is_a_gap_without_altitude_or_time(testdata):
    model = estimate_profile(edge(testdata, "e06_unknown_point.fpl"))
    gap = next(p for p in model.points if p.name == "ZZXXX")
    assert gap.alt_m is None and gap.time_utc is None and gap.along_route_m is None
    assert gap.alt_is_estimated and gap.time_is_estimated
    assert all(p.time_utc is not None for p in model.points if p.resolved)
    assert any("bridge the gap" in w for w in model.warnings)


def test_missing_eobt_date_or_level_is_reported_not_guessed():
    no_date = estimate_profile(plan("N0400F320 DCT 5100N00300E", item18="DEP/5000N00300E DEST/5800N00300E"))
    assert all(p.time_utc is None and p.time_is_estimated for p in no_date.points)
    assert any("times not estimated" in w for w in no_date.warnings)
    assert all(p.alt_m is not None for p in no_date.points)
    vfr = estimate_profile(plan("N0120VFR DCT 5100N00300E"))
    assert all(p.alt_m is None for p in vfr.points)
    assert any("altitudes not estimated" in w for w in vfr.warnings)
    assert all(p.time_utc is not None for p in vfr.points)


def test_estimation_is_for_fpl2012_only():
    with pytest.raises(ValueError):
        estimate_profile(parse_fixm("testdata/fixm/EDDM-EDDL_UFO001_FFP.xml"))


def test_eham_lfpg_estimate(testdata, expected):
    case = expected["a01_EHAM_LFPG"]
    model = estimate_profile(parse_fpl2012(testdata / case["fpl"], nav(testdata, "test_airports.json")))
    total = model.points[-1].along_route_m
    # same horizontal route as the synthetic FIXM trajectory (total 216.1 NM) within the great-circle difference
    assert total / NM_M == pytest.approx(case["total_distance_nm"], abs=1.5)
    toc, tod = estimated_points(model)
    assert toc.alt_m == pytest.approx(30000 * FT_M) and tod.alt_m == pytest.approx(30000 * FT_M)
    assert model.points[0].alt_m == pytest.approx(-3.0) and model.points[-1].alt_m == pytest.approx(119.0)
    assert model.points[0].time_utc.isoformat() == "2026-12-15T09:10:00+00:00"
    assert (model.points[-1].time_utc - model.points[0].time_utc).total_seconds() == pytest.approx(
        fly_time(model, 0, total, 420 * KT_MPS), abs=2.0)


# ---------------------------------------------------------------- estimated vs file properties, timing

def test_level_off_is_estimated_only_and_properties_stay_empty_for_fpl2012():
    # F320 then a change down to F250 -> the profile descends and levels off: LEVEL_OFF is estimated, never filed
    model = estimate_profile(plan("N0400F320 DCT 5100N00300E DCT 5300N00300E/N0400F250 DCT 5500N00300E DCT 5700N00300E"))
    estimated = [p for p in model.points if p.estimated_properties]
    assert any("LEVEL_OFF" in p.estimated_properties for p in estimated)
    assert all(p.properties == [] for p in model.points)


def test_filed_tas_below_250_kt_is_not_raised():
    model = estimate_profile(plan("N0120F050 DCT 5100N00300E"))
    total = model.points[-1].along_route_m
    assert (model.points[-1].time_utc - model.points[0].time_utc).total_seconds() == pytest.approx(
        fly_time(model, 0, total, 120 * KT_MPS), abs=2.0)
    assert (model.points[-1].time_utc - model.points[0].time_utc).total_seconds() == pytest.approx(
        total / (120 * KT_MPS), abs=2.0)


def test_flight_timing_side_by_side(case1, testdata):
    _, estimated = case1
    fpl = flight_timing(estimated)
    fixm = flight_timing(parse_fixm(testdata / "fixm/EDDM-EDDL_UFO001_FFP.xml"))
    assert fpl["filed_eet_s"] == fixm["filed_eet_s"] == 53 * 60
    assert fpl["trajectory_s"] is None and fixm["estimated_total_s"] is None
    assert fixm["trajectory_s"] == 52 * 60 + 26
    assert 48 * 60 < fpl["estimated_total_s"] < 49 * 60


def test_api_exposes_timing_per_flight():
    app.config["TESTING"] = True
    with app.test_client() as client:
        fpl = _post_fpl(client).get_json()
        with open("testdata/fixm/EDDM-EDDL_UFO001_FFP.xml", "rb") as source:
            from io import BytesIO
            fixm = client.post("/api/parse", data={"slot": "A", "file": (BytesIO(source.read()), "a.xml")},
                               content_type="multipart/form-data").get_json()
    assert fpl["timing"]["filed_eet_s"] == 3180 and 2900 < fpl["timing"]["estimated_total_s"] < 2950
    assert fpl["timing"]["trajectory_s"] is None
    assert fixm["timing"] == {"estimated_total_s": None, "filed_eet_s": 3180, "trajectory_s": 3146}
    assert [p["estimated_properties"] for p in fpl["model"]["points"] if p["source"] == "estimated"] \
        == [["TOP_OF_CLIMB"], ["TOP_OF_DESCENT"]]


# ---------------------------------------------------------------- API

def _post_fpl(client, data=None, **form):
    from io import BytesIO
    path = "testdata/fpl2012/EDDM-EDDL_UFO001.fpl"
    with open(path, "rb") as source:
        payload = {"slot": "B", "file": (BytesIO(source.read()), "x.fpl"), **form}
    return client.post("/api/parse", data=payload, content_type="multipart/form-data")


def test_api_returns_estimated_profile_with_settings():
    app.config["TESTING"] = True
    with app.test_client() as client:
        default = _post_fpl(client).get_json()["model"]["points"]
        custom = _post_fpl(client, climb_ft_per_nm="800", taxi_min="0").get_json()["model"]["points"]
    assert [p["label"] for p in default if p["source"] == "estimated"] == ["TOC", "TOD"]
    toc_default = next(p for p in default if p["source"] == "estimated")
    toc_custom = next(p for p in custom if p["source"] == "estimated")
    assert toc_custom["along_route_m"] < toc_default["along_route_m"]
    assert custom[0]["time_utc"] == "2024-06-20T00:00:00Z"
    assert toc_default["filed"] is False and toc_default["alt_is_estimated"] is True


@pytest.mark.parametrize("field,value", [("climb_ft_per_nm", "abc"), ("descent_ft_per_nm", "-3"), ("taxi_min", "nan")])
def test_api_rejects_invalid_profile_settings(field, value):
    app.config["TESTING"] = True
    with app.test_client() as client:
        response = _post_fpl(client, **{field: value})
    assert response.status_code == 400
    assert "Invalid profile settings" in response.get_json()["error"]
