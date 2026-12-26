import json

from news_digest import history

NOW = 1_800_000_000


def test_missing_or_corrupt_file_gives_empty_history(tmp_path):
    assert history.load(tmp_path / "none.json", 7, NOW) == {}
    bad = tmp_path / "bad.json"
    bad.write_text("not json")
    assert history.load(bad, 7, NOW) == {}
    bad.write_text("[1, 2]")
    assert history.load(bad, 7, NOW) == {}


def test_save_then_load_round_trip(tmp_path, make_article):
    path = tmp_path / "h.json"
    a = make_article(0, title="Big News")
    history.save(path, {}, [a], NOW)
    loaded = history.load(path, 7, NOW)
    assert loaded == {a.link: NOW, "big news": NOW}
    assert history.is_seen(loaded, a)
    assert history.is_seen(loaded, make_article(5, title="BIG NEWS"))  # same title, other link
    assert not history.is_seen(loaded, make_article(6))


def test_load_prunes_old_entries(tmp_path):
    path = tmp_path / "h.json"
    path.write_text(json.dumps({"old": NOW - 8 * 86400, "new": NOW - 86400, "junk": "x"}))
    assert history.load(path, 7, NOW) == {"new": NOW - 86400}


def test_save_keeps_existing_entries_without_mutating_input(tmp_path, make_article):
    path = tmp_path / "h.json"
    existing = {"earlier": NOW - 100}
    history.save(path, existing, [make_article(0)], NOW)
    assert existing == {"earlier": NOW - 100}
    assert "earlier" in json.loads(path.read_text())
