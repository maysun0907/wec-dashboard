import json

import pytest

from app.ingest import alkamel as a
from app.ingest.snapshot import source_snapshot


def test_test_day_does_not_shift_the_2013_championship(monkeypatch):
    folders = ["05_CIRCUIT OF THE AMERICAS TEST", "06_CIRCUIT OF THE AMERICAS",
               "07_FUJI SPEED WAY", "08_SHANGHAI", "09_BAHRAIN"]
    monkeypatch.setattr(a, "_fetch", lambda _: "<app-root></app-root>")
    monkeypatch.setattr(a, "_cloud_paths", lambda _: [f"Results/03_2013/{p}/file" for p in folders])
    monkeypatch.setattr(a, "_season_param_for_year", lambda _: "03_2013")
    for rnd, folder in enumerate(folders[1:], 5):
        assert a.resolve_event_params(2013, rnd) == ("03_2013", folder)
    assert a._championship_round("07_2017", folders[2]) == 7


def test_legacy_full_hour_is_scoped_to_reconciled_events(monkeypatch):
    path = "Results/07_2017/09_BAHRAIN%20INTERNATIONAL%20CIRCUIT/210_FIA%20WEC/201711181600_Race/"
    name = "Hour%206/05_Classification_Race_Hour%206.CSV"
    link = f'<a href="{path}{name}">race</a>'
    monkeypatch.setattr(a, "_event_html", lambda *_: link)
    params = ("07_2017", "09_BAHRAIN INTERNATIONAL CIRCUIT")
    selected = a._list_race_csvs(*params)
    assert a.race_result_status(selected[1], "6 Hours of Bahrain") == "completed"
    assert a._list_race_csvs("06_2016", "08_OTHER") is None
    monkeypatch.setattr(a, "_event_html", lambda *_: link.replace("Hour%206", "Hour%205"))
    assert a._list_race_csvs(*params) is None
    assert a._list_race_csvs(*params, selected[1]) == selected


def test_archive_start_requires_exact_weekend_and_uses_first_group(monkeypatch):
    from types import SimpleNamespace
    from datetime import date, datetime
    root = "Results/06_2016/03_LE MANS/"
    folders = ["126_24 Heures du Mans/201606181500_Race",
               "126_24 Heures du Mans/201606161900_Qualifying Practice 2",
               "126_24 Heures du Mans/201606152200_Qualifying Practice 1",
               "00_FIA WEC - TEST DAY/201606011100_Qualifying"]
    monkeypatch.setattr(a, "_cloud_paths", lambda _: [root + f + "/file" for f in folders])
    weekend = a.archive_starts("06_2016")[3]
    event = SimpleNamespace(id=17, date_start=date(2016, 6, 18), date_end=date(2016, 6, 19),
                            circuit=SimpleNamespace(name="Circuit de la Sarthe"))
    session = SimpleNamespace(type="Q", start_time=None)
    assert not a.fill_archive_starts(event, [session], {**weekend, "RACE": "201609181500"})
    assert a.fill_archive_starts(event, [session], weekend) == 1
    assert session.start_time == datetime(2016, 6, 15, 20)
    assert not a.fill_archive_starts(event, [session], {**weekend, "Q": "201606152300"})
    with pytest.raises(ValueError, match="outside event"):
        a._weekend_start(event, "201610021010", "Europe/Paris")

PREFIX = '15_2026/07_BARCELONA-CATALUNYA/688_FIA WEC/202610181200_Race/06_Hour 6/'
FINAL = PREFIX + '03_Classification_Race_Hour 6_Final.CSV'
ANALYSIS = PREFIX + '23_Analysis_Race_Hour 6.CSV'


def cloud_fixture(monkeypatch):
    docs = {
        a.BASE + '/': '<html data-beasties-container><app-root></app-root></html>',
        a.CLOUD_INDEX: json.dumps({'type': 'seasons_index', 'seasons': [
            {'id': '15_2026', 'name': '2026', 'manifestUrl': 'wec/manifests/results_15_2026.json'}]}),
        a.CLOUD + '/wec/manifests/results_15_2026.json': json.dumps({'folders': [{'children': [
            {'url': 'wec/results/' + FINAL}, {'url': 'wec/results/' + ANALYSIS},
            {'url': 'wec/results/15_2026/06_FUJI SPEEDWAY/679_FIA WEC/file.CSV'}]}]}),
    }
    def fetch(url):
        return docs[a.BASE + '/'] if url.startswith(a.BASE) else docs[url]
    monkeypatch.setattr(a, '_fetch', fetch)
    return docs


def test_cloud_discovery_filters_event_and_uses_real_document_urls(monkeypatch):
    cloud_fixture(monkeypatch)
    assert a.resolve_event_params(2026, 7) == ('15_2026', '07_BARCELONA-CATALUNYA')
    selected = a._list_race_csvs('15_2026', '07_BARCELONA-CATALUNYA')
    assert selected == ('202610181200', a._cloud_url('wec/results/' + FINAL), a._cloud_url('wec/results/' + ANALYSIS))
    assert '06_FUJI' not in a._event_html('15_2026', '07_BARCELONA-CATALUNYA')
    assert a.race_result_status(selected[1], '6 Hours of Barcelona') == 'final'
    assert a.race_result_status(selected[1].replace('_Final', ''), '6 Hours of Barcelona') == 'completed'


