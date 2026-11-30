#!/usr/bin/env python3
"""tools/private/merge_check.py, which says whether a pull request may be merged (run by ./run_tests.sh --fast and by the CI).

The script is run as a person runs it, with a stand-in `gh` on the PATH that answers `gh api PATH` from a table that the test makes (and fails for a path that is not in it, and for anything that
is not a read), so that no network and no GitHub is needed. Held: the one case in which it says yes, every refusal with its one line, what it cannot tell (exit 2, never a yes), the quick mode for a pull
request into another branch, and that the record which the workflow writes (the step "Record what this run tests" of .github/workflows/ci.yml, run here on a real merge) is the one that the script reads.

Nothing here is public: the exported tree has neither the script nor this test.
"""
import copy
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, "..", ".."))
SCRIPT = os.path.join(REPO, "tools", "private", "merge_check.py")
sys.path.insert(0, HERE)
from ci_workflow import Workflow  # noqa: E402

NAME = "someone/somewhere"
NUMBER = 690
HEAD, MAIN, OLD_HEAD, OLD_MAIN = "a" * 40, "b" * 40, "c" * 40, "d" * 40
IMAGE_CHECK = "Image files unchanged by a Dockerfile change"

FAKE_GH = """#!%s
import json, os, sys
with open(os.environ["FAKE_GH_LOG"], "a") as log:
    log.write(json.dumps(sys.argv[1:]) + "\\n")
if len(sys.argv) != 3 or sys.argv[1] != "api":
    sys.exit("the stand-in gh only reads: gh api PATH")
with open(os.environ["FAKE_GH_ANSWERS"]) as f:
    answers = json.load(f)
if sys.argv[2] not in answers:
    sys.stderr.write("gh: Not Found (HTTP 404)\\n")
    sys.exit(1)
answer = answers[sys.argv[2]]
print(answer if isinstance(answer, str) else json.dumps(answer))
"""


def record(number=NUMBER, head=HEAD, base=MAIN):
    return {"title": "ants-tested", "message": "pr=%s head=%s base=%s" % (number, head, base), "annotation_level": "notice"}


def a_run(ident, event="pull_request", head=HEAD, workflow="ci.yml", status="completed", conclusion="success", started="2026-01-02T00:00:00Z"):
    return {"id": ident, "event": event, "head_sha": head, "path": ".github/workflows/" + workflow, "status": status, "conclusion": conclusion, "created_at": started, "run_started_at": started}


def a_job(ident, name, conclusion="success", status="completed"):
    return {"id": ident, "name": name, "status": status, "conclusion": conclusion if status == "completed" else None, "check_run_url": "https://api.github.com/repos/%s/check-runs/%d" % (NAME, ident)}


class World:
    """What GitHub says: a pull request, the runs of the two workflows on its head, their jobs and the jobs' notes, and the head of main. It starts as the one case that may be merged."""

    def __init__(self, base="main"):
        self.pull = {"number": NUMBER, "state": "open", "draft": False, "merged": False, "base": {"ref": base}, "head": {"sha": HEAD}}
        self.main = MAIN
        self.runs = {"ci.yml": [], "quick.yml": []}
        self.jobs = {}
        self.notes = {}
        if base == "main":
            self.add(a_run(1), [a_job(11, "Tests"), a_job(12, "Web images"), a_job(13, IMAGE_CHECK)])
        else:
            self.add(a_run(5, workflow="quick.yml"), [a_job(51, "Quick tier")])

    def add(self, run, jobs, notes=None):
        self.runs[run["path"].rsplit("/", 1)[1]].append(run)
        self.jobs[run["id"]] = jobs
        for job in jobs:
            self.notes[job["id"]] = [record()] if job["name"] in ("Tests", "Web images") and job["conclusion"] == "success" else []
        self.notes.update(notes or {})

    def job(self, name):
        return next(j for jobs in self.jobs.values() for j in jobs if j["name"] == name)

    def set(self, name, conclusion, status="completed"):
        self.job(name).update(conclusion=conclusion if status == "completed" else None, status=status)

    def answers(self):
        found = {"repos/%s/pulls/%d" % (NAME, NUMBER): self.pull, "repos/%s/git/ref/heads/main" % NAME: {"ref": "refs/heads/main", "object": {"sha": self.main}}}
        for workflow, runs in self.runs.items():
            found["repos/%s/actions/workflows/%s/runs?head_sha=%s&per_page=100" % (NAME, workflow, HEAD)] = {"total_count": len(runs), "workflow_runs": runs}
        for run, jobs in self.jobs.items():
            found["repos/%s/actions/runs/%d/jobs?filter=latest&per_page=100" % (NAME, run)] = {"total_count": len(jobs), "jobs": jobs}
        for job, notes in self.notes.items():
            found["repos/%s/check-runs/%d/annotations?per_page=100" % (NAME, job)] = notes
        return found


