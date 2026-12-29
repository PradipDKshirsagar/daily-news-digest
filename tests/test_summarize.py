from datetime import date
from types import SimpleNamespace

import pytest
from google.genai import errors

from news_digest import summarize


@pytest.fixture
def articles(make_article):
    return [make_article(i) for i in range(3)]


class TestValidate:
    def test_keeps_cited_bullets_and_returns_cited_articles(self, articles):
        text, cited = summarize.validate("• *A* — x. [#0]\n• *B* — y. [#2] [#0]", articles)
        assert text == "• *A* — x. [#0]\n\n• *B* — y. [#2] [#0]"
        assert cited == [articles[0], articles[2]]

    def test_drops_bullets_without_valid_citation(self, articles):
        text, cited = summarize.validate("• *Real* — ok. [#1]\n• *Fake* — none.\n• *Bad* — [#99]", articles)
        assert text == "• *Real* — ok. [#1]"
        assert cited == [articles[1]]

    def test_strips_out_of_range_ids_but_keeps_valid_ones(self, articles):
        text, _ = summarize.validate("• *A* — x. [#0] [#42]", articles)
        assert text == "• *A* — x. [#0]"

    def test_ignores_intro_and_double_asterisk_lines(self, articles):
        text, _ = summarize.validate("Here is your digest:\n**Note** [#0]\n• *A* [#1]", articles)
        assert text == "• *A* [#1]"

    @pytest.mark.parametrize(
        "line",
        ["- *A* — x. [#0]", "* *A* — x. [#0]", "•*A* — x. [#0]", "*A* — x. [#0]"],
    )
    def test_normalizes_bullet_styles_without_breaking_bold(self, articles, line):
        text, _ = summarize.validate(line, articles)
        assert text == "• *A* — x. [#0]"

    @pytest.mark.parametrize(
        "line",
        ["- **A** — x. [#0]", "1. *A* — x. [#0]", "2) *A* — x. [#0]", "• *A* — x. [#0]"],
    )
    def test_repairs_markdown_bold_and_numbered_lines(self, articles, line):
        text, _ = summarize.validate(line, articles)
        assert text == "• *A* — x. [#0]"

    @pytest.mark.parametrize("cites", ["[#0, #1]", "[#0,1]", "[#0][#1]", "[#0] [#1]"])
    def test_accepts_grouped_citations(self, articles, cites):
        text, cited = summarize.validate(f"• *A* — x. {cites}", articles)
        assert summarize.CITATION.findall(text) == ["0", "1"]
        assert cited == articles[:2]

    def test_raises_when_nothing_valid(self, articles):
        with pytest.raises(RuntimeError, match="no valid cited bullets"):
            summarize.validate("I could not find any news.", articles)


class TestRender:
    def test_slack_links_use_source_names(self, make_article):
        arts = [make_article(0, link="https://a.com/x?y=1", source="Axios")]
        assert summarize.render("• *A* [#0]", arts, slack=True) == "• *A* <https://a.com/x?y=1|Axios>"

    def test_slack_escapes_special_characters_in_text(self, make_article):
        arts = [make_article(0, source="R&D <News>")]
        out = summarize.render("• *AT&T <beta>* [#0]", arts, slack=True)
        assert out == "• *AT&amp;T &lt;beta&gt;* <https://example.com/0|R&amp;D &lt;News&gt;>"

    def test_slack_joins_several_sources_and_skips_repeated_outlets(self, make_article):
        arts = [make_article(0, source="Mint"), make_article(1, source="The Hindu"), make_article(2, source="Mint")]
        out = summarize.render("• *A* — x. [#0] [#1][#2]", arts, slack=True)
        assert out == "• *A* — x. <https://example.com/0|Mint> · <https://example.com/1|The Hindu>"

    def test_plain_text_shows_source_and_url(self, make_article):
        arts = [make_article(0, source="Wired")]
        assert summarize.render("• *A* [#0]", arts, slack=False) == "• *A*\n    Wired: https://example.com/0"


class TestBuildPrompt:
    def test_includes_topic_ids_stars_and_descriptions(self, make_article, make_topic):
        arts = [
            make_article(0, title="Big launch", source="Reuters", preferred=True, description="Details"),
            make_article(1, title="Small post", source="Blog"),
        ]
        topic = make_topic(name="Crypto", focus="Regulation and ETFs.")
        prompt = summarize.build_prompt(topic, arts, date(2026, 12, 26))
        assert "write a digest about: Crypto." in prompt
        assert "What matters for this topic: Regulation and ETFs." in prompt
        assert "top 5 most significant" in prompt
        assert "December 26, 2026" in prompt
        assert "[#0] ★ Big launch (Reuters)" in prompt
        assert "Description: Details" in prompt
        assert "[#1] Small post (Blog)" in prompt


class FakeModels:
    def __init__(self, outcomes):
        self.outcomes = list(outcomes)
        self.calls = []

    def generate_content(self, model, contents, config):
        self.calls.append(model)
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return SimpleNamespace(text=outcome)


def client_error(code):
    return errors.ClientError(code, {"error": {"code": code, "message": "x", "status": "X"}})


class TestGenerate:
    def test_returns_first_model_output(self):
        models = FakeModels(["digest"])
        assert summarize.generate("p", SimpleNamespace(models=models), ["m1", "m2"]) == "digest"
        assert models.calls == ["m1"]

    @pytest.mark.parametrize("code", [404, 429])
    def test_falls_back_on_retired_or_quota(self, code):
        models = FakeModels([client_error(code), "digest"])
        assert summarize.generate("p", SimpleNamespace(models=models), ["m1", "m2"]) == "digest"
        assert models.calls == ["m1", "m2"]

    def test_raises_last_error_when_all_models_fail(self):
        models = FakeModels([client_error(429), client_error(404)])
        with pytest.raises(errors.ClientError) as e:
            summarize.generate("p", SimpleNamespace(models=models), ["m1", "m2"])
        assert e.value.code == 404

    def test_other_client_errors_are_not_retried(self):
        models = FakeModels([client_error(400), "digest"])
        with pytest.raises(errors.ClientError):
            summarize.generate("p", SimpleNamespace(models=models), ["m1", "m2"])
        assert models.calls == ["m1"]

    def test_empty_response_text_becomes_empty_string(self):
        models = FakeModels([None])
        assert summarize.generate("p", SimpleNamespace(models=models), ["m1"]) == ""
