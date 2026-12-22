# Convention Event Scheduler

I can spend a lot of time figuring out what to play at a gaming convention. Then registration opens, one game fills up, and I get to do it all over again.

I wrote the [original Python scheduler](cli) myself to help me plan for Midwinter Gaming Convention. Later, I used AI to build a [browser prototype](browser) so I could try a change, see what I'd give up and undo it if I liked the first schedule better.

[![The browser demo shows three days of games, including a confirmed Saturday booking.](browser/weekend.png)](browser/README.md)

## Try changing one minute

With Python 3.12 in a virtual environment, run these commands from the repository root.

```sh
python -m pip install -r requirements.txt
python browser/demo.py
```

The demo opens in your browser with a fictional weekend already planned. It runs locally and needs no account. Change **Between Sessions** from 15 to 16 minutes and press Enter. Watch Saturday morning.

| Time between sessions | Saturday morning | Saturday afternoon |
| --- | --- | --- |
| 15 minutes | Clockwork Harbor and Market at Dawn | Evening Games stays booked |
| 16 minutes | Mapmakers | Evening Games stays booked |

Clockwork Harbor ends at 10 a.m. and Market at Dawn starts at 10:15. Give yourself one more minute to get across the hall and the two games no longer fit. Try **Undo** to get the first schedule back, or **Show all controls** to explore the rest of the planner.

Press Ctrl+C in the terminal to stop the demo. The temporary plan is discarded when the server stops.

## What I wrote and where I used AI

**[The command-line scheduler](cli/README.md)** started with a T-SQL project for Origins Game Fair. I learned Python and researched weighted interval scheduling, dynamic programming and binary search to solve the problem. I used the program to decide what to register for, marked the events I got into and ran it again. The [scheduling function](cli/con_planner.py#L615-L660) and [earlier versions](cli/history) show how I worked through it.

**[The browser prototype](browser/README.md)** grew out of the decisions I still had to make by hand. I defined the rules and worked through the interface and the results. AI generated much of the implementation, including the interface and parts of the scheduling logic. The prototype keeps a saved plan, handles alternate sessions and waitlists, and treats a confirmed registration as a commitment. Its [scheduler](browser/scheduler.py) uses different rules from the original script.

I also used AI to help prepare the fictional examples, tests, documentation and export safeguards for this repository. The two versions share a Saturday morning example so you can compare how they arrive at the same result.
