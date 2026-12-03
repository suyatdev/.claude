"""G1 and G4 (docs/features/treko-ledger.spec.md, section 11 "G. Runs, ids, Delete"): the Ledger's
run ids (section 8.1) and the list rows it shows (sections 3.3 and 8.3), in `ledger_state.py`.

Names are fixed by card decision D41: `run_id(directory, repo, branch, worktree)` and
`run_rows(runs, hidden)`. Directory canonicalising (`expanduser`, then `realpath`, section 3.4)
stays with the caller, so `run_id` takes a canonical directory and the id tests canonicalise those
spellings themselves, on a real symlink under `tmp_path`. A worktree is the exception: section 8.1
has `run_id` canonicalise it the same way when it contains `/` or starts with `~`, and use it as
given otherwise. The name, dir and label formulas of section 8.1 are in `test_ledger_names.py`.

A row figure is derived from one key of the run. When the run lacks that key the figure is the string
"—", never None and never 0 (D41, section 8.3); a key that is present but empty gives a real 0.
Most fixtures below are built so that the shortcut a careless implementation would take gives a
different number, and the test asserts that the shortcut differs before it asserts the answer.

Run:  see section 15 of the spec (the pinned `uv run ... pytest` command).
"""

import copy
import hashlib
import json
import os
import re
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import ledger_jobs  # noqa: E402
import ledger_routes  # noqa: E402
import ledger_state  # noqa: E402  — path shim above must run first
import store  # noqa: E402
from test_ledger_accept import fake_scan, make_ledger, snap, untouched, writes  # noqa: E402,F401  (`writes` is a fixture)
from test_ledger_accept_server import SAMPLE_RUNS, Runner, boot, config, post  # noqa: E402,F401  (`boot` is a fixture)
from test_ledger_edits import server_doc  # noqa: E402
from test_ledger_runner import OLDER, run_to_end, world  # noqa: E402,F401  (`world` is a fixture)
from test_ledger_shutdown import ClosesAtLaunch  # noqa: E402

DASH = "—"  # U+2014, the character the analyzer writes for "no worktree" (cards.NO_VALUE)
UNREADABLE = "?/?"  # a card whose checklist cannot be parsed (analyze.py:47)
FIGURES = ("repos", "branches", "worktrees", "features", "tasksDone", "tasksTotal",
           "unreadableCards")
ID_PATTERN = re.compile(r"r[0-9a-f]{16}")

# sha256 of the section 8.1 text, computed outside Python:  printf '%s' '<text>' | shasum -a 256
PINNED_IDS = (
    (("/Users/x/dev", "memsearch", "", ""), "re768e05cbfa1af82"),
    (("/Users/x/dev", "", "", ""), "r5617c2701fd6955f"),
    (("/Users/x/café", "", "", ""), "r6824773012d9ec13"),
    (("/Users/x/dev", "", "", "wt-a"), "r3b556264279d94c8"),  # a bare worktree name, as given
)
DIR = "/Users/x/dev"  # a directory already canonical: run_id does not touch it


def recipe_digest(fields, ensure_ascii):
    text = json.dumps(list(fields), ensure_ascii=ensure_ascii, separators=(",", ":"))
    return "r" + hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def canonical(path):
    """What the caller does before `run_id` (section 3.4)."""
    return os.path.realpath(os.path.expanduser(path))


def rid(directory, repo="", branch="", worktree=""):
    return ledger_state.run_id(directory, repo, branch, worktree)


# ---------------------------------------------------------------- G1: ids

def test_an_id_is_r_then_sixteen_lowercase_hex_digits():
    got = rid("/Users/x/dev")
    assert ID_PATTERN.fullmatch(got), got


def test_ids_equal_digests_computed_outside_this_module():
    for fields, expected in PINNED_IDS:
        assert rid(*fields) == expected, fields


def test_non_ascii_text_is_hashed_unescaped():
    fields = ("/Users/x/café", "", "", "")
    escaped = recipe_digest(fields, ensure_ascii=True)
    assert escaped != recipe_digest(fields, ensure_ascii=False)  # the fixture can tell them apart
    assert rid(*fields) != escaped
    assert rid(*fields) == recipe_digest(fields, ensure_ascii=False)


