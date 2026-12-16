"""Read-only search of fixed evidence in one recorded schedule occurrence."""

import math
import re
import unicodedata
from collections import Counter
from datetime import datetime

from .receipts import job_reference
from .schedules import iso

MAX_EVENTS = 32
MAX_RESULT_ID = 2**53 - 1
MAX_CANDIDATES = 5
MAX_RESULTS = 3
REQUEST_SUFFIX = "/passages"
# Both the searchable material and returned text are static. Aliases support
# common French queries even when the visible application labels are English.
DECISIONS = {
    "enqueued": (
        "Run created",
        "The scheduler created a run for this occurrence. This does not mean it started or succeeded.",
        "queued queue dispatch lancement planificateur mise file attente execution creee",
    ),
    "worker_busy": (
        "Skipped: worker busy",
        "The scheduler skipped this occurrence because the single worker was already occupied.",
        "busy occupied travailleur planificateur occupe indisponible execution simultanee ignore saute",
    ),
    "maintenance_window": (
        "Skipped: maintenance window",
        "The scheduled instant fell inside this schedule's maintenance window.",
        "maintenance fenetre exclusion pause blackout ignore saute",
    ),
    "before_scheduler_start": (
        "Skipped: before scheduler start",
        "The scheduled instant preceded the start of this scheduler process.",
        "before startup avant demarrage arret planificateur ignore saute",
    ),
    "past_dispatch_window": (
        "Skipped: past dispatch window",
        "The scheduler checked this occurrence after the allowed dispatch window.",
        "late delayed retard delai hors fenetre planificateur ignore saute",
    ),
}
EVENTS = {
    "queued": (
        "Run queued",
        "The run was added to the local execution queue.",
        "queued queue file attente lancement execution",
    ),
    "started": (
        "Run started",
        "The local worker recorded the start of this run.",
        "started start worker demarrage demarre lance execution",
    ),
    "succeeded": (
        "Run succeeded",
        "The worker recorded a successful finish.",
        "succeeded success reussi reussie succes termine terminee execution",
    ),
    "failed": (
        "Run failed",
        "Target recorded this run as failed. This event does not identify the cause.",
        "failed failure error erreur echoue echec execution",
    ),
    "timed_out": (
        "Run timed out",
        "Target recorded that the run exceeded its time limit.",
        "timed out timeout deadline delai expiration execution",
    ),
    "cancellation_requested": (
        "Cancellation requested",
        "Target recorded a request to cancel this run, not its final state.",
        "cancel cancellation annulation annuler demande execution",
    ),
    "cancelled": (
        "Run cancelled",
        "Target recorded that this run was cancelled.",
        "cancelled canceled annule annulee annulation execution",
    ),
    "interrupted": (
        "Run interrupted",
        "Recovery recorded that Target stopped before this run finished.",
        "interrupted interruption restart recovery interrompu redemarrage reprise arret execution",
    ),
}
STOP_WORDS = frozenset(
    "a an and as at ce cet cette d dans de des du en et il l la le les of on or ou "
    "par pour que qui s the this to un une was why pourquoi".split()
)


def schedule_id_for(path):
    match = re.fullmatch(
        r"/api/schedules/(schedule-[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12})/passages",
        path,
    )
    return match.group(1) if match else None


def normalize_query(value):
    if not isinstance(value, str) or not 2 <= len(value.strip()) <= 160:
        raise ValueError("Enter a search of 2 to 160 characters")
    if any(unicodedata.category(char).startswith("C") for char in value):
        raise ValueError("Search must be a single line of text")
    return value.strip()


