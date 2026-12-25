"""RightsAtlas daily-drip publisher.

Backend research can fill data/pending/ with as many finished dossiers as we produce;
this gate moves the OLDEST ONE into data/films/ per day, so the public site grows
steadily (YouTube-schedule style) instead of dumping everything at once.

Run by the nightly CI *before* build.py; the moved file + state are committed so the
release persists. Idempotent within a day (won't release twice).

  python scripts/drip_publish.py          # release today's one (if any pending)
  python scripts/drip_publish.py --demo    # self-check in a sandbox
"""
import json
import shutil
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PENDING = ROOT / "data" / "pending"
FILMS = ROOT / "data" / "films"
STATE = ROOT / "data" / "drip_state.json"


def release_one(today: str, pending: Path, films: Path, state: Path, priority=()) -> str | None:
    """Move one pending dossier into films/, once per day: an in-season one (`priority` ids)
    first, else the oldest. Returns its id or None."""
    st = json.loads(state.read_text(encoding="utf-8")) if state.exists() else {}
    if st.get("last_release") == today:
        return None                                   # already dripped today
    prio = priority if isinstance(priority, dict) else {i: "0" for i in priority}
    pend = sorted(pending.glob("*.json"), key=lambda p: (prio.get(p.stem, "9999"), p.stat().st_mtime))
    if not pend:
        return None
    pick = pend[0]
    shutil.move(str(pick), str(films / pick.name))
    st["last_release"] = today
    st.setdefault("log", []).append({"date": today, "film": pick.stem})
    state.write_text(json.dumps(st, indent=2), encoding="utf-8")
    return pick.stem


# Owner 12-26 "yes": on Public Domain Day the whole new class goes live at once (search peak), then back to 1/day.
ONE_TIME = {"2027-01-01": 1931}


def release_class(today: str, pending: Path, films: Path, state: Path, one_time=ONE_TIME) -> list:
    """On a listed day, move every pending dossier of that year into films/, once. Returns the ids."""
    year = one_time.get(today)
    st = json.loads(state.read_text(encoding="utf-8")) if state.exists() else {}
    if not year or today in st.get("class_releases", {}):
        return []
    ids = []
    for p in sorted(pending.glob("*.json")):
        try:
            if json.loads(p.read_text(encoding="utf-8")).get("year") == year:
                shutil.move(str(p), str(films / p.name))
                ids.append(p.stem)
        except (ValueError, OSError):
            continue
    st.setdefault("class_releases", {})[today] = ids
    state.write_text(json.dumps(st, indent=2), encoding="utf-8")
    return ids


def main() -> int:
    PENDING.mkdir(parents=True, exist_ok=True)
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import seasons
    cls = release_class(date.today().isoformat(), PENDING, FILMS, STATE)
    if cls:
        print(f"drip: Public Domain Day class release, {len(cls)} films: {', '.join(cls)}")
    released = release_one(date.today().isoformat(), PENDING, FILMS, STATE, seasons.deadlines())
    n_left = len(list(PENDING.glob("*.json")))
    print(f"drip: released {released} -> data/films/ ({n_left} left)" if released
          else f"drip: nothing today (already dripped or pending empty; {n_left} pending)")
    return 0


def demo():
    import tempfile, time
    with tempfile.TemporaryDirectory() as d:
        d = Path(d); pend, films, state = d / "pending", d / "films", d / "s.json"
        pend.mkdir(); films.mkdir()
        (pend / "a-1920.json").write_text("{}"); time.sleep(0.02)
        (pend / "b-1921.json").write_text("{}")
        assert release_one("2026-07-19", pend, films, state) == "a-1920"   # oldest first
        assert (films / "a-1920.json").exists()
        assert release_one("2026-07-19", pend, films, state) is None       # 1/day gate
        assert release_one("2026-07-20", pend, films, state) == "b-1921"   # next day, next film
        (pend / "c-1922.json").write_text("{}"); time.sleep(0.02)
        (pend / "x-1925.json").write_text("{}")
        assert release_one("2026-07-21", pend, films, state, {"x-1925"}) == "x-1925"  # in season first
        (pend / "p-1931.json").write_text('{"year": 1931}')
        (pend / "q-1931.json").write_text('{"year": 1931}')
        assert release_class("2026-12-31", pend, films, state, {"2027-01-01": 1931}) == []      # not the day
        assert release_class("2027-01-01", pend, films, state, {"2027-01-01": 1931}) == ["p-1931", "q-1931"]
        assert (pend / "c-1922.json").exists()                                                  # other years wait
        assert release_class("2027-01-01", pend, films, state, {"2027-01-01": 1931}) == []      # once only
        print("OK drip demo: FIFO order + 1/day gate + one-time class release work")


if __name__ == "__main__":
    demo() if "--demo" in sys.argv else sys.exit(main())
