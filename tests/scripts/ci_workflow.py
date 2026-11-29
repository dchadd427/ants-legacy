"""What the tests of the CI workflow files share (tests/scripts/test_ci_workflow.py holds the public repository's workflow to its promises, tests/scripts/test_ci_workflow_private.py this
repository's own two: the live one and the one that is staged for the day it is made private). Not a test file: a workflow is read here, as text and, with PyYAML, as a document, and every check that does
not depend on which workflow it is runs here.

    Workflow(*paths)       one workflow file (the first of the paths that exists): .text, .lines, .job_ids(), .job_block(job), .steps_of(job), .step_of(job, needle), .run_blocks(), .code(), .doc
    problems_of_*(doc)     what is wrong with the legs, the names, the small jobs that carry the required names, the ctest calls, the light answers and the swallowed failures of a workflow, as a list of
                           sentences (none: nothing)
    evaluate, steps_that_run, aggregate_passes, job_runs    GitHub's own reading of a condition, a leg's steps and a small job's script, run here in the head and in bash
"""
import itertools
import json
import os
import re
import subprocess
import tempfile

try:
    import yaml
except ImportError:                                                                        # (macOS runners have no PyYAML: the text checks are the guard there)
    yaml = None

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))


def read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


class Workflow:
    """One workflow file, read as text; `.doc` is the parsed document (None without PyYAML), `.exists` says whether the tree has the file."""

    def __init__(self, *paths):
        self.path = next((p for p in paths if os.path.isfile(p)), paths[0])
        self.exists = os.path.isfile(self.path)
        self.text = read(self.path) if self.exists else ""
        self.lines = self.text.splitlines()
        self.doc = yaml.safe_load(self.text) if (yaml and self.exists) else None

    def job_ids(self):
        jobs_at = self.lines.index("jobs:")
        return [m.group(1) for l in self.lines[jobs_at + 1:] for m in [re.match(r"^  ([a-z0-9_-]+):\s*$", l)] if m]

    def job_block(self, job_id):
        """The lines of one job (from `  job_id:` to the next job or the end)."""
        start = next(i for i, l in enumerate(self.lines) if l == "  %s:" % job_id)
        end = next((i for i in range(start + 1, len(self.lines)) if re.match(r"^  [a-z0-9_-]+:\s*$", self.lines[i])), len(self.lines))
        return self.lines[start:end]

    def head(self):
        """The text before `jobs:` (the triggers, the concurrency, the permissions, the environment)."""
        return "\n".join(self.lines[:self.lines.index("jobs:")])

    def code(self):
        """The lines that are not comments."""
        return "\n".join(l for l in self.lines if not l.lstrip().startswith("#"))

    def steps_of(self, job):
        """[the lines of each step] of a job (a step begins with `      - ` at six blanks)"""
        block = self.job_block(job)
        starts = [i for i, l in enumerate(block) if re.match(r"^      - ", l)] + [len(block)]
        return [block[a:b] for a, b in zip(starts, starts[1:])]

    def step_of(self, job, needle):
        """(the name, the shell script) of the step of `job` whose text holds `needle`; the script is what `run: |` holds, as GitHub writes it to a file."""
        block = self.job_block(job)
        starts = [i for i, l in enumerate(block) if re.match(r"^      - name: ", l)] + [len(block)]
        for first, end in zip(starts, starts[1:]):
            step = block[first:end]
            if any(needle in l for l in step):
                run_at = next(i for i, l in enumerate(step) if re.match(r"^        run: \|\s*$", l))
                return step[0].split("name: ", 1)[1], "\n".join(l[10:] for l in step[run_at + 1:]).rstrip() + "\n"
        raise AssertionError("%s: no step holds `%s`" % (job, needle))

    def run_blocks(self):
        """[(job, the lines of the script)] of every `run:` of the workflow (a one-line `run: x` or the lines of a `run: |` block)"""
        found = []
        for job in self.job_ids():
            block = self.job_block(job)
            for i, line in enumerate(block):
                m = re.match(r"^(\s+)(?:- )?run: (.*)$", line)
                if not m:
                    continue
                if m.group(2).strip() in ("|", ">", "|-"):
                    body = []
                    for follow in block[i + 1:]:
                        if follow.strip() and len(follow) - len(follow.lstrip()) <= len(m.group(1)):
                            break
                        body.append(follow)
                    found.append((job, body))
                else:
                    found.append((job, [m.group(2)]))
        return found


