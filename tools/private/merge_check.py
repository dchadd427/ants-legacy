#!/usr/bin/env python3
"""May a pull request be merged? Run it right before the merge (docs/private/WORKFLOW_DEPLOY.md, "CI on the maintainer's runner").

usage: merge_check.py PR [--base BRANCH] [--image-difference-read] [--repo OWNER/NAME]

Run it from a clean checkout of `main`, not of the pull request's branch: what judges a pull request must not be what that pull request says it is.

Nothing on this repository requires a check (its plan has no branch protection), and GitHub's page can show a pull request with nothing red although the checks did not run on what a merge would make:
its base was changed to `main` after its last run, a run by hand shows green "Tests" and "Web images" for the commit alone, or `main` moved after the run. Exit status 0 only when ALL of this holds:

  into main (the default; a release)                               into another branch (--base home-next)
  - the pull request is open, not a draft, and its base is main    - the pull request is open, not a draft, and its base is BRANCH
  - "Tests" and "Web images" both concluded success                - "Quick tier" concluded success
  - in the newest pull_request run of ci.yml on the head that      - in the newest pull_request run of quick.yml on the head that
    the pull request has now (a run by hand is not one)              the pull request has now, of those whose job was not skipped
  - and that run was made for this pull request while its base    - and that run was made for this pull request while its base
    was main, and merged the head into the commit that main is      was BRANCH (a run of another pull request with the same head
    at now                                                         does not count)
  - the image check (a job beside the two) succeeded; when it
    failed, only with --image-difference-read, which says that a
    person has read its log and that the difference is meant

For which pull request and base a run was made, and which commit of main it tested, GitHub's API does not say for certain (a run's list of pull requests is made when it is asked for, and the `base.sha`
of a pull request is not renewed when its base moves), so each of the three jobs says it itself: the step "Record what this run tests" of the two workflows reads the two parents of the merge that it
checked out and writes them, with the number of the pull request and the name of its base branch, into a note of the job (an annotation of its check run), which is read back here. Code of the pull
request runs in the same job and can write such a note too: two notes that differ are refused (the runners are not a sandbox for code that you do not trust, in this or any other way).

A pull request that changes the checks themselves (the workflows, ./run_tests.sh, this script, the test runners) gets a NOTE that names those files: its green names say only what its own files check.

Exit status: 0 it may be merged; 1 it may not (one line for each reason); 2 it cannot be told (gh did not answer, or answered what this script does not understand). Everything is read with
`gh api` (GET only); nothing is changed.
"""
import argparse
import json
import re
import subprocess
import sys

REPOSITORY = "dchadd427/ants-legacy"
RECORD_TITLE = "ants-tested"                                       # (the title of the note, and its message: the step "Record what this run tests" of the workflows)
RECORD = re.compile(r"pr=(\d+) head=([0-9a-f]{40}) base=([0-9a-f]{40}) ref=(\S+)")
FULL = ("ci.yml", ("Tests", "Web images"))
QUICK = ("quick.yml", ("Quick tier",))
IMAGE_CHECK = "Image files unchanged by a Dockerfile change"       # (not one of the three names: its failure is a difference of the images, which only a person can call meant)
# what a person reads before a merge when a pull request changes it: the checks, what runs them and chooses what runs, and this script
GUARD_FOLDERS = (".github/workflows/",)
GUARD_FILES = ("run_tests.sh", "run_tests.bat", "tools/private/merge_check.py", "tests/suites_server.sh", "tests/scripts/run_python_tests.py", "tests/scripts/break_checks.py",
               "tests/scripts/costs_private.py", "tests/scripts/mutant_shard.py", "tests/scripts/mutant_specs.py", "tests/scripts/private_files.py", "export/dry_run.sh")
MOST_FILES = 3000                                                  # (GitHub lists no more files of a pull request than this)


class CannotTell(Exception):
    pass