@unittest.skipIf(os.name == "nt", "the stand-in gh is a script with a shebang")
class Rig(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        path = os.path.join(self.tmp.name, "gh")
        with open(path, "w", encoding="utf-8") as f:
            f.write(FAKE_GH % sys.executable)
        os.chmod(path, 0o755)

    def check(self, world, *args, answers=None):
        """(exit status, what it printed, the calls that gh got)"""
        table, log = os.path.join(self.tmp.name, "answers.json"), os.path.join(self.tmp.name, "calls")
        with open(table, "w", encoding="utf-8") as f:
            json.dump(world.answers() if answers is None else answers, f)
        if os.path.exists(log):
            os.remove(log)
        env = dict(os.environ, PATH=self.tmp.name + os.pathsep + os.environ["PATH"], FAKE_GH_ANSWERS=table, FAKE_GH_LOG=log)
        done = subprocess.run([sys.executable, SCRIPT, str(NUMBER), "--repo", NAME, *args], capture_output=True, text=True, env=env, timeout=60)
        calls = []
        if os.path.exists(log):
            with open(log, encoding="utf-8") as f:
                calls = [json.loads(l) for l in f]
        return done.returncode, done.stdout + done.stderr, calls

    def assert_refused(self, world, *reasons, args=()):
        """exit 1, every reason is a line of its own, and nothing says yes"""
        status, said, _ = self.check(world, *args)
        self.assertEqual(status, 1, said)
        lines = [l for l in said.splitlines() if l.startswith("REFUSED: ")]
        for reason in reasons:
            self.assertEqual(sum(bool(re.search(reason, l)) for l in lines), 1, "no one line says %r:\n%s" % (reason, said))
        self.assertNotIn("OK:", said)
        self.assertNotIn("gh pr merge", said)
        return lines


class AReleaseThatMayBeMerged(Rig):
    def test_it_says_yes_names_what_was_tested_and_the_command_that_holds_the_head_and_it_only_reads(self):
        status, said, calls = self.check(World())
        self.assertEqual(status, 0, said)
        self.assertIn("OK: pull request #690 may be merged: Tests and Web images succeeded on %s merged into main at %s." % (HEAD[:9], MAIN[:9]), said)
        self.assertIn("gh pr merge 690 --repo %s --merge --match-head-commit %s" % (NAME, HEAD), said)
        self.assertNotIn("REFUSED", said)
        self.assertNotIn("NOTE", said)
        self.assertTrue(calls)
        self.assertEqual([c for c in calls if len(c) != 2 or c[0] != "api"], [], "nothing but gh api PATH: no method, no field, nothing that changes anything")
        self.assertEqual(calls[-3], ["api", "repos/%s/git/ref/heads/main" % NAME], "the head of main is read after the runs, before the two records only")

    def test_a_red_or_unfinished_image_check_is_a_note_for_the_person_and_no_refusal(self):
        for conclusion, status_, word in (("failure", "completed", "failure"), (None, "in_progress", "in_progress")):
            with self.subTest(word):
                world = World()
                world.set(IMAGE_CHECK, conclusion, status_)
                status, said, _ = self.check(world)
                self.assertEqual(status, 0, said)
                self.assertRegex(said, r'(?m)^NOTE: "%s" is %s: it is not required' % (IMAGE_CHECK, word))

    def test_the_newest_pull_request_run_counts_and_an_older_one_that_failed_or_was_skipped_does_not(self):
        world = World()
        world.add(a_run(2, conclusion="failure", started="2026-01-01T00:00:00Z"), [a_job(21, "Tests", "failure"), a_job(22, "Web images", "skipped")])
        self.assertEqual(self.check(world)[0], 0)


class EveryRefusal(Rig):
    def test_a_pull_request_that_is_closed_merged_or_a_draft_or_goes_into_another_branch(self):
        for change, reason in (({"state": "closed"}, r"is not open \(it is closed\)"), ({"state": "closed", "merged": True}, r"is not open \(it is merged\)"),
                               ({"draft": True}, r"is a draft"), ({"base": {"ref": "home-next"}}, r"base of the pull request is home-next, not main \(--base"),
                               ({"draft": None}, r"is a draft")):
            with self.subTest(reason):
                world = World()
                world.pull.update(change)
                self.assert_refused(world, reason)

    def test_a_check_that_is_skipped_cancelled_failed_or_still_running_each_by_its_name(self):
        for name in ("Tests", "Web images"):
            for conclusion, status, reason in (("skipped", "completed", "concluded skipped, not success"), ("cancelled", "completed", "concluded cancelled"), ("failure", "completed", "concluded failure"),
                                               ("neutral", "completed", "concluded neutral"), ("timed_out", "completed", "concluded timed_out"), (None, "in_progress", "pending: the job is in_progress"),
                                               (None, "queued", "pending: the job is queued")):
                with self.subTest("%s %s" % (name, reason)):
                    world = World()
                    world.set(name, conclusion, status)
                    lines = self.assert_refused(world, r"^REFUSED: %s: .*%s.*\(run 1\)$" % (name, reason))
                    self.assertEqual(len(lines), 1, lines)

    def test_a_check_that_is_missing_and_one_of_two_jobs_of_a_name_that_is_not_green(self):
        world = World()
        world.jobs[1] = [j for j in world.jobs[1] if j["name"] != "Web images"]
        self.assert_refused(world, r"Web images: missing: the run has no job of this name")
        world.runs["ci.yml"][0].update(status="queued", conclusion=None)
        world.jobs[1] = []
        self.assert_refused(world, r"Tests: pending: the run is queued", r"Web images: pending: the run is queued")
        world = World()
        world.jobs[1].append(a_job(14, "Tests", "failure"))
        world.notes[14] = []
        self.assert_refused(world, r"Tests: the job concluded failure")

    def test_a_newer_run_that_is_running_or_skipped_refuses_what_an_older_one_passed(self):
        for newer, jobs, reason in ((a_run(2, status="in_progress", conclusion=None, started="2026-01-03T00:00:00Z"), [a_job(21, "Tests", status="in_progress"), a_job(22, "Web images", status="queued")], "pending"),
                                    (a_run(2, conclusion="skipped", started="2026-01-03T00:00:00Z"), [a_job(21, "Tests", "skipped"), a_job(22, "Web images", "skipped")], "concluded skipped")):
            with self.subTest(reason):
                world = World()
                world.add(newer, jobs)
                self.assert_refused(world, r"Tests: .*%s.*run 2" % reason, r"Web images: .*run 2")

    def test_no_pull_request_run_on_the_head_that_the_pull_request_has_now(self):
        """GitHub shows green "Tests" and "Web images" for a run by hand, which tested the commit alone and not its merge into main; a run on an older head says nothing of this one; the runs of another
        workflow are not these."""
        for what, change, reason in (("a run by hand", {"event": "workflow_dispatch"}, r"missing: no pull_request run of ci\.yml on the head %s \(a run of another kind does not count: workflow_dispatch\)" % HEAD[:9]),
                                     ("an older head", {"head_sha": OLD_HEAD}, r"missing: no pull_request run of ci\.yml"),
                                     ("another workflow", {"path": ".github/workflows/quick.yml"}, r"missing: no pull_request run of ci\.yml"),
                                     ("no run", None, r"missing: no pull_request run of ci\.yml")):
            with self.subTest(what):
                world = World()
                if change is None:
                    world.runs["ci.yml"] = []
                else:
                    world.runs["ci.yml"][0].update(change)
                lines = self.assert_refused(world, r"Tests: " + reason, r"Web images: " + reason)
                self.assertEqual(len(lines), 2, lines)

    def test_a_green_run_by_hand_beside_a_failed_pull_request_run_does_not_help(self):
        world = World()
        world.set("Tests", "failure")
        world.add(a_run(3, event="workflow_dispatch", started="2026-01-05T00:00:00Z"), [a_job(31, "Tests"), a_job(32, "Web images")])
        self.assert_refused(world, r"Tests: the job concluded failure, not success \(run 1\)")

    def test_main_that_moved_after_the_run(self):
        world = World()
        world.main = OLD_MAIN
        self.assert_refused(world, r"^REFUSED: Tests: main moved: the run merged the head into %s and main is at %s now" % (MAIN[:9], OLD_MAIN[:9]),
                            r"^REFUSED: Web images: main moved")

    def test_one_job_that_tested_an_older_main_is_enough(self):
        world = World()
        world.notes[12] = [record(base=OLD_MAIN)]
        lines = self.assert_refused(world, r"Web images: main moved: the run merged the head into %s" % OLD_MAIN[:9])
        self.assertEqual(len(lines), 1, lines)

    def test_the_record_that_is_missing_doubled_of_another_pull_request_or_head_or_unreadable(self):
        for what, notes, reason in (("no note at all", [], "did not record what it tested"),
                                    ("only other notes", [{"title": None, "message": "pr=690 head=%s base=%s" % (HEAD, MAIN)}, {"title": "other", "message": "x"}], "did not record what it tested"),
                                    ("two that differ", [record(), record(base=OLD_MAIN)], "2 different records"),
                                    ("another pull request", [record(number=691)], "made for pull request #691"),
                                    ("another head", [record(head=OLD_HEAD)], "tested the head %s" % OLD_HEAD[:9]),
                                    ("not readable", [{"title": "ants-tested", "message": "pr=690 head=%s base=main" % HEAD}], "cannot be read"),
                                    ("something after it", [{"title": "ants-tested", "message": "pr=690 head=%s base=%s and more" % (HEAD, MAIN)}], "cannot be read")):
            for job, name in ((11, "Tests"), (12, "Web images")):
                with self.subTest("%s, %s" % (what, name)):
                    world = World()
                    world.notes[job] = notes
                    lines = self.assert_refused(world, r"^REFUSED: %s: .*%s" % (name, reason))
                    self.assertEqual(len(lines), 1, lines)
        world = World()
        world.notes[11] = [record(), record(), {"title": None, "message": "a warning of the compiler"}]
        self.assertEqual(self.check(world)[0], 0, "the same record twice is one record, and other notes are not records")

    def test_every_reason_is_said_at_once(self):
        world = World()
        world.pull.update(draft=True)
        world.set("Web images", "failure")
        world.main = OLD_MAIN
        lines = self.assert_refused(world, r"is a draft", r"Web images: the job concluded failure", r"Tests: main moved")
        self.assertEqual(len(lines), 3, lines)


class TheQuickMode(Rig):
    ARGS = ("--base", "home-next")

    def test_a_pull_request_into_another_branch_needs_the_quick_tier_on_its_head_and_nothing_of_main(self):
        status, said, calls = self.check(World("home-next"), *self.ARGS)
        self.assertEqual(status, 0, said)
        self.assertIn("OK: pull request #690 may be merged into home-next: Quick tier succeeded on %s." % HEAD[:9], said)
        self.assertEqual([c for c in calls if "heads/main" in c[1] or "annotations" in c[1] or "ci.yml" in c[1]], [])

    def test_without_the_option_a_pull_request_into_home_next_is_refused(self):
        self.assert_refused(World("home-next"), r"base of the pull request is home-next, not main", r"Tests: missing", r"Web images: missing")

    def test_every_refusal_of_the_quick_mode(self):
        for what, change, reason in (("a draft", lambda w: w.pull.update(draft=True), "is a draft"),
                                     ("closed", lambda w: w.pull.update(state="closed"), "is not open"),
                                     ("another base", lambda w: w.pull.update(base={"ref": "main"}), "base of the pull request is main, not home-next"),
                                     ("failed", lambda w: w.set("Quick tier", "failure"), "Quick tier: the job concluded failure"),
                                     ("cancelled", lambda w: w.set("Quick tier", "cancelled"), "Quick tier: the job concluded cancelled"),
                                     ("pending", lambda w: w.set("Quick tier", None, "in_progress"), "Quick tier: pending"),
                                     ("skipped", lambda w: w.set("Quick tier", "skipped"), "Quick tier: skipped in every pull_request run of quick.yml"),
                                     ("no run", lambda w: w.runs.update({"quick.yml": []}), "Quick tier: missing: no pull_request run of quick.yml"),
                                     ("an older head", lambda w: w.runs["quick.yml"][0].update(head_sha=OLD_HEAD), "Quick tier: missing"),
                                     ("no job", lambda w: w.jobs.update({5: []}), "Quick tier: missing: the run has no job")):
            with self.subTest(what):
                world = World("home-next")
                change(world)
                lines = self.assert_refused(world, reason, args=self.ARGS)
                self.assertEqual(len(lines), 1, lines)

    def test_the_skipped_run_of_a_second_pull_request_of_the_branch_does_not_hide_the_one_that_ran_and_a_newer_one_that_ran_counts(self):
        world = World("home-next")
        world.add(a_run(6, workflow="quick.yml", conclusion="skipped", started="2026-01-03T00:00:00Z"), [a_job(61, "Quick tier", "skipped")])
        self.assertEqual(self.check(world, *self.ARGS)[0], 0)
        world.add(a_run(7, workflow="quick.yml", conclusion="failure", started="2026-01-04T00:00:00Z"), [a_job(71, "Quick tier", "failure")])
        self.assert_refused(world, r"Quick tier: the job concluded failure, not success \(run 7\)", args=self.ARGS)
        world.add(a_run(8, workflow="quick.yml", status="queued", conclusion=None, started="2026-01-05T00:00:00Z"), [])
        self.assert_refused(world, r"Quick tier: pending: the run is queued and has no such job yet \(run 8\)", args=self.ARGS)


class WhatItCannotTell(Rig):
    """Exit 2, never a yes."""

    def assert_cannot_tell(self, status, said, word):
        self.assertEqual(status, 2, said)
        self.assertIn(word, said)
        self.assertNotIn("OK:", said)
        self.assertNotIn("gh pr merge", said)

    def test_a_call_that_fails_whichever_it_is(self):
        full = World().answers()
        needed = [p for p in full if "quick.yml" not in p and not p.endswith("/13/annotations?per_page=100")]
        self.assertEqual(len(needed), 6, "the pull request, the runs, the jobs, the head of main and the two records: %s" % needed)
        for path in needed:
            with self.subTest(path):
                answers = copy.deepcopy(full)
                del answers[path]
                status, said, _ = self.check(World(), answers=answers)
                self.assert_cannot_tell(status, said, "CANNOT TELL: gh api %s failed: gh: Not Found (HTTP 404)" % path)

    def test_an_answer_that_is_not_json_or_not_of_the_shape_or_has_a_second_page(self):
        pulls = "repos/%s/pulls/%d" % (NAME, NUMBER)
        runs = "repos/%s/actions/workflows/ci.yml/runs?head_sha=%s&per_page=100" % (NAME, HEAD)
        jobs = "repos/%s/actions/runs/1/jobs?filter=latest&per_page=100" % NAME
        for path, answer, word in ((pulls, "<html>", "is not JSON"), (pulls, {"state": "open"}, "does not have the shape"), (pulls, [], "does not have the shape"),
                                   (pulls, dict(World().pull, head={"sha": "main"}), "is not a commit id"),
                                   (runs, {"total_count": 101, "workflow_runs": []}, "more than one page"),
                                   (jobs, {"total_count": 101, "jobs": World().jobs[1]}, "more than one page"),
                                   (jobs, {"total_count": 2, "jobs": [dict(a_job(11, "Tests"), check_run_url="x/y"), a_job(12, "Web images")]}, "no check run")):
            with self.subTest(word):
                answers = World().answers()
                answers[path] = answer
                status, said, _ = self.check(World(), answers=answers)
                self.assert_cannot_tell(status, said, word)

    def test_arguments_that_are_not_a_number_a_repository_or_a_branch_call_nothing(self):
        env = dict(os.environ, PATH=self.tmp.name + os.pathsep + os.environ["PATH"], FAKE_GH_LOG=os.path.join(self.tmp.name, "calls"))
        for args in (["0"], ["abc"], ["690/../1"], ["690", "--repo", "a/b/c"], ["690", "--repo", "a b/c"], ["690", "--base", ""], []):
            with self.subTest(args):
                done = subprocess.run([sys.executable, SCRIPT, *args], capture_output=True, text=True, env=env, timeout=60)
                self.assertEqual(done.returncode, 2, done.stdout + done.stderr)
        self.assertFalse(os.path.exists(os.path.join(self.tmp.name, "calls")))

    def test_a_machine_without_gh(self):
        env = dict(os.environ, PATH=os.path.join(self.tmp.name, "nothing"))
        done = subprocess.run([sys.executable, SCRIPT, "690"], capture_output=True, text=True, env=env, timeout=60)
        self.assert_cannot_tell(done.returncode, done.stdout, "CANNOT TELL: gh did not run")


@unittest.skipUnless(shutil.which("bash") and shutil.which("git") and os.name != "nt", "bash and git are needed")
class TheRecordThatTheWorkflowWrites(Rig):
    """The step "Record what this run tests", as ci.yml has it, run on a repository in which the checkout is the merge that GitHub makes for a pull request: what it prints is what the script reads."""

    STEP = "      - name: Record what this run tests"

    def script_of(self, job):
        steps = [s for s in Workflow(os.path.join(REPO, ".github", "workflows", "ci.yml")).steps_of(job) if s[0] == self.STEP]
        self.assertEqual(len(steps), 1, job)
        lines = steps[0]
        start = lines.index("        run: |") + 1
        return "\n".join(l[10:] for l in lines[start:] if l.startswith("          ")) + "\n"

    def repository(self):
        """(folder, main's commit, the head of the pull request): HEAD is the merge of the head into main"""
        folder = os.path.join(self.tmp.name, "repo")
        shutil.rmtree(folder, ignore_errors=True)
        os.makedirs(folder)
        env = dict(os.environ, GIT_AUTHOR_NAME="a", GIT_AUTHOR_EMAIL="a@invalid", GIT_COMMITTER_NAME="a", GIT_COMMITTER_EMAIL="a@invalid", GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")

        def git(*args):
            return subprocess.run(["git", "-C", folder, *args], capture_output=True, text=True, check=True, env=env).stdout.strip()

        git("init", "-q", "-b", "main")
        git("commit", "-q", "--allow-empty", "-m", "start")
        git("checkout", "-q", "-b", "branch")
        git("commit", "-q", "--allow-empty", "-m", "the change")
        head = git("rev-parse", "HEAD")
        git("checkout", "-q", "main")
        git("commit", "-q", "--allow-empty", "-m", "main moved on")
        main = git("rev-parse", "HEAD")
        git("checkout", "-q", "--detach")
        git("merge", "-q", "--no-ff", "-m", "the merge that is tested", head)
        return folder, main, head, git

    def run_step(self, script, folder, head):
        return subprocess.run(["bash", "--noprofile", "--norc", "-eo", "pipefail", "-c", script], cwd=folder, capture_output=True, text=True, env=dict(os.environ, PR_NUMBER=str(NUMBER), PR_HEAD_SHA=head))

    def test_both_jobs_write_the_record_that_the_script_reads(self):
        self.assertEqual(self.script_of("tests"), self.script_of("web"))
        folder, main, head, _ = self.repository()
        done = self.run_step(self.script_of("tests"), folder, head)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        printed = re.fullmatch(r"::notice title=([^:,]+)::(.*)\n", done.stdout)                 # (as GitHub reads a workflow command: the title and the message of the annotation)
        self.assertTrue(printed, done.stdout)
        world = World()
        for job in (11, 12):
            world.notes[job] = [{"title": printed.group(1), "message": printed.group(2).replace(head, HEAD).replace(main, MAIN), "annotation_level": "notice"}]
        self.assertEqual(printed.group(2), "pr=%d head=%s base=%s" % (NUMBER, head, main), "the base is the commit of main that the merge was made with, and not the commit that the branch started from")
        self.assertEqual(self.check(world)[0], 0)

    def test_a_checkout_that_is_not_the_merge_of_the_head_fails_the_job_and_writes_nothing(self):
        script = self.script_of("tests")
        folder, main, head, git = self.repository()
        for what, given, commit in (("another head", main, None), ("the head alone, as a run that checked out the branch", head, head), ("a commit with one parent", head, main)):
            with self.subTest(what):
                if commit:
                    git("checkout", "-q", "--detach", commit)
                done = self.run_step(script, folder, given)
                self.assertNotEqual(done.returncode, 0, done.stdout)
                self.assertNotIn("::notice", done.stdout)


if __name__ == "__main__":
    unittest.main()
