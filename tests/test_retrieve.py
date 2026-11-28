"""Tests for retrieval: splitting, caching, retries, the two sources, BM25. No network."""

import pytest

from engine import retrieve as r
from engine.retrieve import (Fetcher, RetrievalError, bm25_top, chunk, retrieve,
                             search_semantic_scholar, search_wikipedia, split_article)
from engine.schemas import Passage
from tests.conftest import FakeHTTP


def no_sleep(seconds):
    pass


def fetcher(tmp_path, http, key=""):
    return Fetcher(tmp_path / "cache", key, get=http, sleep=no_sleep)


# --- splitting ----------------------------------------------------------------------------------

def test_chunk_keeps_sentences_whole_and_respects_the_size():
    text = " ".join(f"Sentence number {i} has six words." for i in range(10))
    passages = chunk(text, size=20)
    assert all(len(p.split()) <= 20 for p in passages)
    assert " ".join(passages) == text                       # nothing lost, nothing cut
    assert all(p.endswith(".") for p in passages)


def test_a_long_sentence_becomes_its_own_passage():
    long = "Word " + " ".join(["word"] * 29) + "."
    assert chunk(f"Short one. {long} Short two.", size=10) == ["Short one.", long, "Short two."]


def test_split_article_skips_reference_sections_and_never_crosses_a_heading():
    passages = split_article(FakeHTTP().articles["Coffee"])
    assert passages == [
        "Coffee is a beverage brewed from roasted coffee beans. It is one of the most popular "
        "drinks in the world.",
        "Caffeine raises blood pressure for a few hours after drinking. Habitual drinkers develop "
        "a partial tolerance to this effect."]


# --- fetching -----------------------------------------------------------------------------------

def test_responses_are_cached_and_the_key_is_sent_but_never_stored(tmp_path):
    http = FakeHTTP()
    f = fetcher(tmp_path, http, key="secret-key")
    first, _, cached_first = f.get_json(r.S2_SEARCH, {"query": "coffee"})
    second, _, cached_second = f.get_json(r.S2_SEARCH, {"query": "coffee"})
    assert first == second and not cached_first and cached_second
    assert len(http.calls) == 1
    assert http.calls[0]["headers"]["x-api-key"] == "secret-key"
    assert "TransparentAnswerEngine" in http.calls[0]["headers"]["User-Agent"]
    stored = "".join(p.read_text(encoding="utf-8") for p in (tmp_path / "cache").iterdir())
    assert "secret-key" not in stored


def test_wikipedia_requests_get_no_key(tmp_path):
    http = FakeHTTP()
    fetcher(tmp_path, http, key="secret-key").get_json(r.WIKI_API, {"action": "query"})
    assert "x-api-key" not in http.calls[0]["headers"]


def test_rate_limits_and_server_errors_are_retried(tmp_path):
    http = FakeHTTP(status=[429, 503, 200])
    data, _, _ = fetcher(tmp_path, http).get_json(r.S2_SEARCH, {"query": "coffee"})
    assert len(http.calls) == 3 and data["data"]


def test_the_servers_retry_after_is_obeyed(tmp_path):
    sleeps = []
    http = FakeHTTP(status=[429, 200], retry_after="30")
    Fetcher(tmp_path / "cache", get=http, sleep=sleeps.append).get_json(r.WIKI_API, {"q": 1})
    assert len(http.calls) == 2 and max(sleeps) > 29         # waited ~30 s before the retry


def test_wikipedia_contact_goes_in_the_user_agent_and_sets_the_pace(tmp_path):
    with_contact = Fetcher(tmp_path, wikipedia_contact="https://example.org/project")
    without = Fetcher(tmp_path)
    assert "(https://example.org/project)" in with_contact.user_agent
    assert "example.org" not in with_contact.s2_user_agent      # the contact goes to Wikipedia only
    assert with_contact.has_contact and not without.has_contact
    assert "@" not in without.user_agent and "http" not in without.user_agent
    sleeps = []
    slow = Fetcher(tmp_path / "cache", get=FakeHTTP(), sleep=sleeps.append)
    slow.get_json(r.WIKI_API, {"q": 1})
    slow.get_json(r.WIKI_API, {"q": 2})
    assert max(sleeps) > 6          # 10 requests a minute without contact: ~6.7 s apart


