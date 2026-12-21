# Keep file search as the default for these tasks

Justin Nichols · Tool adoption study · December 21, 2026

On these two small Python source trees, I would keep literal search and file reads enabled by default. I would offer the index for targeted lookup experiments. It helped with named definitions, but an instruction to try it first produced fewer answers with complete supporting evidence.

| Condition | Correct value | Citations pass | Both pass | Used index | Used it first | Failed requests |
|---|---:|---:|---:|---:|---:|---:|
| Search and reads | 33/36 | 29/36 | 27/36 | Unavailable | Unavailable | 1 |
| Optional index | 29/36 | 20/36 | 18/36 | 0/36 | 0/36 | 4 |
| Try index first | 33/36 | 25/36 | 24/36 | 16/36 | 14/36 | 0 |

**Availability did little here.** The optional condition changed the prompt and available actions, but the model never requested the index. Its lower score cannot be attributed to the quality of the returned definitions. The explicit instruction led to 19 index requests across 16 trials. Only 14 trials actually opened with it.

**Compare effort within the same successful task.** Across the 30 pairs where search and index-first both got the answer right, the median change for index-first was zero calls, 16 more tokens and 29 ms longer. Among the 21 pairs where both supplied complete evidence, the median changes were zero calls, 66 fewer tokens and 121 ms faster. Search alone passed six additional evidence checks that index-first missed. The reverse happened three times. The narrower subset omits those tradeoffs.

## Two checks against the source

- **F4, seed 928.** Looking up `hold` exposed `schedule.py:6` immediately. A trip value of 9 takes precedence over a setting of 15. Index-first used one call and 607 tokens. Search read four files and used 2,290 tokens. Both answered 9 and cited the exact line.
- **F6, seed 411.** The call to `refund_for` appears on `board.py:12` with no matching definition. Search confirmed the only occurrence in two calls and 1,017 tokens. Index-first queried the enclosing function, queried its missing dependency and read three files. It used 2,752 tokens to reach the same answer.

## Why the result is limited

These 108 trials came from 12 fixed questions, three paired seeds, a single local Qwen 3.5 9B model and one JSON action interface. File order, the search example in the shared prompt and the strict list of allowed lines may influence results. For instance, even correct answers to P4 failed the evidence check when they omitted the conditional. The index handles exact top-level definitions and does not resolve imports. Repeated seeds on the same tasks are dependent.

All five trial errors attempted a further tool request on the answer-only turn. No sixth lookup was executed. There were no timeouts. Eight earlier interface checks, including six errors, are recorded separately. Including every attempt gives 71 fully supported answers out of 116. The frozen comparison used 179,259 reported tokens over 175.55 seconds of aggregate trial time with no hosted inference spend.

**Next test.** Counterbalance the prompt example, include larger trees with identifiers absent from the question and test a second model. Freeze new questions before running them. Measure whether a narrower suggestion to look up known functions improves evidence quality without encouraging extra reads on missing references.