def step_title(step):
    return next(l.strip() for l in step if "name: " in l or "uses: " in l)


def step_if(step):
    return next((l.split("if: ", 1)[1] for l in step if re.match(r"^        if: ", l) or re.match(r"^      - if: ", l)), None)


def function_of(script, name):
    """The text of a shell function of a script (from `name() {` to the closing brace at the start of a line)."""
    start = script.index("\n%s() {\n" % name) + 1
    return script[start:script.index("\n}\n", start) + 3]


def checkouts_that_keep_credentials(text):
    """The lines of the `actions/checkout` steps of a workflow that do not say `persist-credentials: false` in their own `with` block."""
    lines = text.splitlines()
    found = []
    for i, line in enumerate(lines):
        if re.match(r"^\s+- uses: actions/checkout@", line):
            indent = len(line) - len(line.lstrip())
            step = []
            for later in lines[i + 1:]:
                if later.strip() and len(later) - len(later.lstrip()) <= indent:
                    break
                step.append(later.strip())
            if "persist-credentials: false" not in step:
                found.append(i + 1)
    return found


# ---- the legs of the test jobs, run in the head ---------------------------------------------------------------------------------------------------------------------------------------------
# What a typo does: a step of a leg that asks for `matrix.part == 'ctest-longg'` never runs, and the leg passes with no test run; two legs that name their log artifact alike make the upload
# of the second fail; a renamed step id makes every test step wait for a build that "is not there". None of that fails a job, so it is found here, in the file, before a run shows it (or not).

RESULTS = ("success", "failure", "cancelled", "skipped")
TEST_COMMAND = re.compile(r"\bctest\b|--selftest|\be2e_runner|test_start_game\.sh|test_ants_server\.sh|run_python_tests\.py|check_version_consistency\.py|\bweb_check\.sh|\bdry_run\.sh|\brun_tests\.sh")
EXPRESSION_TOKEN = re.compile(r"&&|\|\||==|!=|!|\(|\)|'(?:[^']|'')*'|[A-Za-z_][\w.\-]*\(\)|[A-Za-z_][\w.\-]*|\S")


def truthy(value):
    return value not in (False, None, "", 0)


def evaluate(expression, lookup, status="success"):
    """The value of an expression of the workflow, in the part of GitHub's language that the workflows use: ||, &&, !, ==, != (strings are equal without regard to case), strings, the status functions
    (`status` is that of the job so far) and the contexts, which `lookup(path)` gives (it raises for a reference that is nothing). `${{ }}` around the expression is taken off."""
    text = expression.strip()
    if text.startswith("${{") and text.endswith("}}"):
        text = text[3:-2]
    tokens = EXPRESSION_TOKEN.findall(text)
    at = [0]

    def peek():
        return tokens[at[0]] if at[0] < len(tokens) else None

    def take():
        at[0] += 1
        return tokens[at[0] - 1]

    def primary():
        token = take()
        if token == "(":
            value = disjunction()
            if take() != ")":
                raise ValueError("a bracket is not closed: " + expression)
            return value
        if token.startswith("'"):
            return token[1:-1].replace("''", "'")
        if token.endswith("()"):
            return {"always": True, "success": status == "success", "failure": status == "failure", "cancelled": status == "cancelled"}[token[:-2]]
        return lookup(token)

    def unary():
        if peek() == "!":
            take()
            return not truthy(unary())
        return primary()

    def comparison():
        left = unary()
        if peek() in ("==", "!="):
            operator = take()
            equal = str(left).lower() == str(unary()).lower()
            return equal if operator == "==" else not equal
        return left

    def conjunction():
        value = comparison()
        while peek() == "&&":
            take()
            right = comparison()
            value = right if truthy(value) else value
        return value

    def disjunction():
        value = conjunction()
        while peek() == "||":
            take()
            right = conjunction()
            value = value if truthy(value) else right
        return value

    value = disjunction()
    if peek() is not None:
        raise ValueError("something is left over: " + expression)
    return value


def expand(template, leg):
    """A name with `${{ matrix.KEY }}` in it, for one leg (a reference to anything else is an error)"""
    def one(match):
        path = match.group(1)
        if not path.startswith("matrix.") or path[len("matrix."):] not in leg:
            raise KeyError("%s: no such value in the leg %s" % (path, sorted(leg)))
        return str(leg[path[len("matrix."):]])
    return re.sub(r"\$\{\{\s*([^}]*?)\s*\}\}", one, str(template))


