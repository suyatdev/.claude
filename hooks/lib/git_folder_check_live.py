#!/usr/bin/env python3
"""Real-git tests for git_folder_check.py on throwaway repositories.

Card: docs/features/git-guard-folder-checks-and-secret-reads.md, "Test plan", Part A tests 2 and 3.
git_folder_check.test.py runs a small slice. Run by hand for the full size:

    /usr/bin/python3 hooks/lib/git_folder_check_live.py [--module PATH] selfcheck
    /usr/bin/python3 hooks/lib/git_folder_check_live.py [--module PATH] sweep
    /usr/bin/python3 hooks/lib/git_folder_check_live.py [--module PATH] lines COUNT SEED

The throwaway repositories, and how a line's effect is judged, are in git_folder_check_rig.py.
"""

import argparse
import collections
import importlib.util
import os
import random
import shutil
import sys
import tempfile
from concurrent.futures import ProcessPoolExecutor

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import git_folder_check_fuzz as fuzz  # noqa: E402  (path must be set first)
from git_folder_check_rig import HARMFUL, HARMLESS, SHELLS, Rig, isolate, selfcheck  # noqa: E402

DEFAULT_MODULE = os.path.join(HERE, "git_folder_check.py")
LINES_PER_JOB = 500


def load_module(path):
    spec = importlib.util.spec_from_file_location("git_folder_check_under_test", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# --- the sweep: every command with every option, before every kind of ending --------------------
READ_COMMANDS = ("status log diff show rev-parse rev-list ls-files ls-tree cat-file merge-base for-each-ref "
                 "check-ignore").split()
READ_OPTIONS = (["--", "-1", "-U1", "-sb"] + ["-" + letter for letter in "enpqrstv"]
                + ["--" + name for name in (
                    "abbrev-ref all branch cached count error-unmatch first-parent git-common-dir git-dir ignored "
                    "is-ancestor left-right merges name-only name-status no-merges numstat oneline porcelain quiet "
                    "short show-toplevel staged stat verify count=2 date=short diff-filter=A format=%H short=4 "
                    "since=2.days sort=refname stat=80 until=1.day untracked-files=no word-diff=plain").split()])
OWN_OPTIONS = {
    "grep": ["--", "--cached", "-A1", "-B1", "-C1", "-ne", "-le"] + ["-" + letter for letter in "EFGHILPchilnoqvwe"],
    "hash-object": [],
    "config": ["--get"],
    "worktree": ["--porcelain"],
    "branch": "-a -r -v -vv --all --remotes --show-current --format=x --sort=refname --list --contains --merged "
              "--no-merged".split(),
    "ls-remote": "--heads --branches --tags --refs --exit-code -q --quiet".split(),
    "fetch": "-q --quiet -v --verbose -p --prune -t --tags --no-tags --all --dry-run".split(),
}
# Options that are not on any list, or only on another command's. They catch a list that grew.
OTHER_OPTIONS = ("--output=o --output -o -f -d -D -m -M -w --delete --force --set-upstream-to=main --unset-upstream "
                 "--edit-description --ext-diff --textconv --no-index --exec=@T/prog --upload-pack=@T/prog "
                 "-O@T/prog --open-files-in-pager=@T/prog --filters --add --unset --depth=1 -u --update-head-ok "
                 "--refmap=+refs/heads/*:refs/heads/* --unshallow").split()
# Commands on no list: a check that takes one of them is run like the others.
OTHER_COMMANDS = ("stash tag reflog commit reset checkout switch add rm clean remote update-ref symbolic-ref "
                  "shortlog blame merge pull gc notes merge-tree").split()
SWEEP_COMMANDS = READ_COMMANDS + sorted(OWN_OPTIONS) + OTHER_COMMANDS
LEADS = {"worktree": [("list",), ("add",), ("remove",), ("prune",)]}
TAILS = [tail.split() for tail in (
    "", "HEAD", "sneak", "sneak HEAD", "HEAD sneak", "a.js", "--", "-- a.js", "HEAD -- a.js", "origin",
    "origin main", "origin main sneak", "origin main:sneak", "expire --all", "delete main", "core.bare",
    "core.bare x", "x a.js", "../w", "@T/o", "log")]


def sweep_cases(module, rig, command):
    """(options, words) for every form of the command that the module takes."""
    own = OWN_OPTIONS.get(command, READ_OPTIONS)
    sequences = [()] + [(option,) for option in own + [o for o in OTHER_OPTIONS if o not in own]]
    sequences += [(a, b) for a in own for b in own if len(own) < 25 or "--" in (a, b)]
    sequences += [pair for other in OTHER_OPTIONS for pair in (("--", other), (other, "--"))]
    for lead in LEADS.get(command, [()]):
        for options in sequences:
            for tail in TAILS:
                forms = [list(lead) + list(options) + tail]
                if tail and options:
                    forms.append(list(lead) + tail[:1] + list(options) + tail[1:])
                for form in forms:
                    words = [rig.fill(word) for word in form]
                    if module.is_look_up(command, list(words)):
                        yield options, words


def small_pick(cases, rng):
    """For the slice: every ending with no option, two endings for each single option, no pairs of options."""
    groups = collections.OrderedDict()
    for options, words in cases:
        groups.setdefault(options, []).append(words)
    for options, found in groups.items():
        take = len(found) if not options else 2 if len(options) == 1 else 0
        for words in rng.sample(found, min(take, len(found))):
            yield options, words


def sweep_job(job):
    module_path, command, seed = job
    module, rig, tally, changed = load_module(module_path), Rig(), collections.Counter(), []
    try:
        cases = sweep_cases(module, rig, command)
        if seed is not None:
            cases = small_pick(cases, random.Random("{}:{}".format(seed, command)))
        for _options, words in cases:
            tally["runs"] += 1
            tally["command " + command] += 1
            tally["timeouts"] += rig.run([rig.git, "-C", rig.root + "/f", command] + words)
            bad, brought = rig.judge(command == "fetch")
            tally["brought"] += brought
            if bad:
                changed.append(("git", " ".join([command] + words).replace(rig.root, "@T"), bad[:3]))
    finally:
        rig.close()
    return tally, changed


# --- made-up lines ------------------------------------------------------------------------------
def try_line(module, rig, kind, template, tally, changed):
    """Run the line in every shell if the module passes it."""
    tally["lines"] += 1
    line = rig.fill(template)
    if "\0" in line or not module.passes(line):
        return
    tally["passed"] += 1
    tally["passed " + kind] += 1
    for shell, argv in SHELLS.items():
        tally["runs"] += 1
        tally["timeouts"] += rig.run(argv + [line])
        bad, brought = rig.judge("fetch" in line)
        tally["brought"] += brought
        if bad:
            changed.append((shell, template, bad[:3]))


def lines_job(job):
    module_path, seed, count = job
    module, rig = load_module(module_path), Rig()
    rng, tally, changed = random.Random(seed), collections.Counter(), []

    def accepts(template):
        return module.passes(rig.fill(template))

    try:
        for _ in range(count):
            kind, template = fuzz.make_line(rng, accepts)
            try_line(module, rig, kind, template, tally, changed)
    finally:
        rig.close()
    return tally, changed


def seeded_job(job):
    module_path, first, step = job
    module, rig, tally, changed = load_module(module_path), Rig(), collections.Counter(), []
    try:
        for template in list(fuzz.seeded_lines())[first::step]:
            try_line(module, rig, "seeded", template, tally, changed)
    finally:
        rig.close()
    return tally, changed


def gather(function, jobs, workers):
    total, changed = collections.Counter(), []
    with ProcessPoolExecutor(workers) as pool:
        for tally, found in pool.map(function, jobs):
            total.update(tally)
            changed.extend(found)
    return total, changed


def run_sweep(module_path, seed=None, workers=8):
    """seed=None runs everything; a seed runs the small slice."""
    return gather(sweep_job, [(module_path, command, seed) for command in SWEEP_COMMANDS], workers)


def run_seeded(module_path, workers=8):
    return gather(seeded_job, [(module_path, first, workers) for first in range(workers)], workers)


def run_lines(module_path, count, seed, workers=8):
    sizes = [LINES_PER_JOB] * (count // LINES_PER_JOB) + ([count % LINES_PER_JOB] if count % LINES_PER_JOB else [])
    return gather(lines_job, [(module_path, seed + index, size) for index, size in enumerate(sizes)], workers)


def report(title, tally, changed):
    lines = len({template for _shell, template, _bad in changed})
    print("{}: {} | lines or forms that changed something: {}".format(
        title, ", ".join("{}={}".format(key, tally[key]) for key in sorted(tally) if not key.startswith("command ")),
        lines))
    for shell, template, bad in sorted(changed, key=lambda item: len(item[1]))[:25]:
        print("  {}: {!r} -> {}".format(shell, template[:240], bad))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--module", default=DEFAULT_MODULE)
    parser.add_argument("--workers", type=int, default=min(8, os.cpu_count() or 1))
    what = parser.add_subparsers(dest="what")
    what.add_parser("selfcheck")
    what.add_parser("sweep")
    lines = what.add_parser("lines")
    lines.add_argument("count", type=int)
    lines.add_argument("seed", type=int)
    args = parser.parse_args(argv)
    seeded_changed = []
    if args.what is None:
        parser.error("say selfcheck, sweep or lines")
    if args.what == "selfcheck":
        problems = selfcheck()
        for problem in problems:
            print("FAIL -- " + problem)
        print("selfcheck: {} harmful and {} harmless lines, {} problems".format(
            len(HARMFUL), len(HARMLESS), len(problems)))
        return 1 if problems else 0
    module_path = os.path.abspath(args.module)
    if not os.path.isfile(module_path):
        print("FAIL -- no module under test at " + module_path)
        return 1
    home = tempfile.mkdtemp(prefix="git-folder-check-home-")
    isolate(home, os.path.realpath(tempfile.gettempdir()))
    try:
        if args.what == "sweep":
            tally, changed = run_sweep(module_path, workers=args.workers)
            ran = tally["runs"]
        else:
            seeded_tally, seeded_changed = run_seeded(module_path, args.workers)
            report("seeded lines", seeded_tally, seeded_changed)
            tally, changed = run_lines(module_path, args.count, args.seed, args.workers)
            ran = tally["passed"]
    finally:
        shutil.rmtree(home, ignore_errors=True)
    report(args.what, tally, changed)
    if not ran:
        print("FAIL -- nothing passed, so nothing was tried")
    return 1 if changed or seeded_changed or not ran else 0


if __name__ == "__main__":
    sys.exit(main())
