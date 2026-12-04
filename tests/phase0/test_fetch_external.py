import requests

from scripts.phase0 import fetch_external

PARQUET = b"PAR1" + b"\x00" * 8 + b"PAR1"


class FakeStore:
    def __init__(self, keys=()):
        self.objects = dict.fromkeys(keys, b"")

    def exists(self, key):
        return key in self.objects

    def put(self, key, data):
        self.objects[key] = data


def test_planned_downloads_keep_upstream_names_and_skip_2020():
    pairs = fetch_external.planned_downloads()
    keys = [key for _, key in pairs]

    assert len(pairs) == 11 + 10
    assert "external/nflverse/pbp/play_by_play_2020.parquet" in keys
    assert "external/cfbfastr/pbp/play_by_play_2020.parquet" not in keys
    assert all(url.endswith(key.rsplit("/", 1)[-1]) for url, key in pairs)


def test_dry_run_fetches_nothing_and_lists_urls(capsys):
    calls = []
    cached = fetch_external.planned_downloads()[0][1]
    store = FakeStore([cached])

    code = fetch_external.main(["--dry-run"], store=store, http_get=calls.append)

    out = capsys.readouterr().out
    assert code == 0 and calls == []
    assert f"skip (cached): {cached}" in out
    assert out.count("would fetch:") == 20


def test_existing_keys_are_skipped_and_others_stored():
    pairs = fetch_external.planned_downloads()
    store = FakeStore([key for _, key in pairs[1:]])
    calls = []

    def http_get(url):
        calls.append(url)
        return PARQUET

    assert fetch_external.main([], store=store, http_get=http_get) == 0
    assert calls == [pairs[0][0]]
    assert store.objects[pairs[0][1]] == PARQUET


def test_failed_download_stops_run_nonzero():
    calls = []

    def http_get(url):
        calls.append(url)
        raise requests.HTTPError("404")

    store = FakeStore()

    assert fetch_external.main([], store=store, http_get=http_get) == 1
    assert len(calls) == 1 and store.objects == {}


def test_non_parquet_response_is_not_stored():
    store = FakeStore()

    code = fetch_external.main([], store=store, http_get=lambda url: b"<html>")

    assert code == 1 and store.objects == {}