def legs_of(job):
    """The legs of a job: the dictionaries of its matrix, [{}] for a job without one (every matrix is a plain list: the test at the top forbids an expression that chooses it)."""
    include = (job.get("strategy") or {}).get("matrix", {}).get("include")
    if include is None:
        return [{}]
    return include


def steps_that_run(job, leg, light="", status="success"):
    """[the steps of the job that run for this leg], as GitHub decides it when every step that runs succeeds: the condition of a step is evaluated with the conclusions of the steps before it
    (a step that is skipped has the conclusion `skipped`); `light` is what the first job said (needs.changes.outputs.light)."""
    conclusions, ran = {}, []

    def lookup(path):
        parts = path.split(".")
        if parts[0] == "matrix" and len(parts) == 2 and parts[1] in leg:
            return leg[parts[1]]
        if parts[0] == "steps" and len(parts) == 3 and parts[2] == "conclusion" and parts[1] in conclusions:
            return conclusions[parts[1]]
        if parts[0] == "steps" and len(parts) >= 4 and parts[2] == "outputs" and parts[1] in conclusions:
            return ""                                                                          # (an output that the step did not set)
        if path == "needs.changes.outputs.light":
            return light
        raise KeyError("%s: nothing of this leg or of the steps before this one" % path)

    for step in job["steps"]:
        does = truthy(evaluate(str(step.get("if", "success()")), lookup, status))
        if "id" in step:
            conclusions[step["id"]] = "success" if does else "skipped"
        if does:
            ran.append(step)
    return ran


def is_test_step(step):
    return bool(TEST_COMMAND.search(str(step.get("run", ""))))


def title(step):
    return step.get("name") or step.get("uses")


def problems_of_the_legs(doc, test_jobs=("linux_tests", "macos_tests", "windows_tests")):
    """What is wrong with the legs of the test jobs, as a list of sentences (none: nothing). The legs of windows_tests are the parts once for each compiler (`os`)."""
    problems = []
    for job_id in test_jobs:
        job = doc["jobs"][job_id]
        legs = legs_of(job)
        parts = {leg["part"] for leg in legs}
        runners = len({leg.get("os") for leg in legs})                                         # (a part is one leg, or one for each compiler)
        for key in ("id", "name"):
            values = [leg.get(key) for leg in legs]
            if None in values or len(set(values)) != len(values):
                problems.append("%s: the legs do not each have their own %s: %s" % (job_id, key, values))
        before = set()
        for step in job["steps"]:
            condition = str(step.get("if", ""))
            for part in re.findall(r"matrix\.part\s*[=!]=\s*'([^']*)'", condition):
                if part not in parts:
                    problems.append("%s: %r asks for the part %r, which no leg has (%s)" % (job_id, title(step), part, sorted(parts)))
            for other in re.findall(r"\bsteps\.([A-Za-z0-9_-]+)\.", condition):
                if other not in before:
                    problems.append("%s: %r asks for the step %r, which is not before it" % (job_id, title(step), other))
            before.add(step.get("id"))
        running = {}
        for leg in legs:
            try:
                running[leg["id"]] = steps_that_run(job, leg)
            except (KeyError, ValueError) as error:
                problems.append("%s: the leg %s: %s" % (job_id, leg["id"], error))
                continue
            tests = [step for step in running[leg["id"]] if is_test_step(step)]
            if not tests:
                problems.append("%s: the leg %s runs no test, so it passes with nothing tested" % (job_id, leg["id"]))
            if len([step for step in tests if re.search(r"\bctest\b", step["run"])]) > 1:
                problems.append("%s: the leg %s runs ctest twice" % (job_id, leg["id"]))
            for step in running[leg["id"]]:
                for key in re.findall(r"matrix\.(\w+)", json.dumps(step)):
                    if key not in leg:
                        problems.append("%s: %r uses matrix.%s, which the leg %s does not have" % (job_id, title(step), key, leg["id"]))
        for step in job["steps"]:
            if not is_test_step(step):
                continue
            where = [leg for leg in legs if any(step is s for s in running.get(leg["id"], []))]
            if not where:
                problems.append("%s: the test step %r runs in no leg" % (job_id, title(step)))
            elif len({leg["part"] for leg in where}) != 1:
                problems.append("%s: the test step %r runs in the legs of more than one part" % (job_id, title(step)))
            elif re.search(r"\bctest\b", step["run"]) and len(where) != runners:
                problems.append("%s: the ctest step %r runs in %d legs (each part of ctest is %d leg(s))" % (job_id, title(step), len(where), runners))
        selected = {leg["part"] for leg in legs if any(is_test_step(step) for step in running.get(leg["id"], []))}
        if selected != parts:
            problems.append("%s: no test step is selected by the part(s) %s" % (job_id, sorted(parts - selected)))
    return problems


