import os
import sys
from datetime import timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from learngraph.data import Store, today


def seed(store):
    semester = store.save("semesters", {"name": "Packaging test"})
    course = store.save_space({
        "name": "Packaging course", "semester_id": semester, "kind": "course", "color": "#6F4E37",
    })
    day = today()
    store.save_item({
        "space_id": course, "kind": "task", "title": "Persisted task", "status": "planned",
        "starts": day.isoformat(), "due": f"{day}T23:59",
    }, repeat_end=(day + timedelta(weeks=2)).isoformat())


if __name__ == "__main__":
    data = Path(os.environ["LEARNGRAPH_DATA_DIR"]).resolve()
    if not data.is_relative_to(ROOT / "work") or not data.name.startswith("패키지검증-"):
        raise SystemExit("Use the isolated data directory created by verify-exe.ps1.")
    store = Store()
    try:
        seed(store)
    finally:
        store.close()