def test_the_same_arguments_always_give_the_same_id():
    assert rid("/Users/x/dev", "memsearch", "main") == rid("/Users/x/dev", "memsearch", "main")


def test_one_folder_typed_three_ways_gives_one_id(tmp_path, monkeypatch):
    real = tmp_path / "x"
    real.mkdir()
    link = tmp_path / "link"
    os.symlink(real, link)
    monkeypatch.setenv("HOME", str(tmp_path))
    typed = ["~/x", str(real), str(link)]
    assert len(set(typed)) == 3  # three spellings really are three strings...
    assert len({rid(spelling) for spelling in typed}) == 3  # ...which hash apart until canonicalised
    folders = {canonical(spelling) for spelling in typed}
    assert len(folders) == 1
    assert len({rid(folder) for folder in folders}) == 1


def test_the_same_folder_name_in_two_places_gives_two_ids(tmp_path, monkeypatch):
    for parent in ("dev", "work"):
        (tmp_path / parent / "foo").mkdir(parents=True)
    monkeypatch.setenv("HOME", str(tmp_path))
    dev, work = canonical("~/dev/foo"), canonical("~/work/foo")
    assert os.path.basename(dev) == os.path.basename(work) == "foo"  # an id from the name collides
    assert dev != work
    assert rid(dev) != rid(work)


def test_directory_is_hashed_as_given_because_the_caller_canonicalises_it():
    assert rid("~/x") == recipe_digest(("~/x", "", "", ""), ensure_ascii=False)  # no expanduser


def test_a_worktree_typed_three_ways_gives_one_id(tmp_path, monkeypatch):
    real = tmp_path / "x" / "wt"
    real.mkdir(parents=True)
    os.symlink(real, tmp_path / "link")
    monkeypatch.setenv("HOME", str(tmp_path))
    typed = ["~/x/wt", str(real), str(tmp_path / "link")]
    assert len(set(typed)) == 3
    assert len({recipe_digest((DIR, "", "", text), False) for text in typed}) == 3  # raw: three ids
    one_id = recipe_digest((DIR, "", "", canonical(str(real))), False)
    assert {rid(DIR, worktree=text) for text in typed} == {one_id}


