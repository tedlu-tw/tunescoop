import requests

from tunescoop.recognition import apple


class FakeResponse:
    def __init__(self, payload, status=200):
        self.payload = payload
        self.status = status

    def raise_for_status(self):
        if self.status >= 400:
            raise requests.HTTPError(str(self.status))

    def json(self):
        return self.payload


def song(title, artist, ms=265522):
    return {
        "wrapperType": "track",
        "kind": "song",
        "trackName": title,
        "artistName": artist,
        "trackTimeMillis": ms,
    }


def test_collects_each_spelling_once_and_skips_missing_stores():
    answers = {
        "us": FakeResponse({"results": [song("A Little Happiness", "Hebe Tien")]}),
        "jp": FakeResponse({"results": [song("小幸運", "田馥甄")]}),
        "kr": FakeResponse({"results": [song("A Little Happiness", "Hebe Tien")]}),
        "tw": FakeResponse({"resultCount": 0, "results": []}),
    }
    calls = []

    def get(url, params, timeout):
        calls.append(params)
        return answers[params["country"]]

    found = apple.lookup("1019650261", ("tw", "us", "jp", "kr"), get=get)
    assert found == [
        apple.AppleTrack("A Little Happiness", "Hebe Tien", 265522),
        apple.AppleTrack("小幸運", "田馥甄", 265522),
    ]
    assert calls[0] == {"id": "1019650261", "country": "tw"}


def test_errors_and_odd_results_are_skipped():
    def get(url, params, timeout):
        if params["country"] == "us":
            raise requests.ConnectionError("offline")
        if params["country"] == "jp":
            return FakeResponse({}, status=503)
        return FakeResponse(
            {
                "results": [
                    {"wrapperType": "collection", "collectionName": "Album"},
                    song("No Length", "X", ms=None),
                    song("Good", "Artist", ms=1000),
                ]
            }
        )

    assert apple.lookup("1", ("us", "jp", "kr"), get=get) == [
        apple.AppleTrack("Good", "Artist", 1000)
    ]
