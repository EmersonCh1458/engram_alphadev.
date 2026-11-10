"""Evidence provenance: a lost episode makes its evidence *stronger*, not weaker.

An evidence row is only written after `store.add_evidence` proved two things:
the episode file existed and the stored quote was a literal substring of it.
If the session log is later lost by accident (disk cleanup, a deleted host
directory, a restored backup that missed `episodes/`), the quote can no longer
be re-read — but nothing about the memory becomes false. The row is now the
*only* surviving copy of what that session established.

So the system keeps it, counts it, and weights it above a live row:

    live = 1.0   re-readable today; can be re-corroborated at any time
    lost = 1.5   the stored quote is all that is left: irreplaceable

The weight is bookkeeping for review (`review_proposal` records live/lost
counts and the total weight) and is reported on recall cards. It does not
reorder recall: fetching evidence for every candidate would break the
one-query contract of `recall._attach_evidence`, and a memory is no less
recalled because its session log is gone.

`lost` is derived from the filesystem on every read instead of being frozen in
a column. If the episode comes back (a restored backup), the row is live again
with no migration and no stale flag.
"""

from __future__ import annotations

from typing import Any, Iterable

from .episode import EpisodeStore
from .model import EngramError

LIVE = "live"
LOST = "lost"
UNKNOWN = "unknown"

#: A live episode can always be re-read; a lost one cannot, so its row counts
#: for more when we ask "how strong is this memory's support".
WEIGHTS: dict[str, float] = {LIVE: 1.0, LOST: 1.5, UNKNOWN: 0.0}


def of(episodes: EpisodeStore, episode_id: str) -> str:
    """Classify one evidence row's episode as live, lost, or unknown.

    `unknown` means the id itself is malformed: that is corrupt data, not a
    lost session, and callers must not silently weigh it as history.
    """
    try:
        return LIVE if episodes.exists(episode_id) else LOST
    except EngramError:
        return UNKNOWN


def weight(episodes: EpisodeStore, episode_id: str) -> float:
    return WEIGHTS[of(episodes, episode_id)]


def classify(episodes: EpisodeStore, rows: Iterable[dict[str, Any]]) -> dict[str, Any]:
    """Per-row provenance plus the counts and total weight for one node.

    One filesystem check per row: callers that need both the detail (to mark a
    card) and the summary (to score or review) should use this instead of
    calling `summary` and `of` separately.
    """
    detail: list[dict[str, Any]] = []
    counts = {LIVE: 0, LOST: 0, UNKNOWN: 0}
    total = 0.0
    for row in rows:
        episode_id = str(row.get("episode_id", ""))
        state = of(episodes, episode_id)
        counts[state] += 1
        total += WEIGHTS[state]
        detail.append(
            {"episode_id": episode_id, "provenance": state, "weight": WEIGHTS[state]}
        )
    return {
        "rows": detail,
        "live": counts[LIVE],
        "lost": counts[LOST],
        "unknown": counts[UNKNOWN],
        "weight": round(total, 3),
    }


def summary(episodes: EpisodeStore, rows: Iterable[dict[str, Any]]) -> dict[str, Any]:
    """Provenance counts and total weight for one node's evidence rows."""
    data = classify(episodes, rows)
    data.pop("rows")
    return data
