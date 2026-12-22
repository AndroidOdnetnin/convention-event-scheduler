# Convention Event Scheduler

I started this in T-SQL for Origins Game Fair. By the time I was planning for Midwinter Gaming Convention, I was trying to work out how long it would take to compare every possible schedule. That was a good reason to learn a different approach.

I wrote this [Python command-line planner](con_planner.py) to help me decide which events to register for. Once registration opened, I marked the events I actually got into and ran it again to see what I could still fit around them.

[Back to the comparison](../README.md) · [Browser prototype](../browser/README.md)

## Try a four-event schedule

The [sample catalog](examples/events.csv) has two shorter games worth 5 points apiece and a longer game worth 8. I also have a seat in [an evening game](examples/registered.txt). The question is whether I have enough time to get from one table to the next.

From the `cli` directory, with Python 3.12 in a virtual environment, run

```sh
python -m pip install -r ../requirements.txt
python con_planner.py examples/events.csv --priority-column Weight --min-gap 15 --registered-file examples/registered.txt -o optimal_schedule.csv
```

Change `--min-gap 15` to `--min-gap 16` and run the second command again. That extra minute changes the morning schedule.

| Time between games | Morning games | Evening game |
| --- | --- | --- |
| 15 minutes | Clockwork Harbor (101) and Market at Dawn (103) | Evening Games (104) |
| 16 minutes | Mapmakers (102) | Evening Games (104) |

Look for `Selected` in `optimal_schedule.csv`. The examples use fictional events. The script runs locally and leaves registration up to you.

## What I had to learn

I researched weighted interval scheduling, dynamic programming and binary search for this project. For each event, I have two choices. I can skip it and keep the best score so far, or I can add its points to the best schedule that leaves room for it. Sorting by end time lets me use binary search to find the last compatible event.

The [scheduling function](con_planner.py#L615-L660) works on the candidates passed to it for a day. The script narrows down repeated events first and gives existing registrations extra weight. A high weight doesn't guarantee a spot, so I check the result against my actual registrations.

The [tests](tests/test_schedule.py) compare the scheduling function with an exhaustive search on small schedules. To run them, use

```sh
python -m unittest discover -s tests
```

[Earlier versions](history) show how the script grew as I learned Python.