@pytest.mark.parametrize("cloud", [True, False])
def test_split_season_uses_ending_year_independent_of_listing_order(monkeypatch, cloud):
    labels = [("2019-2020", "eight"), ("2018-2019", "seven"), ("2017", "six")]
    html = ("<app-root></app-root><html data-beasties-container>" if cloud else
            '<select name="season">' + "".join(f'<option value="{v}">{k}</option>' for k, v in labels) + "</select>")
    monkeypatch.setattr(a, "_fetch", lambda _: html)
    monkeypatch.setattr(a, "_cloud_seasons", lambda: [{"name": k, "id": v} for k, v in labels])
    assert a._season_param_for_year(2019) == "seven"
    assert a._season_param_for_year(2020) == "eight"
    assert a._season_param_for_year(2018) is None


def test_cloud_known_final_remains_available_when_listing_omits_it(monkeypatch):
    docs = cloud_fixture(monkeypatch)
    key = a.CLOUD + '/wec/manifests/results_15_2026.json'
    docs[key] = json.dumps({'folders': [{'children': [{'url': 'wec/results/' + ANALYSIS}]}]})
    for known in (a.BASE + '/Results/' + a.quote(FINAL, safe='/'), a._cloud_url('wec/results/' + FINAL)):
        selected = a._list_race_csvs('15_2026', '07_BARCELONA-CATALUNYA', known)
        assert selected[1] == a._cloud_url('wec/results/' + FINAL)


def test_cloud_session_analysis_weather_and_amended_priority(monkeypatch):
    docs = cloud_fixture(monkeypatch)
    session = '15_2026/07_BARCELONA-CATALUNYA/688_FIA WEC/202610161200_Free Practice 1/'
    classification = session + '03_Classification_Free Practice 1.CSV'
    analysis = session + '23_Analysis_Free Practice 1.CSV'
    weather = session + '26_Weather_Free Practice 1.CSV'
    race_weather = PREFIX + '26_Weather_Race_Hour 6.CSV'
    amended = FINAL.replace('_Final', '_Amended')
    paths = [FINAL, amended, ANALYSIS, classification, analysis, weather, race_weather]
    docs[a.CLOUD + '/wec/manifests/results_15_2026.json'] = json.dumps({
        'folders': [{'children': [{'children': [{'url': 'wec/results/' + p} for p in paths]}]}]})
    assert a._list_session_csvs('15_2026', '07_BARCELONA-CATALUNYA') == [
        ('FP1', '', a._cloud_url('wec/results/' + classification),
         a._cloud_url('wec/results/' + analysis), '202610161200')]
    assert a.find_weather_url('15_2026', '07_BARCELONA-CATALUNYA', 'FP1') == a._cloud_url('wec/results/' + weather)
    assert a.find_weather_url('15_2026', '07_BARCELONA-CATALUNYA', 'RACE') == a._cloud_url('wec/results/' + race_weather)
    assert a._list_race_csvs('15_2026', '07_BARCELONA-CATALUNYA')[1] == a._cloud_url('wec/results/' + amended)


@pytest.mark.parametrize('url', ['https://evil.test/wec/results/file.CSV', '//evil.test/wec/results/file.CSV',
                                'wec/results/../secret', 'wec/results/%2e%2e/secret',
                                'wec/results/file.CSV?token=bad', 'http://files.alkamelcloud.com/wec/results/file.CSV'])
def test_cloud_rejects_untrusted_document_urls(url):
    with pytest.raises(ValueError):
        a._cloud_url(url)


def test_legacy_csv_fetch_is_migrated_and_deduplicated(monkeypatch):
    calls = []
    monkeypatch.setattr(a, 'fetch_text', lambda url, **kwargs: calls.append(url) or 'NUMBER;TIME\n8;1:30.000')
    @source_snapshot
    def refresh():
        a._fetch(a.BASE + '/Results/' + a.quote(FINAL, safe='/'))
        a._fetch(a._cloud_url('wec/results/' + FINAL))
    refresh()
    assert calls == [a._cloud_url('wec/results/' + FINAL)]


def test_html_csv_response_and_unknown_portal_are_not_silent_empty_data(monkeypatch):
    with pytest.raises(ValueError, match='HTML'):
        a._parse_race_classification('<!doctype html><title>Loading...</title>')
    monkeypatch.setattr(a, '_fetch', lambda _: '<html>unexpected layout</html>')
    with pytest.raises(ValueError, match='selector missing'):
        a._season_param_for_year(2026)


def test_malformed_cloud_manifest_cannot_pass_as_unpublished_results(monkeypatch):
    docs = cloud_fixture(monkeypatch)
    docs[a.CLOUD + '/wec/manifests/results_15_2026.json'] = '{"folders":[]}'
    with pytest.raises(ValueError, match='Empty'):
        a._event_html('15_2026', '07_BARCELONA-CATALUNYA')
