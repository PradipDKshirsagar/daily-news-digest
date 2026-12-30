import json

from news_digest import site


def test_record_keeps_stories_and_their_sources(make_article):
    arts = [make_article(0, source="Mint"), make_article(1, source="The Hindu"), make_article(2, source="Mint")]
    rec = site.digest_record("2026-12-30", "economy", "Economy", "• *A* — x. [#0] [#1] [#2]\n\n• *B* — y. [#1]", arts)
    assert rec["stories"][0]["sources"] == [
        {"name": "Mint", "url": "https://example.com/0"},
        {"name": "The Hindu", "url": "https://example.com/1"},
    ]
    assert [s["headline"] for s in rec["stories"]] == ["A", "B"]
    empty = site.digest_record("d", "s", "S", "No new relevant news in the last 36 hours.", arts)
    assert empty["stories"] == []


def test_build_writes_index_and_day_pages_escaping_content(tmp_path, make_article):
    arts = [make_article(0, title="t", source="R&D <Times>", link="javascript:alert(1)")]
    site.save_digest(tmp_path, "2026-12-29", "tech", "Tech", "• *Old* — x. [#0]", arts)
    site.save_digest(tmp_path, "2026-12-30", "tech", "Tech", "• *<b>New</b>* — y. [#0]", arts)
    runs = tmp_path / "data" / "runs"
    runs.mkdir(parents=True)
    totals = {
        "articles": 60,
        "searches": 1,
        "reads": 2,
        "tool_calls": 3,
        "stories": 5,
        "fallbacks": 0,
        "self_corrections": 1,
        "model_calls": 4,
        "prompt_tokens": 9000,
        "output_tokens": 1000,
        "seconds": 12.5,
    }
    (runs / "2026-12-30T030000.json").write_text(json.dumps({"date": "2026-12-30", "topics": [], "totals": totals}))

    pages = site.build(tmp_path)

    assert {p.name for p in pages} == {"index.html", "2026-12-29.html", "2026-12-30.html"}
    index = (tmp_path / "index.html").read_text()
    assert "&lt;b&gt;New&lt;/b&gt;" in index and "<b>New</b>" not in index  # latest day, escaped
    assert "Old" not in index
    assert "R&amp;D &lt;Times&gt;" in index
    assert "javascript:" not in index  # unsafe link dropped
    assert "2,000" in index  # tokens per story = 10,000 / 5
    assert 'href="days/2026-12-29.html"' in index
    assert "Old" in (tmp_path / "days" / "2026-12-29.html").read_text()
    assert (tmp_path / ".nojekyll").exists()
    assert "<h2>Last run</h2>" in index


def test_build_with_no_data(tmp_path):
    site.build(tmp_path)
    assert "No digests yet" in (tmp_path / "index.html").read_text()


def test_second_run_on_the_same_day_adds_new_stories(tmp_path, make_article):
    arts = [make_article(0), make_article(1)]
    site.save_digest(tmp_path, "2026-12-30", "tech", "Tech", "• *A* — x. [#0]", arts)
    path = site.save_digest(tmp_path, "2026-12-30", "tech", "Tech", "• *A* — x. [#0]\n\n• *B* — y. [#1]", arts)
    assert [s["headline"] for s in json.loads(path.read_text())["stories"]] == ["A", "B"]


def test_evaluation_trend_is_rendered_newest_first(tmp_path):
    evals = tmp_path / "data" / "evals"
    evals.mkdir(parents=True)
    for name, valid, rel in [("2026-12-30-1", 40.0, 4.35), ("2026-12-30-2", 80.0, 4.26)]:
        summary = {
            "agent": {
                "first_try_valid_pct": valid,
                "relevance": rel,
                "grounded_yes_pct": 87.0,
                "stories": 23,
                "tokens_per_digest": 11645.0,
            },
            "pipeline": {"relevance": 4.08, "grounded_yes_pct": 96.0, "stories": 25, "tokens_per_digest": None},
        }
        (evals / f"{name}.json").write_text(json.dumps({"date": "2026-12-30", "summary": summary}))
    site.build(tmp_path)
    index = (tmp_path / "index.html").read_text()
    assert "Evaluation: research agent vs single call" in index
    assert index.index("80.0%") < index.index("40.0%")  # newest first
    assert "4.26 / 4.08" in index and "11,645 / –" in index
    assert not (tmp_path / "days" / "evals.html").exists()  # not mistaken for a day