def problems_of_the_names(doc, required):
    """What is wrong with the names of the checks and of the log artifacts: each exists once, and the required names are each reported once (for a pull request)."""
    problems, checks, artifacts = [], [], []
    for job_id, job in doc["jobs"].items():
        for leg in legs_of(job):
            try:
                checks.append(expand(job.get("name", job_id), leg))
            except KeyError as error:
                problems.append("%s: %s" % (job_id, error))
            for step in job.get("steps", []):
                if str(step.get("uses", "")).startswith("actions/upload-artifact@"):
                    try:
                        artifacts.append(expand(step["with"]["name"], leg))
                    except KeyError as error:
                        problems.append("%s: %s" % (job_id, error))
    for name in sorted(set(n for n in checks if checks.count(n) > 1)):
        problems.append("two checks are named %r" % name)
    for name in required:
        if checks.count(name) != 1:
            problems.append("the required check %r is reported %d times" % (name, checks.count(name)))
    for name in sorted(set(n for n in artifacts if artifacts.count(n) > 1)):
        problems.append("two legs upload the artifact %r (the second upload fails)" % name)
    if not artifacts:
        problems.append("no artifact of logs")
    return problems


def problems_of_the_aggregates(doc, aggregates, systems=("linux", "macos")):
    """The small jobs that carry the required names (`aggregates`: {the small job: ([the jobs behind it], whether the light answer may skip them)}): each needs the first job (when the
    workflow has one) and every job behind it, looks at the result of each, and runs whatever they did."""
    problems = []
    first = ["changes"] if "changes" in doc["jobs"] else []
    for job, (behind, _) in aggregates.items():
        needs = doc["jobs"][job].get("needs", [])
        needs = [needs] if isinstance(needs, str) else list(needs)
        if sorted(needs) != sorted(first + behind):
            problems.append("%s: needs %s, but it stands for %s and the first job" % (job, needs, behind))
        text = json.dumps(doc["jobs"][job]["steps"])
        for leg in first + behind:
            if "needs.%s.result" % leg not in text:
                problems.append("%s: the result of %s is not looked at" % (job, leg))
        if "always()" not in str(doc["jobs"][job].get("if", "")):
            problems.append("%s: runs only when its needs passed (a skipped job counts as passing)" % job)
    # the jobs of a system are all behind its name
    for system in systems:
        jobs = [j for j in doc["jobs"] if j.startswith(system + "_")]
        if sorted(jobs) != sorted(aggregates[system][0]):
            problems.append("%s: the jobs of its system are %s" % (system, jobs))
    for job in doc["jobs"]:
        if job.startswith("windows_") and job != "windows_tests" and job not in aggregates:
            problems.append("%s: a Windows job that no required name stands for" % job)
    return problems


def aggregate_passes(doc, job, changes, light, results):
    """Whether the small job `job` passes (its script run in bash as GitHub runs it) when the first job has the result `changes` and says `light`, and the jobs behind it have `results`
    ({job: result}). KeyError for a variable of its step that the context does not give."""
    step = doc["jobs"][job]["steps"][0]
    env = {}
    for name, value in step["env"].items():
        m = re.fullmatch(r"\$\{\{ needs\.([a-z0-9_]+)\.result \}\}", str(value))
        if m:
            env[name] = changes if m.group(1) == "changes" else results[m.group(1)]
        elif value == "${{ needs.changes.outputs.light }}":
            env[name] = light
        else:
            raise KeyError("%s: %s" % (name, value))
    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, "step.sh")
        with open(path, "w", encoding="utf-8") as f:
            f.write(step["run"])
        done = subprocess.run(["bash", "--noprofile", "--norc", "-eo", "pipefail", path], env=dict(os.environ, **env), capture_output=True, text=True)
    return done.returncode == 0