def test_client_errors_are_not_retried(tmp_path):
    http = FakeHTTP(status=404)
    with pytest.raises(RetrievalError, match="HTTP 404"):
        fetcher(tmp_path, http).get_json(r.WIKI_API, {"action": "query"})
    assert len(http.calls) == 1


def test_a_persistent_rate_limit_gives_up_and_nothing_is_cached(tmp_path):
    http = FakeHTTP(status=429)
    with pytest.raises(RetrievalError, match="HTTP 429"):
        fetcher(tmp_path, http).get_json(r.S2_SEARCH, {"query": "coffee"})
    assert len(http.calls) == r.MAX_ATTEMPTS
    assert not (tmp_path / "cache").exists()


# --- the two sources ----------------------------------------------------------------------------

def test_wikipedia_search_turns_articles_into_passages(tmp_path):
    passages, log = search_wikipedia("coffee", fetcher(tmp_path, FakeHTTP()))
    assert [p.source for p in passages] == ["wikipedia", "wikipedia"]
    assert passages[0].url == "https://en.wikipedia.org/wiki/Coffee"
    assert passages[0].id != passages[1].id and passages[0].id.startswith("wp-")
    assert log[0]["results"] == ["Coffee"] and log[1]["passages"] == 2


def test_semantic_scholar_skips_papers_without_an_abstract(tmp_path):
    passages, log = search_semantic_scholar("caffeine", fetcher(tmp_path, FakeHTTP()))
    assert len(passages) == 1 and passages[0].id.startswith("s2-")
    assert passages[0].year == 2019 and passages[0].citation_count == 42
    assert log[0]["without_abstract"] == 1


def test_retrieve_removes_duplicates_and_survives_a_failing_source(tmp_path):
    passages, _ = retrieve(["coffee", "coffee health"], fetcher(tmp_path, FakeHTTP()))
    assert len(passages) == len({p.id for p in passages}) == 3   # same article and paper twice

    passages, log = retrieve(["coffee"], fetcher(tmp_path / "other", FakeHTTP(status=500)))
    assert passages == [] and len(log) == 2 and all("error" in entry for entry in log)


# --- BM25 ---------------------------------------------------------------------------------------

def passage(i, text):
    return Passage(id=f"p{i}", source="wikipedia", title="t", url="u", text=text,
                   retrieved_at="2026-11-25T00:00:00Z")


def test_bm25_puts_the_matching_passage_first_and_keeps_k():
    passages = [passage(1, "Tea is grown in India and China."),
                passage(2, "Caffeine raises blood pressure for a few hours."),
                passage(3, "The history of the coffee house in Vienna."),
                passage(4, "Bananas are rich in potassium.")]
    top = bm25_top("Caffeine raises blood pressure.", passages, keep=2)
    assert top[0].id == "p2" and len(top) == 2
    assert top[0].bm25_score > top[1].bm25_score


def test_one_article_cannot_fill_every_place():
    long_article = [Passage(id=f"a{i}", source="wikipedia", title="List", url="list",
                            text=f"Caffeine blood pressure entry {i}.",
                            retrieved_at="2026-11-25T00:00:00Z") for i in range(10)]
    other = passage(99, "Caffeine raises blood pressure a little.")
    top = bm25_top("Caffeine raises blood pressure.", long_article + [other], keep=12, per_article=4)
    assert sum(1 for p in top if p.url == "list") == 4 and other in top


def test_bm25_with_nothing_to_rank_returns_nothing():
    assert bm25_top("anything", []) == []
    assert bm25_top("anything", [passage(1, "the of and")]) == []   # only stopwords


def test_an_article_opening_gets_a_place_even_when_it_shares_no_words_with_the_claim():
    lead = Passage(id="lead", source="wikipedia", title="Eiffel Tower", url="eiffel",
                   text="The Eiffel Tower is a wrought-iron lattice tower in Paris, France.",
                   retrieved_at="2026-11-28T00:00:00Z", is_lead=True)
    noise = [Passage(id=f"n{i}", source="wikipedia", title="Replicas", url=f"replica-{i}",
                     text=f"A replica of the Eiffel Tower stands in Berlin, number {i}.",
                     retrieved_at="2026-11-28T00:00:00Z") for i in range(20)]
    top = bm25_top("The Eiffel Tower is located in Berlin.", noise + [lead], keep=12)
    assert lead in top and len(top) == 12
    assert [p.bm25_score for p in top] == sorted((p.bm25_score for p in top), reverse=True)