def test_a_worktree_starting_with_a_tilde_is_canonicalised_though_it_has_no_slash(
        tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    assert canonical("~") != "~"
    expected = recipe_digest((DIR, "", "", canonical("~")), False)
    assert rid(DIR, worktree="~") == expected  # a test for "/" alone would hash "~" as given


def test_a_bare_worktree_name_is_used_as_given():
    assert canonical("wt-a") != "wt-a"  # realpath would turn it into <cwd>/wt-a
    assert rid(DIR, worktree="wt-a") == "r3b556264279d94c8"  # pinned outside Python (PINNED_IDS)
    assert rid(DIR, worktree="wt-a") != recipe_digest((DIR, "", "", canonical("wt-a")), False)


def test_each_narrowing_changes_the_id(tmp_path):
    base = DIR
    (tmp_path / "wt").mkdir()
    ids = {
        "none": rid(base),
        "repo": rid(base, repo="memsearch"),
        "branch": rid(base, branch="main"),
        "worktree": rid(base, worktree=str(tmp_path / "wt")),
    }
    assert len(set(ids.values())) == 4, ids
    assert rid(base, "memsearch", "main") != ids["repo"]  # narrowing a narrowed request, too
    assert rid(base, "memsearch", "main") != ids["branch"]


def test_the_same_text_in_another_slot_changes_the_id():
    base = "/Users/x/dev"
    slots = [rid(base, "x"), rid(base, "", "x"), rid(base, "", "", "x")]
    assert len(set(slots)) == 3  # a hash over the set of values would give one


def test_text_moved_across_a_field_boundary_changes_the_id():
    base = "/Users/x/dev"
    assert rid(base, "ab", "c") != rid(base, "a", "bc")  # a plain concatenation would not
    assert rid(base + "/a", "b") != rid(base, "a/b")


# ---------------------------------------------------------------- G4: rows

def branch(repo, name, wt=DASH, note="clean"):
    return {"repo": repo, "branch": name, "wt": wt, "ahead": 0, "behind": 0, "dirty": False,
            "note": note, "tone": "ok", "last": "2 days ago"}


def feature(name, meta):
    return {"name": name, "meta": meta, "tasks": []}


def make_run(run_id, **keys):
    return {"id": run_id, "name": "run " + run_id, **keys}


def full_run(run_id="r1", analyzed="2026-11-03T09:13:20Z"):
    """Two repositories; five branches, two of them with a worktree that exists; five cards."""
    return make_run(
        run_id, name="dev · repo memsearch", dir="~/dev", analyzedAt=analyzed,
        branches=[
            branch("alpha", "main", wt="/w/alpha"),
            branch("alpha", "feat/x", wt=DASH, note="ahead 2"),
            branch("alpha", "feat/y", wt="", note="clean"),
            branch("beta", "feat/z", wt="/w/beta-z", note="folder missing"),
            branch("beta", "main", wt="/w/beta", note="3 uncommitted"),
        ],
        features=[feature("one", "3/5"), feature("two", "10/12"), feature("three", UNREADABLE),
                  feature("four", "0/0"), feature("five", UNREADABLE)],
        waves=[], constraints=[], graph={}, kanban={}, questions=[],  # a row must not carry these
    )


def rows_of(runs, hidden=()):
    return ledger_state.run_rows(copy.deepcopy(list(runs)), list(hidden))


def only_row(run, others=()):
    return {row["id"]: row for row in rows_of([run, *others])}[run["id"]]


def test_a_full_run_gives_the_row_of_section_3_3():
    row = only_row(full_run(), others=[full_run("r2")])
    assert row == {
        "id": "r1", "name": "dev · repo memsearch", "dir": "~/dev",
        "analyzedAt": "2026-11-03T09:13:20Z", "repos": 2, "branches": 5, "worktrees": 2,
        "features": 5, "tasksDone": 13, "tasksTotal": 17, "unreadableCards": 2,
        "canDelete": True,
    }


def test_worktrees_leave_out_empty_dash_and_folder_missing_only():
    branches = full_run()["branches"]
    by_wt_alone = sum(1 for b in branches if b["wt"] not in ("", DASH))
    by_truthiness = sum(1 for b in branches if b["wt"])  # the prototype's count (section 8.3)
    assert (by_wt_alone, by_truthiness) == (3, 4)
    got = only_row(full_run())["worktrees"]
    assert got == 2  # a dirty branch ("3 uncommitted") with a worktree still counts


def test_a_gone_worktree_folder_is_not_counted_though_its_path_is_in_wt():
    run = make_run("r1", branches=[branch("a", "main", wt="/w/a", note="folder missing")])
    assert run["branches"][0]["wt"] == "/w/a"
    assert only_row(run)["worktrees"] == 0  # counting by wt alone gives 1


def test_repos_are_distinct_values_of_branches_repo():
    run = make_run("r1", branches=[branch("a", "m"), branch("a", "n"), branch("b", "m")])
    row = only_row(run)
    assert (row["repos"], row["branches"]) == (2, 3)  # len(branches) or a non-distinct count: 3


def test_unreadable_cards_are_counted_and_left_out_of_both_sums():
    run = make_run("r1", features=[feature("a", "2/4"), feature("b", UNREADABLE),
                                   feature("c", UNREADABLE), feature("d", "10/10")])
    row = only_row(run)
    assert (row["tasksDone"], row["tasksTotal"]) == (12, 14)  # a one-digit pattern sums 2/4 only
    assert row["unreadableCards"] == 2  # a flag instead of a count gives 1
    assert row["features"] == 4  # an unreadable card is still a card


def test_a_run_whose_every_card_is_unreadable_sums_to_zero_and_counts_them():
    row = only_row(make_run("r1", features=[feature("a", UNREADABLE), feature("b", UNREADABLE)]))
    assert (row["tasksDone"], row["tasksTotal"], row["unreadableCards"]) == (0, 0, 2)


def test_a_run_with_empty_lists_shows_real_zeros():
    row = only_row(make_run("r1", dir="~/dev", analyzedAt="2026-11-03T09:13:20Z",
                            branches=[], features=[], waves=[], questions=[]))
    assert {key: row[key] for key in FIGURES} == dict.fromkeys(FIGURES, 0)
    assert all(type(row[key]) is int for key in FIGURES)  # an empty list is present, not absent


def test_a_run_holding_only_id_and_name_is_listed_with_a_dash_for_every_figure():
    bare = {"id": "rbare", "name": "seeded by test_autolaunch"}
    rows = rows_of([bare, full_run("r2")])
    assert sorted(row["id"] for row in rows) == ["r2", "rbare"]  # still listed
    row = {r["id"]: r for r in rows}["rbare"]
    assert {key: row[key] for key in FIGURES} == dict.fromkeys(FIGURES, DASH)
    assert row["name"] == "seeded by test_autolaunch"
    assert all(value is not None for value in row.values())
    assert row["tasksDone"] != 0 and row["tasksTotal"] != 0  # no bar: nothing reads as a zero


def test_dir_and_analyzed_at_read_dash_when_the_run_lacks_them():
    row = only_row({"id": "rbare", "name": "n"}, others=[full_run("r2")])
    assert (row["dir"], row["analyzedAt"]) == (DASH, DASH)


def test_each_figure_follows_only_its_own_key():
    del_features = full_run()
    del del_features["features"]
    no_features = only_row(del_features)
    assert (no_features["repos"], no_features["branches"], no_features["worktrees"]) == (2, 5, 2)
    assert {no_features[k] for k in ("features", "tasksDone", "tasksTotal",
                                     "unreadableCards")} == {DASH}
    del_branches = full_run()
    del del_branches["branches"]
    no_branches = only_row(del_branches)
    assert {no_branches[k] for k in ("repos", "branches", "worktrees")} == {DASH}
    assert (no_branches["features"], no_branches["tasksDone"], no_branches["tasksTotal"],
            no_branches["unreadableCards"]) == (5, 13, 17, 2)


# ---------------------------------------------------------------- G4: order and canDelete

def dated(run_id, analyzed=None):
    return make_run(run_id) if analyzed is None else make_run(run_id, analyzedAt=analyzed)


def ids_of(rows):
    return [row["id"] for row in rows]


def test_rows_sort_newest_first_and_ties_keep_store_order():
    store = [dated("a", "2026-11-02T10:00:00Z"), dated("b", "2026-11-02T10:00:00Z"),
             dated("old", "2026-11-01T08:00:00Z"), dated("new", "2026-11-03T09:13:20Z"),
             dated("t1", "2026-11-02T10:00:00Z")]
    # ascending gives old first; reversing an ascending sort flips the tie to t1, b, a.
    assert ids_of(rows_of(store)) == ["new", "a", "b", "t1", "old"]


def test_a_run_without_analyzed_at_sorts_after_every_run_that_has_one():
    store = [dated("none1"), dated("a", "2026-11-02T10:00:00Z"), dated("none2"),
             dated("old", "2000-01-01T00:00:00Z")]
    # keyed on the display string "—" (U+2014), a missing date would sort above every digit.
    assert ids_of(rows_of(store)) == ["a", "old", "none1", "none2"]


def test_can_delete_is_true_only_while_more_than_one_run_is_visible():
    two = rows_of([dated("a", "2026-11-02T00:00:00Z"), dated("b", "2026-11-01T00:00:00Z")])
    one = rows_of([dated("a", "2026-11-02T00:00:00Z")])
    assert [row["canDelete"] for row in two] == [True, True]
    assert [row["canDelete"] for row in one] == [False]
    assert one[0]["canDelete"] is False and two[0]["canDelete"] is True  # a JSON boolean


def test_hidden_runs_are_left_out_before_can_delete_is_decided():
    store = [dated("a", "2026-11-03T00:00:00Z"), dated("b", "2026-11-02T00:00:00Z"),
             dated("c", "2026-11-01T00:00:00Z")]
    two_visible = rows_of(store, hidden=["b"])
    assert ids_of(two_visible) == ["a", "c"]
    assert [row["canDelete"] for row in two_visible] == [True, True]
    last_visible = rows_of(store, hidden=["b", "c"])
    assert ids_of(last_visible) == ["a"]
    assert last_visible[0]["canDelete"] is False  # len(runs) > 1 would say True
    assert rows_of(store, hidden=["a", "b", "c"]) == []


def test_a_hidden_id_no_run_has_hides_nothing_and_counts_for_nothing():
    store = [dated("a", "2026-11-02T00:00:00Z"), dated("b", "2026-11-01T00:00:00Z")]
    rows = rows_of(store, hidden=["gone"])
    assert ids_of(rows) == ["a", "b"]
    assert [row["canDelete"] for row in rows] == [True, True]  # len(runs) - len(hidden) would be 1


def test_rows_are_computed_on_every_call_and_the_inputs_are_left_alone():
    runs = [dated("r0", "2026-11-01T00:00:00Z"), full_run("r1")]  # store order is oldest first
    hidden = ["nobody"]
    before = copy.deepcopy((runs, hidden))
    first = {row["id"]: row for row in ledger_state.run_rows(runs, hidden)}
    assert (runs, hidden) == before  # sorting the store's own list in place would reorder it
    runs[1]["features"].append(feature("six", "1/1"))
    second = {row["id"]: row for row in ledger_state.run_rows(runs, hidden)}
    assert (first["r1"]["features"], second["r1"]["features"]) == (5, 6)  # a cached row says 5
    assert (first["r1"]["tasksDone"], second["r1"]["tasksDone"]) == (13, 14)


# ---------------------------------------------------------------- G2, G3, G6 (task 28, D62)
# Names are D62's: `ledger_routes.visible_tracker_data(body, hidden)` is looked up INSIDE each test that uses it, so the
# missing function fails those tests alone. G2 and the guards (a failed job, an empty hide list) may pass today; each
# says so, and what wrong implementation it still catches.

LEGACY_RUN, OTHER_HIDDEN = "legacy-run", "r0000000000000009"  # an id from before the Ledger (not a D12 id), and a stale hidden id
GARBAGE_STORES = [b"this is not a store", b"\xff\xfe\x00"]  # does not parse; is not UTF-8
NO_SUCH_DIRECTORY = (422, "no_such_directory", "no_such_directory")


def envelope(*ids):
    data = store.new_store(repo_urls={"alpha": "https://example.test/alpha"})
    for run_id in ids:
        data = store.upsert_run(data, make_run(run_id, dir="~/dev", features=[feature("café", "1/2")]))
    return data


def put_store(folder, *runs):
    data = store.new_store()
    for run in runs:
        data = store.upsert_run(data, run)
    store.write_store(Path(folder) / "tracker-data.js", data)


def test_visible_tracker_data_filters_keeps_bytes_when_empty_and_none_on_bad_store():
    """D62 answer 1. Catches a filter that edits the wrong runs or drops the envelope keys, an empty hide list that is
    re-serialized (the odd layout below would change), and a store that does not parse or is not UTF-8 that is passed
    through instead of answering None."""
    visible = ledger_routes.visible_tracker_data
    data = envelope("a", "b", "c")
    body = store.dumps(data).encode("utf-8")
    assert visible(body, ["b", "gone"]) == store.dumps({**data, "runs": [data["runs"][0], data["runs"][2]]}).encode("utf-8")
    assert visible(body, ["a", "b", "c"]) == store.dumps({**data, "runs": []}).encode("utf-8")
    assert visible(body, []) == body
    odd = (store.dumps(data).replace("  ", "    ") + "\n\n").encode("utf-8")  # the same store in another layout
    assert odd != body and store.loads(odd.decode("utf-8")) == data
    assert visible(odd, []) == odd  # same bytes, not the same parse
    for garbage in GARBAGE_STORES:
        assert visible(garbage, ["b"]) is None, garbage


def test_g3_get_tracker_data_leaves_out_hidden_runs_and_the_file_is_unchanged(boot):
    """G3 over a real server: after a `delete`, the served store has no such run, every other run is as it was, and the
    file on disk still holds all three. Catches a page that still gets the hidden run, a delete that rewrites the file, a
    filter that damages the other runs or the envelope, and a changed content type."""
    srv = boot()
    path, first = srv.tree / "tracker-data.js", srv.get("/tracker-data.js")
    before = path.read_bytes()
    assert first.status == 200 and first.body == before and len(SAMPLE_RUNS) == 3
    assert post(srv, {"op": "delete", "run": SAMPLE_RUNS[1]}) == (200, {"ok": True, "op": "delete"})
    served = srv.get("/tracker-data.js")
    assert served.status == 200 and served.header("Content-Type") == first.header("Content-Type")
    got, whole = store.loads(served.body.decode("utf-8")), store.loads(before.decode("utf-8"))
    assert [run["id"] for run in got["runs"]] == [SAMPLE_RUNS[0], SAMPLE_RUNS[2]]
    assert got == {**whole, "runs": [whole["runs"][0], whole["runs"][2]]}
    assert path.read_bytes() == before and server_doc(srv)["hidden"] == [SAMPLE_RUNS[1]]


def test_g3_an_empty_hide_list_serves_the_file_byte_for_byte(boot):
    """G3's last sentence. The tree's store is the sample, which is not in `store.dumps` form, so a server that always
    parses and re-serializes serves different bytes. (May pass today: a guard for the filter's empty case.)"""
    srv = boot()
    on_disk = (srv.tree / "tracker-data.js").read_bytes()
    assert store.dumps(store.loads(on_disk.decode("utf-8"))).encode("utf-8") != on_disk  # the fixture can tell the two apart
    assert srv.get("/tracker-data.js").body == on_disk


@pytest.mark.parametrize("garbage", GARBAGE_STORES, ids=["not-a-store", "not-utf-8"])
def test_g3_hidden_with_an_unparseable_store_is_500_asset_unreadable(boot, garbage):
    """D62 answer 1. Once a run is hidden the server must parse what it serves; if it cannot, `500 asset_unreadable`. Catches
    serving the garbage with a 200, a 500 with another code, and a traceback instead of a refusal."""
    srv = boot()
    assert post(srv, {"op": "delete", "run": SAMPLE_RUNS[0]})[0] == 200
    (srv.tree / "tracker-data.js").write_bytes(garbage)
    served = srv.get("/tracker-data.js")
    assert served.status == 500, "served %d bytes with a %d" % (len(served.body), served.status)
    assert served.json() == {"ok": False, "error": "asset_unreadable"}
    assert srv.stderr.count("Traceback") == 0


def test_g3_a_successful_job_unhides_its_run_in_memory_and_ledger_json(world):
    """G3, section 5.4 step 6. The run is on the hide list twice (a repeated delete appends twice) beside an unrelated id.
    Catches a job that leaves it hidden, one that removes only the first copy, one that empties the list, and one that
    changes memory but not the file (or the reverse)."""
    world.families("alpha")
    item = world.queue("dddd000000000028", OLDER)
    world.ledger.update(lambda state: {**state, "hidden": [OTHER_HIDDEN, item["run"], item["run"]]})
    assert world.disk()["hidden"] == [OTHER_HIDDEN, item["run"], item["run"]]
    assert run_to_end(world, world.runner()) == item["item"]
    assert world.stored_run(item["run"]) is not None  # the job did succeed
    assert world.ledger.snapshot()["hidden"] == [OTHER_HIDDEN]
    assert world.disk()["hidden"] == [OTHER_HIDDEN]


@pytest.mark.parametrize("how", ["failed", "interrupted"])
def test_g3_a_failed_or_interrupted_job_leaves_it_hidden(world, how):
    """G3: `not by a failed one`. A job whose analyzer fails ends `failed`; one whose registry closes as the analyzer starts
    ends `interrupted`. Catches an unhide on any job end instead of on success only. (May pass today: a guard.)"""
    world.families("alpha")
    item = world.queue("dddd000000000029", OLDER)
    hidden = [OTHER_HIDDEN, item["run"]]
    world.ledger.update(lambda state: {**state, "hidden": list(hidden)})
    if how == "failed":
        world.ctrl.analyzer("alpha", fail_after=0, exit=5, last="boom")
    else:
        world.registry = ClosesAtLaunch(world.registry, 2)  # closes the real registry as the analyzer launches
    assert world.runner().run_next() == item["item"]
    memory, disk = world.item(item["item"])
    assert memory["state"] == disk["state"] == how
    assert world.ledger.snapshot()["hidden"] == hidden and world.disk()["hidden"] == hidden


def test_g2_reanalysis_replaces_in_place_other_runs_byte_identical(world):
    """G2. Three runs; the middle one is re-analyzed. Catches a replace that appends or moves the run, and any change to
    its neighbours. (May pass today: `store.upsert_run` already does this.)"""
    world.families("alpha")
    item = world.queue("dddd000000000030", OLDER)
    for run in (make_run("neighbour-a", dir="~/a", features=[feature("café", "1/2")]),
                make_run(item["run"], dir="~/old", features=[feature("stale", "0/1")]),
                make_run("neighbour-c", dir="~/c", branches=[branch("gamma", "main")])):
        store.emit_run(world.store_path, dict(run, analyzedAt="2026-11-01T00:00:00Z"))
    stored = store.read_store(world.store_path)["runs"]
    assert run_to_end(world, world.runner()) == item["item"]
    after = store.read_store(world.store_path)["runs"]
    assert [run["id"] for run in after] == ["neighbour-a", item["run"], "neighbour-c"]
    assert [json.dumps(after[i], sort_keys=True) for i in (0, 2)] == [json.dumps(stored[i], sort_keys=True) for i in (0, 2)]
    assert [f["name"] for f in after[1]["features"]] == ["card-alpha"] and after[1] != stored[1]


@pytest.mark.parametrize("spelling", ["~/link", "{home}/link", "{home}/real/../link"], ids=["tilde", "absolute", "dot-dot"])
def test_g6_reanalyze_with_no_recorded_request_queues_its_folder_unnarrowed(tmp_path, monkeypatch, spelling):
    """G6 / OQ-7 / D62 answer 2. The run's `dir` is spelled three ways for one folder reached through a symlink; the queued
    request is the real folder with the three empty narrowing keys, as every request is. Catches a request that keeps `~` or
    the symlink (a different run id), one with only a `directory` key, one narrowed by the run's branches, and a run that
    is recorded under the old id."""
    home, real = tmp_path / "home", tmp_path / "home" / "real"
    real.mkdir(parents=True)
    os.symlink(real, home / "link")
    monkeypatch.setenv("HOME", str(home))
    put_store(tmp_path, make_run(LEGACY_RUN, dir=spelling.format(home=home), branches=[branch("alpha", "feat/x", "/w/x")]))
    ledger = make_ledger(tmp_path)
    runner = Runner(ledger)
    folder = os.path.realpath(real)
    assert folder != str(home / "link") and os.path.basename(folder) == "real"  # the fixture really goes through a link
    answer = ledger_routes.handle_op("reanalyze", {"run": LEGACY_RUN},
                                     dict(config(ledger, runner, fake_scan(tmp_path, "ok")), store_dir=tmp_path))
    assert answer[0] == 200, answer
    [queued_item] = ledger.snapshot()["queue"]
    want = {"directory": folder, "repo": "", "branch": "", "worktree": ""}
    assert answer == (200, {"ok": True, "op": "reanalyze", "item": queued_item["item"], "started": True})
    assert queued_item["request"] == want and queued_item["run"] == ledger_state.run_id(folder, "", "", "")
    assert queued_item["run"] != LEGACY_RUN and ledger.snapshot()["requests"] == {queued_item["run"]: want}
    assert len(runner.saw) == 1


def test_g6_result_lands_under_the_d12_id_old_run_unchanged(world):
    """G6, end to end with a real scan and job. The old run (id from before the Ledger) stays exactly as it was, byte for
    byte, and the analysis is a second run under the D12 id. Catches a result written over the old run, one under the old id,
    and one that touches or reorders the old run."""
    world.families("alpha")
    world.ledger.update(lambda state: state)  # the fake scan reads ledger.json, so the file must exist
    store.emit_run(world.store_path, dict(make_run(LEGACY_RUN, dir=world.directory, features=[feature("old", "0/1")]),
                                          analyzedAt="2026-11-01T00:00:00Z"))
    old = store.read_store(world.store_path)["runs"][0]
    answer = ledger_routes.handle_op("reanalyze", {"run": LEGACY_RUN}, dict(
        config(world.ledger, Runner(world.ledger), str(world.scan_program), world.registry), store_dir=world.store_dir))
    assert answer[0] == 200, answer
    assert run_to_end(world, world.runner()) == answer[1]["item"]
    new_id = ledger_state.run_id(world.directory, "", "", "")
    after = store.read_store(world.store_path)["runs"]
    assert [run["id"] for run in after] == [LEGACY_RUN, new_id]
    assert json.dumps(after[0], sort_keys=True) == json.dumps(old, sort_keys=True)
    assert [f["name"] for f in after[1]["features"]] == ["card-alpha"]


@pytest.mark.parametrize("case", ["no-dir", "folder-deleted", "tilde-folder-never-made"])
def test_g6_folder_gone_or_no_dir_is_422_no_such_directory(tmp_path, monkeypatch, writes, case):
    """D62 answer 2. A run without a `dir` (allowed by section 8.3) or whose folder is gone gets the refusal a typed folder
    gets, and nothing is queued, saved, woken or scanned (the fake scan says `ok`, so a 200 would mean the check is
    missing). Catches the old stub answer, a missing folder check, and a `dir` that is read without `~` expanded."""
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    gone = tmp_path / "gone"
    gone.mkdir()
    run = {"no-dir": make_run(LEGACY_RUN), "folder-deleted": make_run(LEGACY_RUN, dir=str(gone)),
           "tilde-folder-never-made": make_run(LEGACY_RUN, dir="~/missing")}[case]
    put_store(tmp_path, run)
    ledger = make_ledger(tmp_path)
    runner = Runner(ledger)
    gone.rmdir()
    before, store_bytes = snap(ledger, tmp_path), (tmp_path / "tracker-data.js").read_bytes()
    answer = ledger_routes.handle_op("reanalyze", {"run": LEGACY_RUN},
                                     dict(config(ledger, runner, fake_scan(tmp_path, "ok")), store_dir=tmp_path))
    assert answer == NO_SUCH_DIRECTORY and runner.saw == []
    untouched(ledger, tmp_path, before, writes)
    assert (tmp_path / "tracker-data.js").read_bytes() == store_bytes


def test_g6_a_store_that_does_not_parse_is_500_store_unreadable_and_nothing_changes(tmp_path, writes):
    """D62 answer 2. With no recorded request the store is read; if it does not parse the answer is `store_unreadable`.
    Catches the stub answer, a StoreError that escapes `handle_op`, and a request queued from nowhere."""
    (tmp_path / "tracker-data.js").write_bytes(GARBAGE_STORES[0])
    ledger = make_ledger(tmp_path)
    runner, before = Runner(ledger), snap(ledger, tmp_path)
    answer = ledger_routes.handle_op("reanalyze", {"run": LEGACY_RUN},
                                     dict(config(ledger, runner, fake_scan(tmp_path, "ok")), store_dir=tmp_path))
    assert answer == (500, "store_unreadable", "store_unreadable") and runner.saw == []
    untouched(ledger, tmp_path, before, writes)
    assert (tmp_path / "tracker-data.js").read_bytes() == GARBAGE_STORES[0]


def test_the_op_stub_refusal_is_gone():
    """D62 answer 4: nothing answers a reanalyze with `internal_error` any more, so the constant has no reader."""
    assert not hasattr(ledger_routes, "OP_STUB_REFUSAL")