def problems_of_how_the_aggregates_decide(doc, aggregates, thorough=True):
    """Every combination of the first job's result (success, failure, cancelled, skipped, none), its answer (true, false, none) and the results of the jobs behind the name: the small job passes
    for exactly these: the first job succeeded and (every job behind it succeeded, or the name may be skipped, the answer is `true` and every job behind it was skipped). A workflow with no first
    job (`changes`) has its small jobs look at the jobs behind them only."""
    problems = []
    first = "changes" in doc["jobs"]
    for job, (behind, may_skip) in aggregates.items():
        for changes in ((RESULTS + ("",)) if thorough else ("success", "failure")) if first else ("success",):
            for light in ("true", "false", "") if first else ("",):
                for combination in itertools.product((RESULTS + ("",)) if thorough else ("success", "failure", "skipped"), repeat=len(behind)):
                    results = dict(zip(behind, combination))
                    expected = changes == "success" and (all(r == "success" for r in combination) or (may_skip and light == "true" and all(r == "skipped" for r in combination)))
                    try:
                        got = aggregate_passes(doc, job, changes, light, results)
                    except KeyError as error:
                        return problems + ["%s: %s" % (job, error)]
                    if got != expected:
                        problems.append("%s %s when the first job is %r (%r) and the jobs behind it are %s" % (job, "passes" if got else "fails", changes, light, results))
    return problems


def job_runs(doc, job_id, light, changes="success", event="pull_request"):
    """Whether the job runs, by its job-level `if`, when the first job has the result `changes` and says `light` (for a job whose only need is the first job, or one with `always()`)"""
    job = doc["jobs"][job_id]
    needs = job.get("needs", [])
    needs = [needs] if isinstance(needs, str) else needs
    status = "success" if changes == "success" or "changes" not in needs else "failure"        # (the status of a job whose need did not succeed)

    def lookup(path):
        return {"needs.changes.outputs.light": light, "needs.changes.result": changes, "github.event_name": event, "github.ref": "refs/pull/1/merge"}[path]
    return truthy(evaluate(str(job.get("if", "success()")), lookup, status))


def problems_of_the_light_checks(doc):
    """What the first job's answer does, for what it can say: light (the macOS and Windows legs are skipped and their small jobs say so), not light (everything runs), nothing (the job failed: no
    leg of macOS or Windows runs, and the small jobs run to fail; the legs that do not depend on it run). The small jobs and the other legs run for every answer."""
    problems = []
    jobs = list(doc["jobs"])
    for light, changes in (("true", "success"), ("false", "success"), ("", "failure"), ("", "cancelled"), ("", "skipped")):
        said = "%r with the result %s" % (light, changes)
        for job_id in ("macos_tests", "windows_tests"):
            expected = changes == "success" and light != "true"
            if job_runs(doc, job_id, light, changes) != expected:
                problems.append("%s %s when the first job says %s" % (job_id, "is skipped" if expected else "runs", said))
        for job_id in [j for j in jobs if j not in ("macos_tests", "windows_tests")]:
            if not job_runs(doc, job_id, light, changes):
                problems.append("%s is skipped when the first job says %s" % (job_id, said))
    windows, tests_of = doc["jobs"]["windows_tests"], {}
    for leg in legs_of(windows):
        tests_of.setdefault(leg["os"], []).extend(str(step["run"]) for step in steps_that_run(windows, leg, "false") if is_test_step(step))
        if str(windows["runs-on"]) != "${{ matrix.os }}":
            problems.append("windows %s: it runs on %s" % (leg["name"], windows["runs-on"]))
    for os_name, runs in tests_of.items():                          # (the two halves of a compiler together run its three kinds of test: ctest twice, the tool self-tests, the E2E runner)
        kinds = (len([r for r in runs if re.search(r"\bctest\b", r)]), len([r for r in runs if "--selftest" in r]), len([r for r in runs if "e2e_runner" in r]))
        if kinds != (2, 1, 1) or len(runs) != 4:
            problems.append("windows %s: its two halves must run ctest twice, the tool self-tests and the E2E runner, once each: %s" % (os_name, runs))
    return problems


def problems_of_ctest(doc):
    """A ctest that finds no test passes: every call has --no-tests=error (a renamed test, a filter that matches nothing)."""
    problems = []
    for job_id, job in doc["jobs"].items():
        for step in job.get("steps", []):
            for line in str(step.get("run", "")).splitlines():
                if re.search(r"\bctest\b", line) and "--no-tests=error" not in line:
                    problems.append("%s: %r: a ctest without --no-tests=error: %s" % (job_id, title(step), line.strip()))
    return problems


