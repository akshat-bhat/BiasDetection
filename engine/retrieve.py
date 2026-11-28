"""Retrieval (SPEC §2.2): search Wikipedia and Semantic Scholar, split the results into passages,
and keep the 12 passages that match the claim best (BM25). No model is called here.

    fetcher = Fetcher(settings.data_dir / "cache", settings.s2_api_key)
    passages, log = retrieve(["coffee blood pressure"], fetcher)
    top = bm25_top("Coffee raises blood pressure.", passages)

Every HTTP response is cached in data/cache/, keyed by the full URL, so evals are cheap and
reproducible: the same query returns the same passages. A cached passage keeps the date it was
first fetched in `retrieved_at`.

Rate limits (both APIs answer HTTP 429 when they are exceeded; we wait as long as the server's
Retry-After header says, for all threads at once):
- Semantic Scholar allows 1 request per second with a key. At 1.2 s apart it still refused about
  1 request in 9 (25 Nov run), and it sends no Retry-After, so S2 requests are spaced 1.5 s apart
  and retried after 2, 4, 8, 16 s.
- Wikipedia (rules new in 2026) allows 200 requests a minute and 3 at a time if the User-Agent
  contains contact details, but only 10 a minute without them. The contact (an email address or a
  URL) is the owner's choice and comes from WIKIPEDIA_CONTACT in .env; it is never hardcoded.
  Without it, retrieval still works but is slow (about 6 s per Wikipedia request).
"""

import hashlib
import json
import random
import re
import threading
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote, urlencode

import requests
from rank_bm25 import BM25Okapi

from engine.schemas import Passage

WIKI_API = "https://en.wikipedia.org/w/api.php"
S2_SEARCH = "https://api.semanticscholar.org/graph/v1/paper/search"
# Identifies the project to the APIs, as Wikipedia asks. Contact details are added only if the
# owner sets WIKIPEDIA_CONTACT.
USER_AGENT = "TransparentAnswerEngineBot/0.1 ({contact}) python-requests/" + requests.__version__

PAGES_PER_QUERY = 3          # Wikipedia articles per query
PAPERS_PER_QUERY = 3         # Semantic Scholar papers per query
PASSAGE_WORDS = 150          # target passage length
BM25_KEEP = 12               # passages passed on to the relevance step
MAX_PER_ARTICLE = 4          # so one long article can't fill all 12 places
MAX_LEADS = 4                # places kept for the opening passage of an article (D37)
MAX_ATTEMPTS = 5
TIMEOUT_S = 30

# Article sections that are lists of links or citations, not content.
SKIP_SECTIONS = {"see also", "references", "external links", "further reading", "notes",
                 "bibliography", "sources", "citations", "footnotes", "works cited"}

S2_INTERVAL_S = 1.5
WIKI_INTERVAL_S = {True: 60 / 180, False: 60 / 9}     # with / without contact (limit 200 / 10)
WIKI_CONCURRENT = 3
MAX_RETRY_AFTER_S = 60       # never wait longer than this for one retry


class RetrievalError(RuntimeError):
    """A source could not be reached after all retries."""


class Pacer:
    """Spaces requests to one API at least `interval` seconds apart, across all threads, and makes
    every thread wait after the server has asked us to back off."""

    def __init__(self):
        self._lock = threading.Lock()
        self._next_allowed = 0.0

    def wait_turn(self, interval: float, sleep) -> None:
        with self._lock:
            wait = self._next_allowed - time.monotonic()
            if wait > 0:
                sleep(wait)
            self._next_allowed = time.monotonic() + interval

    def back_off(self, seconds: float) -> None:
        with self._lock:
            self._next_allowed = max(self._next_allowed, time.monotonic() + seconds)


# One pacer per API, shared by every Fetcher in the process (the app serves several users).
_s2_pacer, _wiki_pacer = Pacer(), Pacer()
_wiki_slots = threading.BoundedSemaphore(WIKI_CONCURRENT)
# One lock per URL, so two claims that need the same article fetch it once, not twice.
_url_locks: dict[str, threading.Lock] = {}
_url_locks_guard = threading.Lock()


# --- HTTP with a disk cache ---------------------------------------------------------------------

