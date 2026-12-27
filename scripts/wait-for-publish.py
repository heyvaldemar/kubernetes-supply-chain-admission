#!/usr/bin/env python3
"""wait-for-publish.py - the e2e reads the images once they are finished.

    wait-for-publish.py COMMIT     wait for the publish run COMMIT's push started
    wait-for-publish.py selftest   the decision, on planted run lists

A push to main that changes images/ or the publish workflow starts the
publish run and the e2e at the same second. The publish run signs and
attests each image again, then drops the older bundles
(scripts/referrers.py prune). Between the two an image carries two bundles
of a kind, and the e2e, which fails on that, read the registry there: run
52127984873, first attempt, began reading at 15:10:37 on 2026-12-27, and the
publish run 52127984935 ended at 15:14:37.

Exit 0: the commit's publish run succeeded, or its push started none. Exit 1:
it ended any other way, or no answer came in time. A publish run that failed
leaves the registry with the images of an earlier commit, or half of the new
ones, so the e2e of that commit has nothing to be green about.

Reads GITHUB_REPOSITORY and, for gh, GH_TOKEN from the environment.
"""
import json
import os
import re
import subprocess
import sys
import time

EVERY = 10  # seconds between looks
# Looks that must find no run before the push is taken to have started none:
# the run is created with this one, and this allows for the list being late.
LOOKS = 3
# The 30 publish runs up to 2026-12-27 took 153 to 254 seconds, and one can
# queue behind another (concurrency group publish).
LIMIT = 15 * 60


def decide(runs, looks):
    """runs: the commit's publish runs started by its push, as the API lists
    them. looks: how many times the list has been read, this one included.
    Returns (verdict, why); the verdict is wait, go or stop."""
    if not runs:
        if looks < LOOKS:
            return "wait", "no publish run listed for this commit yet"
        return "go", "this push started no publish run"
    run = max(runs, key=lambda r: r["run_number"])
    if run["status"] != "completed":
        return "wait", "publish run %s is %s" % (run["id"], run["status"])
    if run["conclusion"] == "success":
        return "go", "publish run %s succeeded" % run["id"]
    return "stop", "publish run %s ended as %s: the images are not this commit's" % (run["id"], run["conclusion"])


def read(repo, commit):
    """The runs, or, as text, why there is no list. Of gh's message only the
    HTTP status is kept."""
    path = "repos/%s/actions/workflows/publish.yml/runs?head_sha=%s&event=push&per_page=20" % (repo, commit)
    try:
        out = subprocess.run(["gh", "api", path], capture_output=True, text=True, timeout=30)
        if out.returncode == 0:
            return json.loads(out.stdout)["workflow_runs"]
        status = re.search("HTTP [0-9]{3}", out.stderr)
        return "GitHub's API refused the list (%s)" % (status.group() if status else "no HTTP status")
    except (subprocess.TimeoutExpired, ValueError, KeyError) as e:
        return "GitHub's API gave no usable list (%s)" % type(e).__name__


def wait(repo, commit, look=read, sleep=time.sleep, clock=time.monotonic, say=print):
    end, looks, last = clock() + LIMIT, 0, ""
    while True:
        runs = look(repo, commit)
        if isinstance(runs, str):
            verdict, why = "wait", runs
        else:
            looks += 1
            verdict, why = decide(runs, looks)
        if why != last:
            say(why)
            last = why
        if verdict == "go":
            return 0
        if verdict == "stop":
            say("::error::" + why)
            return 1
        if clock() >= end:
            say("::error::gave up after %d minutes: %s" % (LIMIT // 60, why))
            return 1
        sleep(EVERY)


def selftest():
    def run(status, conclusion=None, number=1):
        return {"id": 100 + number, "run_number": number, "status": status, "conclusion": conclusion}

    def played(answers):
        """wait() over a script of API answers, the last one repeating."""
        now, seen = [0], []

        def look(repo, commit):
            seen.append(1)
            return answers[min(len(seen), len(answers)) - 1]

        def sleep(seconds):
            now[0] += seconds
        code = wait("o/r", "c", look, sleep, lambda: now[0], lambda line: None)
        return code, len(seen)

    ok, bad = run("completed", "success"), run("completed", "failure")
    cases = [
        ("a run in progress is waited for", decide([run("in_progress")], 9)[0] == "wait"),
        ("a queued run is waited for", decide([run("queued")], 9)[0] == "wait"),
        ("a run that succeeded lets the e2e go", decide([ok], 1)[0] == "go"),
        ("a failed run stops it", decide([bad], 1)[0] == "stop"),
        ("a cancelled run stops it", decide([run("completed", "cancelled")], 1)[0] == "stop"),
        ("a run that timed out stops it", decide([run("completed", "timed_out")], 1)[0] == "stop"),
        ("the newest run decides", decide([ok, run("in_progress", number=2)], 1)[0] == "wait"),
        ("no run is believed only on the third look", [decide([], n)[0] for n in (1, 2, 3)] == ["wait", "wait", "go"]),
        ("a push that started no run goes on the third look", played([[]]) == (0, 3)),
        ("waiting ends green when the run does", played([[], [run("queued")], [run("in_progress")], [ok]]) == (0, 4)),
        ("waiting ends red when the run does", played([[run("in_progress")], [bad]]) == (1, 2)),
        ("an API that never answers ends red", played(["HTTP 502"])[0] == 1),
        ("a run that never ends ends red", played([[run("in_progress")]])[0] == 1),
        ("a silent API is not a look", played(["HTTP 502", "HTTP 502", "HTTP 502", [], [], [ok]]) == (0, 6)),
    ]
    for name, passed in cases:
        print("  %s  %s" % ("ok  " if passed else "FAIL", name))
    return 0 if all(p for _, p in cases) else 1


if __name__ == "__main__":
    arg = sys.argv[1] if len(sys.argv) == 2 else ""
    if arg == "selftest":
        sys.exit(selftest())
    if re.fullmatch(r"[0-9a-f]{40}", arg):
        sys.exit(wait(os.environ["GITHUB_REPOSITORY"], arg, say=lambda line: print(line, flush=True)))
    sys.exit(__doc__)
