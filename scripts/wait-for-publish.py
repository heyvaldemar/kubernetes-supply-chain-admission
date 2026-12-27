#!/usr/bin/env python3
"""wait-for-publish.py - the e2e reads the images while nobody writes them.

    wait-for-publish.py wait [COMMIT]   wait until no publish run is going;
                                        COMMIT's own must have succeeded
    wait-for-publish.py selftest        the decision, on planted run lists

The publish run signs and attests each image again, then drops the older
bundles (scripts/referrers.py prune). Between the two an image carries two
bundles of a kind, and the e2e fails on that. Run 52127984873, first attempt,
read the registry there: a push that changed images/ had started it and the
publish run 52127984935 at the same second.

Every e2e run waits until no publish run is going, whatever started that run
and for whatever commit. A push to main passes its commit too, because it may
have started a publish run itself:

  that run succeeded, or the push started none   exit 0
  that run ended any other way                   exit 1: the registry has the
                                                 images of an earlier commit,
                                                 or half of the new ones
  no answer, or a run still going at the limit   exit 1

How another commit's publish run ended is not this one's to report. A publish
run that starts after the wait is not seen.

Reads GITHUB_REPOSITORY and, for gh, GH_TOKEN from the environment.
"""
import json
import os
import re
import subprocess
import sys
import time

EVERY = 10  # seconds between looks
# Looks that must find no run of the commit before its push is taken to have
# started none: the run is created with this one, and this allows for the
# list being late.
LOOKS = 3
# The 30 publish runs up to 2026-12-27 took 153 to 254 seconds, and one can
# queue behind another (concurrency group publish).
LIMIT = 15 * 60


def decide(runs, commit, looks):
    """runs: the publish runs, as the API lists them. commit: the one this
    push brought, or "" when no push started the e2e. looks: how many times
    the list has been read, this one included.
    Returns (verdict, why); the verdict is wait, go or stop."""
    def newest(some):
        return max(some, key=lambda r: r["run_number"])

    own = [r for r in runs if commit and r["head_sha"] == commit and r["event"] == "push"]
    if own:
        run = newest(own)
        if run["status"] == "completed" and run["conclusion"] != "success":
            return "stop", "this commit's publish run %s ended as %s: the images are not this commit's" % (
                run["id"], run["conclusion"])
    going = [r for r in runs if r["status"] != "completed"]
    if going:
        run = newest(going)
        return "wait", "publish run %s on %s is %s" % (run["id"], run["head_sha"][:7], run["status"])
    if commit and not own:
        if looks < LOOKS:
            return "wait", "no publish run listed for this commit yet"
        return "go", "no publish run is going, and this push started none"
    if own:
        return "go", "no publish run is going, and this commit's, %s, succeeded" % newest(own)["id"]
    return "go", "no publish run is going"


def read(repo):
    """The runs, or, as text, why there is no list. Of gh's message only the
    HTTP status is kept."""
    # One page is more than the 30 days in which GitHub lets a run start again.
    path = "repos/%s/actions/workflows/publish.yml/runs?per_page=100" % repo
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
        runs = look(repo)
        if isinstance(runs, str):
            verdict, why = "wait", runs
        else:
            looks += 1
            verdict, why = decide(runs, commit, looks)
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
    mine, other = "a" * 40, "b" * 40

    def run(status, conclusion=None, number=1, sha=mine, event="push"):
        return {"id": 100 + number, "run_number": number, "status": status, "conclusion": conclusion,
                "head_sha": sha, "event": event}

    def says(runs, commit=mine, looks=9):
        return decide(runs, commit, looks)[0]

    def played(answers, commit=mine):
        """wait() over a script of API answers, the last one repeating."""
        now, seen = [0], []

        def look(repo):
            seen.append(1)
            return answers[min(len(seen), len(answers)) - 1]

        def sleep(seconds):
            now[0] += seconds
        code = wait("o/r", commit, look, sleep, lambda: now[0], lambda line: None)
        return code, len(seen)

    ok, bad, going = run("completed", "success"), run("completed", "failure"), run("in_progress")
    theirs = run("in_progress", number=2, sha=other)
    cases = [
        ("its own run in progress is waited for", says([going]) == "wait"),
        ("its own run queued is waited for", says([run("queued")]) == "wait"),
        ("its own run that succeeded lets the e2e go", says([ok], looks=1) == "go"),
        ("its own run that failed stops it", says([bad]) == "stop"),
        ("its own run that was cancelled stops it", says([run("completed", "cancelled")]) == "stop"),
        ("its own run that timed out stops it", says([run("completed", "timed_out")]) == "stop"),
        ("its own run that failed stops it while another goes", says([bad, theirs]) == "stop"),
        ("the newest of its own runs decides", says([bad, run("completed", "success", number=2)]) == "go"),
        ("another commit's run in progress is waited for", says([theirs]) == "wait"),
        ("its own succeeded and another's is going: wait", says([ok, theirs]) == "wait"),
        ("another commit's run that failed is not its business",
         says([run("completed", "failure", number=2, sha=other)]) == "go"),
        ("the daily run on the same commit is waited for", says([ok, run("queued", number=2, event="schedule")]) == "wait"),
        ("the daily run on the same commit that failed is not its business",
         says([ok, run("completed", "failure", number=2, event="schedule")]) == "go"),
        ("without a commit, a run in progress is waited for", says([going], commit="") == "wait"),
        ("without a commit, no run fails it", says([bad], commit="", looks=1) == "go"),
        ("without a commit, one look is enough", played([[]], commit="") == (0, 1)),
        ("no run of its own is believed only on the third look", [says([], looks=n) for n in (1, 2, 3)] == ["wait", "wait", "go"]),
        ("a push that started no run goes on the third look", played([[]]) == (0, 3)),
        ("waiting ends green when the run does", played([[], [run("queued")], [going], [ok]]) == (0, 4)),
        ("waiting ends red when the run does", played([[going], [bad]]) == (1, 2)),
        ("an API that never answers ends red", played(["HTTP 502"])[0] == 1),
        ("a run that never ends ends red", played([[theirs]], commit="")[0] == 1),
        ("a silent API is not a look", played(["HTTP 502", "HTTP 502", "HTTP 502", [], [], [ok]]) == (0, 6)),
    ]
    for name, passed in cases:
        print("  %s  %s" % ("ok  " if passed else "FAIL", name))
    return 0 if all(p for _, p in cases) else 1


if __name__ == "__main__":
    cmd, args = (sys.argv[1], sys.argv[2:]) if len(sys.argv) > 1 else ("", [])
    if cmd == "selftest" and not args:
        sys.exit(selftest())
    if cmd == "wait" and (not args or (len(args) == 1 and re.fullmatch("[0-9a-f]{40}", args[0]))):
        sys.exit(wait(os.environ["GITHUB_REPOSITORY"], args[0] if args else "",
                      say=lambda line: print(line, flush=True)))
    sys.exit(__doc__)