class Fetcher:
    """GETs JSON from the two APIs, with a disk cache, rate limiting and retries.

    get / sleep are only replaced by tests.
    """

    def __init__(self, cache_dir: Path, s2_api_key: str = "", wikipedia_contact: str = "",
                 get=requests.get, sleep=time.sleep):
        self.cache_dir = cache_dir
        self.s2_api_key = s2_api_key
        self.has_contact = bool(wikipedia_contact.strip())
        # The owner's contact goes to Wikipedia only; Semantic Scholar identifies us by the key.
        self.user_agent = USER_AGENT.format(
            contact=wikipedia_contact.strip() or "research prototype")
        self.s2_user_agent = USER_AGENT.format(contact="research prototype")
        self._get = get
        self._sleep = sleep

    def get_json(self, url: str, params: dict) -> tuple[dict, str, bool]:
        """Return (data, fetched_at, from_cache)."""
        full_url = f"{url}?{urlencode(sorted(params.items()))}"
        key = hashlib.sha256(full_url.encode()).hexdigest()
        cache_file = self.cache_dir / f"{key}.json"
        with _url_locks_guard:
            url_lock = _url_locks.setdefault(key, threading.Lock())
        with url_lock:
            if cache_file.exists():
                cached = json.loads(cache_file.read_text(encoding="utf-8"))
                return cached["data"], cached["fetched_at"], True
            data = self._fetch(url, params)
            fetched_at = datetime.now(timezone.utc).isoformat()
            self.cache_dir.mkdir(parents=True, exist_ok=True)
            # The key is never part of the URL (it goes in a header), so nothing secret is cached.
            cache_file.write_text(json.dumps({"url": full_url, "fetched_at": fetched_at,
                                              "data": data}, ensure_ascii=False), encoding="utf-8")
            return data, fetched_at, False

    def _fetch(self, url: str, params: dict) -> dict:
        is_s2 = url.startswith("https://api.semanticscholar.org")
        headers = {"User-Agent": self.s2_user_agent if is_s2 else self.user_agent}
        if is_s2 and self.s2_api_key:
            headers["x-api-key"] = self.s2_api_key
        pacer = _s2_pacer if is_s2 else _wiki_pacer
        interval = S2_INTERVAL_S if is_s2 else WIKI_INTERVAL_S[self.has_contact]
        last_problem = ""
        for attempt in range(1, MAX_ATTEMPTS + 1):
            retry_after = None
            try:
                pacer.wait_turn(interval, self._sleep)
                if is_s2:
                    response = self._get(url, params=params, headers=headers, timeout=TIMEOUT_S)
                else:
                    with _wiki_slots:
                        response = self._get(url, params=params, headers=headers,
                                             timeout=TIMEOUT_S)
                if response.status_code == 200:
                    return response.json()
                last_problem = f"HTTP {response.status_code}"
                if response.status_code != 429 and response.status_code < 500:
                    break                                   # a client error won't fix itself
                retry_after = _seconds(getattr(response, "headers", {}).get("Retry-After"))
            except requests.RequestException as e:
                last_problem = f"{type(e).__name__}: {e}"
            if attempt < MAX_ATTEMPTS:
                # The server's Retry-After if it gave one, otherwise exponential backoff plus
                # jitter: 1, 2, 4, 8 s for Wikipedia, 2, 4, 8, 16 s for Semantic Scholar.
                base = 2 if is_s2 else 1
                delay = retry_after if retry_after is not None else base * 2 ** (attempt - 1) + random.random()
                pacer.back_off(min(delay, MAX_RETRY_AFTER_S))
        raise RetrievalError(f"{url} failed: {last_problem}")


def _seconds(value) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


# --- Splitting text into passages ---------------------------------------------------------------

_SENTENCE_END = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9\"'(])")
_HEADING = re.compile(r"(=+)\s*(.*?)\s*\1")


def normalize_space(text: str) -> str:
    return " ".join(text.split())


def chunk(text: str, size: int = PASSAGE_WORDS) -> list[str]:
    """Group whole sentences into passages of at most about `size` words.

    Sentences are never cut, so a quote taken from one sentence is always inside one passage.
    A single sentence longer than `size` becomes a passage of its own.
    """
    passages, current, n_words = [], [], 0
    for sentence in _SENTENCE_END.split(normalize_space(text)):
        words = len(sentence.split())
        if current and n_words + words > size:
            passages.append(" ".join(current))
            current, n_words = [], 0
        current.append(sentence)
        n_words += words
    if current:
        passages.append(" ".join(current))
    return passages


def split_article(extract: str) -> list[str]:
    """Split a plain-text Wikipedia article into passages. Passages never span two sections, and
    sections like "References" are skipped."""
    passages: list[str] = []
    section: list[str] = []
    skipping = False
    for line in extract.splitlines():
        line = line.strip()
        heading = _HEADING.fullmatch(line)
        if heading:
            passages += chunk(" ".join(section))
            section = []
            skipping = heading.group(2).lower() in SKIP_SECTIONS
        elif line and not skipping:
            section.append(line)
    passages += chunk(" ".join(section))
    return [p for p in passages if p]


def _passage_id(source: str, url: str, index: int) -> str:
    prefix = "wp" if source == "wikipedia" else "s2"
    return f"{prefix}-{hashlib.sha1(f'{url}#{index}'.encode()).hexdigest()[:8]}"


# --- The two sources ----------------------------------------------------------------------------