# The only lines of a script that may end in `|| true` on purpose (a version banner, and the statistics and the stop of the compiler cache: they report, they test nothing)
MAY_END_IN_TRUE = ("cl 2>&1 | head -1 || true", "sccache --show-stats || true", "sccache --stop-server || true")
# The only step that has a shell of its own: PowerShell, for a download whose checksum is compared (the step throws), and it runs no test
STEPS_WITH_A_SHELL = {"Install sccache 0.14.0": "pwsh"}
SWALLOWS = re.compile(r"\|\|\s*(true|:|echo\b|printf\b|exit\s+0)(\s|;|$)|;\s*(true|:)\s*$|&&\s*(echo|printf|true|:)(\s|;|$)")
ERREXIT_OFF = re.compile(r"\bset\s+(\+\w*e\w*\b|\+o\s+errexit\b)")
NOT_A_PLAIN_COMMAND = re.compile(r"^(if|elif|while|until)\b|^!")


def problems_of_swallowed_failures(doc, aggregates):
    """A failure that cannot fail anything. In the workflow: a default shell that is not bash (GitHub's bash stops at the first failure); in a job: `continue-on-error`; in a step:
    `continue-on-error`, a shell of its own (one without `-e` goes on after a failure), and, on the single step of a small job that carries a required name, an `if` (a skipped step leaves the
    name green for every result). In a script of bash (every line of every `run` of every job: the legs, the web legs, the small jobs): `|| true`, `|| :`, `; true`, `|| echo ...`, `|| exit 0`,
    `&& echo ...` (a failure inside `&&` does not stop bash), a test command or a check under `if`, `while` or a leading `!`, `set +e` and `set +o errexit`; and a script that keeps a status
    (`status=0`) and does not end by exiting with it or has a test command that does not set it, or that sets a status and has no `status=0` and `exit $status`."""
    problems = []
    if (doc.get("defaults") or {}).get("run", {}).get("shell") != "bash":
        problems.append("the workflow does not pin its default shell to bash")
    for job_id, job in doc["jobs"].items():
        if "continue-on-error" in job:
            problems.append("%s: continue-on-error on the job" % job_id)
        if "defaults" in job:
            problems.append("%s: defaults of its own (a shell?)" % job_id)
        if job_id in aggregates:
            for step in job.get("steps", []):
                for key in ("if", "shell"):
                    if key in step:
                        problems.append("%s: the step %r has `%s` (a skipped step leaves the name green, a shell of its own may not stop on error)" % (job_id, title(step), key))
        for step in job.get("steps", []):
            if "continue-on-error" in step:
                problems.append("%s: %r has continue-on-error" % (job_id, title(step)))
            if "shell" in step and STEPS_WITH_A_SHELL.get(title(step)) != step["shell"]:
                problems.append("%s: %r has a shell of its own: %s" % (job_id, title(step), step["shell"]))
            if "shell" in step:
                continue                                                                       # (not a script of bash)
            script = str(step.get("run", ""))
            lines = [l.strip() for l in script.splitlines() if l.strip() and not l.strip().startswith("#")]
            if ERREXIT_OFF.search(script):
                problems.append("%s: %r turns the exit on error off" % (job_id, title(step)))
            for line in lines:
                if SWALLOWS.search(line) and not line.endswith(MAY_END_IN_TRUE):
                    problems.append("%s: %r swallows a failure: %s" % (job_id, title(step), line))
                if NOT_A_PLAIN_COMMAND.search(line):
                    problems.append("%s: %r tests under `if`, `while` or `!`, which the shell does not stop on: %s" % (job_id, title(step), line))
            tests = [l for l in lines if TEST_COMMAND.search(l)]
            if re.search(r"\bstatus=", script) and "status=0" not in lines:
                problems.append("%s: %r sets a status and does not start it with `status=0`" % (job_id, title(step)))
            if re.search(r"\bstatus=", script) and lines[-1] != "exit $status":
                problems.append("%s: %r keeps a status and does not end with `exit $status`" % (job_id, title(step)))
            if "status=0" in lines:
                for line in tests:
                    if "status=1" not in line:
                        problems.append("%s: %r runs a test command that does not set the status: %s" % (job_id, title(step), line))
    return problems