def parse_request(payload):
    if not isinstance(payload, dict) or set(payload) not in (
        {"scheduled_for", "query"},
        {"scheduled_for", "query", "keyword_only"},
    ):
        raise ValueError("Expected the selected occurrence time and a search query")
    if "keyword_only" in payload and payload["keyword_only"] is not True:
        raise ValueError("keyword_only must be true when provided")
    due = payload["scheduled_for"]
    if not isinstance(due, str) or len(due) != 25:
        raise ValueError("Use the recorded UTC occurrence time")
    try:
        instant = int(datetime.fromisoformat(due).timestamp())
        if iso(instant) != due:
            raise ValueError
    except (ValueError, OverflowError, OSError):
        raise ValueError("Use the recorded UTC occurrence time") from None
    return (
        instant,
        normalize_query(payload["query"]),
        payload.get("keyword_only", False),
    )


def _source(kind, item, job_id=None, event_id=None):
    title, text, aliases = item
    return (
        {
            "kind": kind,
            "title": title,
            "text": text,
            "job_id": job_id,
            "event_id": event_id,
        },
        aliases,
    )


def _read_sources(store, schedule_id, instant):
    with store.connect() as db:
        db.execute("BEGIN")
        occurrence = db.execute(
            """SELECT journal.decision, job.id AS linked_job_id
               FROM schedule_journal AS journal
               JOIN schedules AS schedule ON schedule.id = journal.schedule_id
               LEFT JOIN jobs AS job
                 ON journal.decision = 'enqueued' AND job.id = journal.job_id
               WHERE journal.schedule_id = ? AND journal.scheduled_for = ?""",
            (schedule_id, instant),
        ).fetchone()
        if occurrence is None:
            raise KeyError(schedule_id)
        sources = []
        decision = DECISIONS.get(occurrence["decision"])
        if decision is not None:
            sources.append(_source("decision", decision))
        job_id = job_reference(occurrence["linked_job_id"])
        if job_id is not None:
            event_slots = ",".join("?" for _ in EVENTS)
            for row in db.execute(
                f"""SELECT id, event FROM job_events
                    WHERE job_id = ? AND event IN ({event_slots})
                    ORDER BY id DESC LIMIT ?""",
                (job_id, *EVENTS, MAX_EVENTS),
            ):
                if 1 <= row["id"] <= MAX_RESULT_ID:
                    sources.append(
                        _source("run_event", EVENTS[row["event"]], job_id, row["id"])
                    )
        return sources


def _terms(text):
    folded = "".join(
        char
        for char in unicodedata.normalize("NFKD", text).casefold()
        if not unicodedata.category(char).startswith("M")
    )
    return re.findall(r"[^\W_]+", folded)


def _lexical_candidates(query, sources):
    terms = sorted(set(_terms(query)) - STOP_WORDS)
    if not terms or not sources:
        return []
    docs = [
        Counter(_terms(f"{item['title']} {item['text']} {aliases}"))
        for item, aliases in sources
    ]
    dfs = Counter(token for doc in docs for token in doc)
    avg = sum(doc.total() for doc in docs) / len(docs)
    weighted = []
    for (item, _), doc in zip(sources, docs, strict=True):
        norm = 1.2 * (0.25 + 0.75 * doc.total() / avg)
        score = sum(
            math.log1p((len(docs) - dfs[token] + 0.5) / (dfs[token] + 0.5))
            * doc[token]
            * 2.2
            / (doc[token] + norm)
            for token in terms
            if doc[token]
        )
        if score > 0:
            weighted.append((score, item))
    weighted.sort(key=lambda result: -result[0])
    return [item for _, item in weighted[:MAX_CANDIDATES]]


def search(store, schedule_id, payload, ranker=None):
    instant, query, keyword_only = parse_request(payload)
    candidates = _lexical_candidates(query, _read_sources(store, schedule_id, instant))
    mode = "lexical"
    if not keyword_only and ranker is not None and len(candidates) > 1:
        scores = ranker.score(
            query, [f"{item['title']}. {item['text']}" for item in candidates]
        )
        if scores is None:
            mode = "lexical_fallback"
        else:
            mode = "reranked"
            candidates = [
                candidate
                for _, candidate in sorted(
                    zip(scores, candidates, strict=True), key=lambda pair: -pair[0]
                )
            ]
    return {"mode": mode, "passages": candidates[:MAX_RESULTS]}