def search_wikipedia(query: str, fetcher: Fetcher) -> tuple[list[Passage], list[dict]]:
    """Search, then fetch the plain text of the top articles and split them into passages."""
    log = []
    data, _, cached = fetcher.get_json(WIKI_API, {
        "action": "query", "list": "search", "srsearch": query, "srlimit": PAGES_PER_QUERY,
        "format": "json", "formatversion": 2})
    titles = [hit["title"] for hit in data.get("query", {}).get("search", [])]
    log.append({"source": "wikipedia", "query": query, "results": titles, "cached": cached})

    passages = []
    for title in titles:
        # Full article text only comes one page per request.
        data, fetched_at, cached = fetcher.get_json(WIKI_API, {
            "action": "query", "prop": "extracts", "explaintext": 1, "exsectionformat": "wiki",
            "titles": title, "redirects": 1, "format": "json", "formatversion": 2})
        pages = data.get("query", {}).get("pages", [])
        if not pages or "extract" not in pages[0]:
            log.append({"source": "wikipedia", "page": title, "passages": 0, "cached": cached})
            continue
        page_title = pages[0]["title"]
        url = "https://en.wikipedia.org/wiki/" + quote(page_title.replace(" ", "_"))
        texts = split_article(pages[0]["extract"])
        passages += [Passage(id=_passage_id("wikipedia", url, i), source="wikipedia",
                             title=page_title, url=url, text=text, retrieved_at=fetched_at,
                             is_lead=i == 0)
                     for i, text in enumerate(texts)]
        log.append({"source": "wikipedia", "page": page_title, "passages": len(texts),
                    "cached": cached})
    return passages, log


def search_semantic_scholar(query: str, fetcher: Fetcher) -> tuple[list[Passage], list[dict]]:
    """Search papers; each abstract is one passage. Papers without an abstract are skipped."""
    data, fetched_at, cached = fetcher.get_json(S2_SEARCH, {
        "query": query, "limit": PAPERS_PER_QUERY,
        "fields": "title,abstract,year,url,citationCount"})
    passages = []
    for paper in data.get("data") or []:
        abstract = normalize_space(paper.get("abstract") or "")
        if not abstract:
            continue
        url = paper.get("url") or f"https://www.semanticscholar.org/paper/{paper['paperId']}"
        passages.append(Passage(id=_passage_id("semantic_scholar", url, 0),
                                source="semantic_scholar", title=paper.get("title") or "",
                                url=url, text=abstract, retrieved_at=fetched_at,
                                year=paper.get("year"), citation_count=paper.get("citationCount")))
    log = [{"source": "semantic_scholar", "query": query, "results": [p.title for p in passages],
            "without_abstract": len(data.get("data") or []) - len(passages), "cached": cached}]
    return passages, log


def retrieve(queries: list[str], fetcher: Fetcher) -> tuple[list[Passage], list[dict]]:
    """All passages for a claim's queries from both sources, without duplicates.

    Returns (passages, log). A source that fails is recorded in the log and skipped, so one
    unreachable API doesn't stop the answer.
    """
    jobs = [(search, query) for query in queries
            for search in (search_wikipedia, search_semantic_scholar)]

    def run(job):
        search, query = job
        try:
            return search(query, fetcher)
        except RetrievalError as e:
            source = "wikipedia" if search is search_wikipedia else "semantic_scholar"
            return [], [{"source": source, "query": query, "error": str(e)}]

    with ThreadPoolExecutor(max_workers=len(jobs) or 1) as pool:
        results = list(pool.map(run, jobs))

    passages: dict[str, Passage] = {}            # by id: the same article found twice counts once
    log: list[dict] = []
    for found, entries in results:
        for p in found:
            passages.setdefault(p.id, p)
        log += entries
    return list(passages.values()), log


# --- BM25 prefilter -----------------------------------------------------------------------------

_STOPWORDS = set("""a an and are as at be been but by can could did do does for from had has have
how if in into is it its may might more most no not of on or should so than that the their them
then there these they this those to was were what when where which who why will with would""".split())


def tokenize(text: str) -> list[str]:
    return [w for w in re.findall(r"[a-z0-9]+", text.lower()) if w not in _STOPWORDS]


def bm25_top(claim_text: str, passages: list[Passage], keep: int = BM25_KEEP,
             per_article: int = MAX_PER_ARTICLE, max_leads: int = MAX_LEADS) -> list[Passage]:
    """Rank passages against the claim with BM25 and return the best `keep`, scores filled in.

    Two rules on top of the ranking:
    - The opening passages of up to `max_leads` articles always get a place (the best-scoring
      ones). An article's opening summarises its key facts (where, when, who), but it rarely
      shares words with a false claim: for "The Eiffel Tower is located in Berlin", the opening
      that says Paris scored below replica pages that mention Berlin (D37).
    - At most `per_article` passages come from the same article or paper: in the first run, a
      list of air accidents filled 10 of 12 places for "Flying is more dangerous than driving".
    The result is in BM25 order.
    """
    passages = [p for p in passages if tokenize(p.text)]
    if not passages:
        return []
    scores = BM25Okapi([tokenize(p.text) for p in passages]).get_scores(tokenize(claim_text))
    for passage, score in zip(passages, scores):
        passage.bm25_score = round(float(score), 4)
    ranked = sorted(passages, key=lambda p: p.bm25_score, reverse=True)

    top = [p for p in ranked if p.is_lead][:max_leads]
    per_url = Counter(p.url for p in top)
    for passage in ranked:
        if len(top) == keep:
            break
        if passage not in top and per_url[passage.url] < per_article:
            top.append(passage)
            per_url[passage.url] += 1
    return sorted(top, key=lambda p: p.bm25_score, reverse=True)
