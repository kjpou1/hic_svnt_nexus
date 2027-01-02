# EXP-025 — The full regression in parallel

- **Date:** 2027-01-01
- **Milestone:** 09, checkpoint 09.0
- **Status:** complete. Kenneth accepted the findings, strategy C and the runner on 2027-01-01. [The runner](../../../scripts/regression.py) is the standard full regression, and is run before each push
- **Operator:** Claude, asked by Kenneth. No model was asked, and no outside service was contacted
- **Evidence:** [EXP-025/](EXP-025/), with the scripts, the defects and the raw data (`raw.tar.xz`)

Can the full regression be much faster, without changing a test and without missing defects?

## 1. Answer

**Yes. Python, Chromium, WebKit and Firefox at the same time take 6 min 23 s instead of about 20 minutes.** All 3,942 tests ran exactly once in each of three runs, and all passed.

| Strategy | Runs | Duration | Against A |
|---|---:|---:|---:|
| A. One after the other | 1 | 1,195 s (about 19 min 55 s) | |
| B. Three browsers at once, then Python | 1 | 533 s | 55 % less |
| **C. All four at once** | 3 | **383, 385 and 383 s** | **68 % less** |

- **Firefox adds only about 30 s** to a run, so it now belongs to the regression before each push. Before, it ran only before a merge to `main`.
- **The tests notice defects as well as before.** In the conditions of C they missed nothing that they notice when they run alone.
- **One test was blind in every strategy.** That is an older mistake in the test, [corrected separately](#5-a-test-that-could-not-fail).

## 2. Set-up

- Apple M2 Max with 12 cores and 64 GB, Python 3.12, pytest 9.2.0, Playwright 1.64.1. Code of `3ea8d7c`, unchanged.
- **A** is the closing run of Milestone 08, on `2280440`. Source, tests, frontend, dependencies, scripts and configuration are the same in both commits. It was not repeated, as agreed.
- The jobs of B and C are ordinary pytest processes, each with its own temporary folder and without the pytest cache. `-k chromium`, `-k webkit` and `-k firefox` divide the 930 browser tests into exactly 310 each. Python has 3,012.
- A small plugin (`probe.py.txt`) wrote down which tests were collected and run, and how long each fixed wait in the browser tests really took.
- No assertion, time limit or retry was changed.

### Criteria, agreed before

| Criterion | Result |
|---|---|
| Each of the 3,942 tests exactly once, checked by name | Yes, in all runs |
| Three runs in a row without a failure or a new skip | Yes |
| Median of C at most 7.5 minutes | 6 min 23 s |
| No changed assertion, time limit or retry | Yes |

## 3. Time and resources

| | B | C, run 1 | C, run 2 | C, run 3 |
|---|---:|---:|---:|---:|
| **Total** | 532.8 s | 383.4 s | 384.7 s | 382.8 s |
| Chromium | 314.3 s | 309.1 s | 315.5 s | 310.5 s |
| WebKit | 352.6 s | 350.5 s | 353.7 s | 352.3 s |
| Firefox | 383.1 s | 383.4 s | 384.7 s | 382.8 s |
| Python | 149.8 s | 150.3 s | 152.0 s | 150.3 s |
| CPU of the machine, mean and highest | 28 %, 61 % | 33 %, 62 % | 35 %, 70 % | 34 %, 62 % |
| Memory of all jobs, highest | 3.5 GB | 3.5 GB | 3.5 GB | 3.6 GB |
| Highest load | 7.2 | 9.1 | 7.1 | 12.5 |

- **The tests mostly wait,** for polling and for fixed times. That is why four jobs at once hardly slow each other down.
- Fixed waits in the browser tests took at most about 4 ms longer than asked for.
- **Firefox decides the duration.** More processes for the others would save nothing.
- Memory is a sum over processes, which counts shared memory more than once.

## 4. Do the tests still notice defects?

Some tests wait for a fixed time and then check that something did **not** happen. On a slow machine, the unwanted action may come after the wait. Such a test then passes wrongly, and a green run does not show it.

So the application got deliberate defects, in copies that were thrown away. **The tests were not changed.** Each defect does the unwanted thing at once, or later but within the wait.

### Browser tests

15 tests in three browsers, so 45 results each:

| Condition | No defect | Defect at once | Defect after 200 ms (only chat and MCP; the others at once) |
|---|---:|---:|---:|
| Alone | 45 pass | 42 noticed | not run |
| **With the Python tests, as in C** | not run | 42 noticed | **45 noticed** |
| All cores overloaded, load up to 178 | 45 pass | 42 noticed | 45 noticed |

The three misses are always the same test, in each browser and condition. See [section 5](#5-a-test-that-could-not-fail).

### Python tests

Eight defects, each at once and after half of the wait, and each test five times. That is 100 results per condition:

| Condition | Noticed | Without a defect |
|---|---:|---:|
| Alone | 100 of 100 | 50 of 50 pass |
| **With the three browsers, as in C** | **100 of 100** | 50 of 50 pass |
| All cores overloaded, load up to 127 | 99 of 100 | 50 of 50 pass |

| Defect | Wait of the test |
|---|---:|
| The answer does not wait for the end of a notice | 50 ms |
| The tone of a failure does not wait for it | about 200 ms |
| A new request does not wait for the old turn | 50 ms |
| A new worker does not wait for the turn of a crashed one | 50 ms |
| A request after the stop is answered | 20 ms |
| Diagnostics do not wait for the disk (two tests) | 50 ms |
| Disabling an MCP server contacts it (two tests) | 100 ms |
| Opening the settings contacts an MCP server | 50 ms |

**The one miss** was the contact after disabling, delayed by 50 ms, on the overloaded machine. The request then had about 50 ms to arrive. Probably that was too short; the exact moment was not recorded. In C, the machine was never near such a load.

## 5. A test that could not fail

`test_disabling_works_during_a_contact` in `tests/frontend/test_mcp.py` checks that disabling an MCP server sends it nothing. **It counted the requests only after the page showed "Disabled".** A request caused by disabling was already included, about 330 ms before the count in the recorded case.

This has nothing to do with running in parallel. The correction counts before the click, and is a change of its own:

| Application | Test | Result, 5 times in 3 browsers |
|---|---|---|
| Without the defect | Old | 15 pass |
| With the defect | Old | **15 pass, so never noticed** |
| With the defect, at once | Corrected | **15 fail,** `assert 2 == 1` |
| With the defect, after 200 ms | Corrected | **15 fail,** `assert 2 == 1` |
| Without the defect | Corrected, whole file | 33 pass |

## 6. What went wrong, and what follows

- **One WebKit test failed once, and the experiment caused it.** While the three browsers served as load for the Python defects, the script sent them SIGINT to end them early. pytest ignored it, as a background process does. The Nexus server inside the running test did not: uvicorn takes the signal and stops. The signal came at 190 s, and this test runs from about 187 to 194 s. Repeated on purpose, the test failed in 5 of 5 runs with the signal and passed in 3 of 3 without. In one of the 5, the page showed "Backend Unavailable", as in the original failure. **A runner must therefore never end its jobs with SIGINT or SIGTERM.**
- **Two voice tests can hang after they have failed.** They use a simulated service that ignores being cancelled. With the defect, pytest recorded the failure and then did not end: 20 of 20 times in each condition. **A runner needs a limit for jobs in which nothing happens.** The tests themselves are unchanged.

### Limits of this evidence

- A is a single run from the session of Milestone 08, without measured resources.
- Other programs were running, with a load of 3 to 4. During run 2 of C, Kenneth used the Donkey with the local model. A few tests took up to 2.4 s longer in that run.
- **Only the most exposed tests got defects,** and not all with a fixed wait. Not tried are, for example, the short waits in `test_http_log_privacy.py` and `test_ollama_http.py`.
- A defect that acts after the wait is missed in every strategy, such as a retry of the chat after more than 300 ms.
- The browser tests alone were not tried with the delayed defect, and not without a defect next to the Python tests. The three runs of C cover the second.
- Everything was measured on one machine. A slower one, such as the Raspberry Pi, needs its own measurement.

## 7. The runner

**Strategy C, as one command.** [`scripts/regression.py`](../../../scripts/regression.py) uses only the standard library:

    uv run --frozen --group browser python scripts/regression.py

- It starts the four jobs, prints the progress every minute, and ends with one result.
- **Exit codes:** 0 every test ran exactly once and none failed, 1 a test failed, 2 not complete.
- It collects all tests first and compares them by name with those that ran. A test that no job runs, or two jobs run, makes the result "not complete". So does a skipped test.
- It ends a job in which **no test began or ended** for 120 s. The longest test takes 11 s. What a job prints does not count.
- It ends its jobs with SIGKILL, each with its own process group. The browsers end by themselves within half a second, in all three browsers tried.
- Nothing is retried. The logs of all jobs stay in a temporary folder.

**Changed since the draft** (`regression-proposal.py.txt`), which was accepted before: SIGTERM and a closed terminal now end the jobs too, a skipped test is no success, `PYTEST_ADDOPTS` cannot leave tests out, and a computer that slept does not look like a job that hangs.

**Its tests got defects as well,** 14 in the runner. They noticed 13. The missed one was a watchdog that looks at what a job prints: pytest had kept back the output of the test. The test was corrected, and now notices it (`runner-defects.txt`).

**First full regression with it:** passed after 385 s, with 3,962 tests: the 3,942 from before, and 20 for the runner. Those make the Python job about 30 s longer, which does not change the total.

**Limit:** if the runner itself is ended with SIGKILL, it cannot end its jobs. They then run to their end, and one that hangs stays.

Not built: `pytest-xdist`, a marker for tests that depend on time, and a job of its own for them. Nothing measured here calls for them.

## 8. How to repeat it

The scripts are in [EXP-025/](EXP-025/) as `.txt`. They contain the folders of this session, which have to be changed.

| File | Content |
|---|---|
| `run.py.txt`, `probe.py.txt`, `analyze.py.txt` | The runs of B and C, and their evaluation |
| `mutate.py.txt`, `neg.sh.txt`, `browser-defects.diff.txt` | The defects for the browser tests |
| `pymut.py.txt`, `pyneg.py.txt`, `reps.py.txt`, `pychain.sh.txt`, `python-defects.diff.txt` | The defects for the Python tests |
| `python-defects.jsonl` | Each group of results, with the reasons of the failures |
| `sigint.py.txt` | The failure caused by the signal |
| `runner-trial.py.txt`, `runner-defects.py.txt`, `runner-defects.txt` | The trial of the draft, and the defects in the runner |
| `final-regression.txt` | The first full regression with the runner |
| `raw.tar.xz` | Every test with its duration, the resources, the logs, and the log of A |
