# Browser prototype

I wanted to change one part of a schedule and see what else had to move. This prototype keeps the event catalog, the sessions I'm considering and the ones I've registered for in the same local plan.

[Back to the comparison](../README.md) · [Original Python scheduler](../cli/README.md)

## Explore the sample

Run `python browser/demo.py` from the repository root after installing [the requirements](../requirements.txt). If you prefer to open the address yourself, add `--no-browser`. The terminal prints the local address.

- Change **Between Sessions** to 16 and press Enter. Mapmakers takes the place of two shorter Saturday games. **Undo** restores both.
- Open **Event Catalog** and look for the two sessions of Mapmakers. The afternoon session conflicts with the confirmed seat in Evening Games.
- Choose **Show all controls** to explore preferences, meals, waitlists and schedule alternatives. The demo uses a temporary database. Restart it to return to the original example.

## Use a separate saved plan

From the repository root, run `python browser/app.py`. It starts a server at [127.0.0.1:55810](http://127.0.0.1:55810) and saves plans in `ConventionEventScheduler` inside your local application data folder or home directory. Use `--data-dir` to specify a separate private folder outside the repository.

**Import CSV** reads a local Tabletop.Events export. The [sample catalog](demo-events.csv) shows the column names. **Import From Tabletop.Events** makes a network request to retrieve a public catalog. Availability reflects the last import. Confirm seats and register with the convention separately.

The planner uses Central time and groups sessions before 4 a.m. with the previous convention day. A search can stop before finding the best possible schedule.

## Follow a change through the code

- [The event catalog and controls](index.html) send edits to the [local Python server](app.py).
- [LiveSession](live.py) applies a change, recalculates the schedule and keeps the state needed for Undo.
- [The scheduler](scheduler.py) considers registrations, time between events and preferences. [The improvement search](improvement.py) explores alternatives.
- [The demo tests](test_demo.py) check the starting plan and the effect of adding a minute.

From the `browser` directory, run `python -m unittest discover` for the Python tests. The JavaScript checks use Node.js and can be run individually, for example `node test_registration_queue.js`.