def api(path):
    try:
        done = subprocess.run(["gh", "api", path], capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired) as error:
        raise CannotTell("gh did not run: %s" % error)
    if done.returncode != 0:
        said = (done.stderr.strip() or done.stdout.strip() or "no message").splitlines()[0]
        raise CannotTell("gh api %s failed: %s" % (path, said[:200]))
    try:
        return json.loads(done.stdout)
    except ValueError:
        raise CannotTell("gh api %s answered something that is not JSON" % path)


def printable(text):
    """a name that came from the pull request, made one line that cannot pass for a line of this script's own"""
    return "".join(c if c.isprintable() else "?" for c in text)


def listed(path, key):
    """the list `key` of an answer that GitHub gives in pages of at most 100: all of it, or CannotTell"""
    answer = api(path)
    if answer["total_count"] > len(answer[key]):
        raise CannotTell("gh api %s has more than one page (%d entries)" % (path, answer["total_count"]))
    return answer[key]


def changed_guards(repo, number, count):
    """(the files of the checks that the pull request changes, whether GitHub listed all of its `count` files)"""
    paths, entries = [], 0
    for page in range(1, MOST_FILES // 100 + 1):
        found = api("repos/%s/pulls/%d/files?per_page=100&page=%d" % (repo, number, page))
        if not isinstance(found, list):
            raise CannotTell("the files of the pull request are not a list")
        entries += len(found)
        for entry in found:
            paths += [entry["filename"]] + ([entry["previous_filename"]] if entry.get("previous_filename") else [])         # (a file that is moved away is changed too)
        if len(found) < 100:
            break
    return sorted(set(p for p in paths if p in GUARD_FILES or p.startswith(GUARD_FOLDERS))), entries >= count


def runs_of(repo, workflow, head):
    """the pull_request runs of the workflow on the commit `head`, the newest first; the events of the runs of the commit that do not count, for the reason"""
    runs = listed("repos/%s/actions/workflows/%s/runs?head_sha=%s&per_page=100" % (repo, workflow, head), "workflow_runs")
    runs = [r for r in runs if r["head_sha"] == head and r["path"].split("@")[0] == ".github/workflows/" + workflow]
    others = sorted(set(r["event"] for r in runs if r["event"] != "pull_request"))
    mine = [r for r in runs if r["event"] == "pull_request"]
    mine.sort(key=lambda r: (r.get("run_started_at") or r["created_at"], r["id"]), reverse=True)
    return mine, others


def jobs_of(repo, run):
    return listed("repos/%s/actions/runs/%d/jobs?filter=latest&per_page=100" % (repo, run["id"]), "jobs")


def state_of(run, jobs, name):
    """None when the job `name` of the run concluded success, else why it did not"""
    found = [j for j in jobs if j["name"] == name]
    if not found:
        if run["status"] != "completed":
            return "pending: the run is %s and has no such job yet" % run["status"]
        return "missing: the run has no job of this name (it concluded %s)" % run.get("conclusion")
    for job in found:
        if job["status"] != "completed":
            return "pending: the job is %s" % job["status"]
        if job["conclusion"] != "success":
            return "the job concluded %s, not success" % job["conclusion"]
    return None


def record_of(repo, job):
    """(the one record of what the job tested, None), or (None, why there is no such record)"""
    check_run = job["check_run_url"].rstrip("/").rsplit("/", 1)[1]
    if not check_run.isdigit():
        raise CannotTell("the job %s has no check run that can be read" % job["name"])
    notes = api("repos/%s/check-runs/%s/annotations?per_page=100" % (repo, check_run))
    records = set(n["message"].strip() for n in notes if n.get("title") == RECORD_TITLE)
    if not records:
        return None, "the run did not record what it tested (the step \"Record what this run tests\" of its workflow): run it again from a new push"
    if len(records) > 1:
        return None, "the job has %d different records of what it tested: read its log" % len(records)
    found = RECORD.fullmatch(records.pop())
    if not found:
        return None, "the record of what the run tested cannot be read"
    return found, None


def record_problem(found, number, head, base, main):
    """None when the record says that the run was made for this pull request, with this base and head, and (where `main` is given) merged the head into that commit, else why not"""
    if int(found.group(1)) != number:
        return "the run was made for pull request #%s, not for this one" % found.group(1)
    if found.group(4) != base:
        return ("the run was made while the base of the pull request was %s, not %s (a new base starts no run): push to the branch, or make the pull request a draft and mark it ready"
                % (printable(found.group(4)), base))
    if found.group(2) != head:
        return "the run tested the head %s, and the pull request is at %s" % (found.group(2)[:9], head[:9])
    if main is not None and found.group(3) != main:
        return ("main moved: the run merged the head into %s and main is at %s now: bring main into the branch and push (a re-run tests the same merge again)" % (found.group(3)[:9], main[:9]))
    return None


def image_check(run, jobs, difference_read):
    """(the reasons against the merge that the image check gives, notes). It is a job of every run of the full checks that is not a draft's (it compares only when a Dockerfile changed), so a run
    without it, or with one that did not finish, has not compared what it should. A failure may be a difference that the change means, which only a person who has read the log can say."""
    found = [j for j in jobs if j["name"] == IMAGE_CHECK]
    if not found:
        return ["\"%s\": %s (run %d)" % (IMAGE_CHECK, state_of(run, jobs, IMAGE_CHECK), run["id"])], []
    reasons, notes = [], []
    for job in found:
        if job["status"] != "completed":
            reasons.append("\"%s\": pending: the job is %s (run %d)" % (IMAGE_CHECK, job["status"], run["id"]))
        elif job["conclusion"] == "failure" and difference_read:
            notes.append("\"%s\" is red, and --image-difference-read says that a person has read its log and that the difference is meant" % IMAGE_CHECK)
        elif job["conclusion"] == "failure":
            reasons.append("\"%s\": the job concluded failure: read its log (docs/private/WORKFLOW_DEPLOY.md, \"The image check\"); only when the difference is the one that the change means, "
                           "run this again with --image-difference-read (run %d)" % (IMAGE_CHECK, run["id"]))
        elif job["conclusion"] != "success":
            reasons.append("\"%s\": the job concluded %s, not success: run it again (run %d)" % (IMAGE_CHECK, job["conclusion"], run["id"]))
    return reasons, notes


def judge(repo, number, base, difference_read):
    """(the reasons against the merge, notes to read, the head that was judged, the commit of main that was tested or None)"""
    pull = api("repos/%s/pulls/%d" % (repo, number))
    head = pull["head"]["sha"]
    if not re.fullmatch(r"[0-9a-f]{40}", head):
        raise CannotTell("the head of the pull request is not a commit id")
    reasons, notes = [], []
    if pull["state"] != "open":
        reasons.append("the pull request is not open (it is %s)" % ("merged" if pull.get("merged") else pull["state"]))
    if pull["draft"] is not False:
        reasons.append("the pull request is a draft")
    if pull["base"]["ref"] != base:
        reasons.append("the base of the pull request is %s, not %s%s" % (pull["base"]["ref"], base, " (--base names the branch that it goes into)" if base == "main" else ""))
    guards, whole = changed_guards(repo, number, pull["changed_files"])
    if guards:
        notes.append("!!! THIS PULL REQUEST CHANGES THE CHECKS THEMSELVES !!! Its green names say only what its own files check: read these changes before you merge: %s"
                     % ", ".join(printable(p) for p in guards))
    if not whole:
        notes.append("!!! GitHub did not list every file of this pull request !!! Whether it changes the checks themselves is not known: look through its diff before you merge")
    full = base == "main"
    workflow, required = FULL if full else QUICK
    runs, others = runs_of(repo, workflow, head)
    jobs, run, records, passed = [], None, {}, []
    if full:
        if runs:
            run, jobs = runs[0], jobs_of(repo, runs[0])
    else:
        # (a second pull request of the same branch starts quick.yml too: into main with the job skipped, into another branch with a run of its own. The newest run counts whose job was not
        # skipped and whose record does not name another pull request)
        for candidate in runs:
            found = jobs_of(repo, candidate)
            mine = [j for j in found if j["name"] in required]
            if any(j["conclusion"] == "skipped" for j in mine):
                continue
            read = {j["id"]: record_of(repo, j) for j in mine}
            if read and all(record is not None and int(record.group(1)) != number for record, _ in read.values()):
                passed.append("#%s (run %d)" % (read[mine[0]["id"]][0].group(1), candidate["id"]))
                continue
            run, jobs, records = candidate, found, read
            break
    if run is None:
        for name in required:
            if passed:
                reasons.append("%s: missing: on the head %s the job ran for other pull requests only: %s" % (name, head[:9], ", ".join(passed)))
            elif runs:
                reasons.append("%s: skipped in every pull_request run of %s on the head %s" % (name, workflow, head[:9]))
            else:
                reasons.append("%s: missing: no pull_request run of %s on the head %s%s" % (name, workflow, head[:9], " (a run of another kind does not count: %s)" % ", ".join(others) if others else ""))
        return reasons, notes, head, None
    states = {name: state_of(run, jobs, name) for name in required}
    reasons += ["%s: %s (run %d)" % (name, why, run["id"]) for name, why in states.items() if why]
    if full:
        image_reasons, image_notes = image_check(run, jobs, difference_read)
        reasons += image_reasons
        notes += image_notes
    main = api("repos/%s/git/ref/heads/main" % repo)["object"]["sha"] if full else None          # (read last: as close to the merge as it can be)
    for name in required:
        if states[name] is None:
            for job in [j for j in jobs if j["name"] == name]:
                record, why = records.get(job["id"]) or record_of(repo, job)
                why = why or record_problem(record, number, head, base, main)
                if why:
                    reasons.append("%s: %s" % (name, why))
    return reasons, notes, head, main


def main(argv):
    parser = argparse.ArgumentParser(description="May a pull request be merged? (see the top of this file)")
    parser.add_argument("pr", help="the number of the pull request")
    parser.add_argument("--base", default="main", help="the branch that it goes into (default: main, which needs Tests and Web images; any other needs Quick tier)")
    parser.add_argument("--image-difference-read", action="store_true", help="into main: the image check is red, a person has read its log, and the difference is the one that the change means")
    parser.add_argument("--repo", default=REPOSITORY, help="OWNER/NAME (default: %(default)s)")
    args = parser.parse_args(argv[1:])
    if not re.fullmatch(r"[1-9]\d*", args.pr) or not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", args.repo) or not args.base:
        print("merge_check: PR is a number, --repo is OWNER/NAME and --base names a branch", file=sys.stderr)
        return 2
    number = int(args.pr)
    try:
        reasons, notes, head, tested = judge(args.repo, number, args.base, args.image_difference_read)
    except CannotTell as error:
        print("CANNOT TELL: %s" % error)
        return 2
    except (KeyError, TypeError, AttributeError, IndexError) as error:
        print("CANNOT TELL: an answer of GitHub does not have the shape that this script knows (%s: %s)" % (type(error).__name__, error))
        return 2
    for note in notes:
        print("NOTE: %s" % note)
    if reasons:
        for reason in reasons:
            print("REFUSED: %s" % reason)
        return 1
    if args.base == "main":
        print("OK: pull request #%d may be merged: Tests and Web images succeeded on %s merged into main at %s." % (number, head[:9], tested[:9]))
    else:
        print("OK: pull request #%d may be merged into %s: Quick tier succeeded on %s." % (number, args.base, head[:9]))
    print("Merge it now, with a merge commit: gh pr merge %d --repo %s --merge --match-head-commit %s" % (number, args.repo, head))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
