from types import SimpleNamespace

from news_digest import metrics
from news_digest.metrics import TopicMetrics


def usage(prompt, out, thoughts=None):
    return SimpleNamespace(
        usage_metadata=SimpleNamespace(
            prompt_token_count=prompt, candidates_token_count=out, thoughts_token_count=thoughts
        )
    )


def test_record_usage_counts_calls_and_tokens():
    m = TopicMetrics("p", "s", "S")
    metrics.set_current(m)
    try:
        metrics.record_usage(usage(100, 20, 5))
        metrics.record_usage(usage(50, 10))
        metrics.record_usage(SimpleNamespace())  # no usage reported: still a call
    finally:
        metrics.set_current(None)
    assert (m.model_calls, m.prompt_tokens, m.output_tokens) == (3, 150, 35)


def test_record_usage_without_current_topic_is_a_no_op():
    metrics.set_current(None)
    metrics.record_usage(usage(1, 1))  # must not raise


def test_count_stories():
    assert metrics.count_stories("• *A* x\n\n• *B* y") == 2
    assert metrics.count_stories("No new relevant news in the last 36 hours.") == 0


def test_summary_collapses_private_topics_and_totals_everything():
    rows = [
        TopicMetrics(
            "default",
            "tech",
            "Tech",
            public=True,
            articles=60,
            searches=1,
            reads=2,
            stories=5,
            publish_attempts=2,
            model_calls=3,
            prompt_tokens=1000,
            output_tokens=200,
            seconds=4.0,
        ),
        TopicMetrics("pradip", "secret-a", "Secret A", articles=10, stories=2, fallback=True, seconds=1.0),
        TopicMetrics("pradip", "secret-b", "Secret B", status="failed", seconds=0.5),
    ]
    md = metrics.summary_markdown(rows, "2026-12-30")
    assert "| `tech` | ✅ (self-corrected) | 60 | 1 | 2 | 5 | no | 3 | 1,000 / 200 | 4.0s |" in md
    assert "| private config (2 topics) | ❌ 1 failed | 10 | 0 | 0 | 2 | yes |" in md
    assert "secret" not in md.lower()
    assert "| **Total** | ❌ 1 failed | 70 |" in md


def test_save_public_skips_private_topics(tmp_path):
    rows = [TopicMetrics("default", "tech", "Tech", public=True, stories=3), TopicMetrics("p", "x", "X")]
    path = tmp_path / "runs" / "r.json"
    metrics.save_public(rows, path, "2026-12-30")
    assert '"x"' not in path.read_text() and '"tech"' in path.read_text()
    metrics.save_public(rows[1:], tmp_path / "none.json", "2026-12-30")
    assert not (tmp_path / "none.json").exists()
