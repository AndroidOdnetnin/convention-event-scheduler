"""Run a fictional plan in a temporary directory, separate from saved plans."""
import argparse
from pathlib import Path
from tempfile import TemporaryDirectory

from app import Store, serve


def build_demo(directory: Path) -> Store:
    database = directory / "demo.db"
    if database.exists():
        raise FileExistsError(database)
    store = Store(database)
    catalog = Path(__file__).with_name("demo-events.csv")
    store.import_csv(catalog.read_text(encoding="utf-8"))
    store.register("104", True)
    # A preference breaks ties when the morning games no longer both fit.
    groups = {e["id"]: e["group_id"] for e in store.state()["events"]}
    store.set_preference("activities", groups["102"], "prefer")
    store.generate_schedule(15, True)
    return store


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--no-browser", action="store_true")
    parser.add_argument("--port", type=int, default=0, help="Default: use a free local port")
    args = parser.parse_args()
    with TemporaryDirectory(prefix="convention-demo-") as folder:
        print("Sample plan only. Changes disappear when the server stops.", flush=True)
        serve(build_demo(Path(folder)), args.port, not args.no_browser)


if __name__ == "__main__":
    main()
