"""sweep(), compare() and the command line."""

import importlib
import json
from types import SimpleNamespace as NS

import pytest

import joblens
from joblens import cli, compare, diagnose, sweep
from joblens.errors import JoblensError

from .conftest import DAY, T0, FakeJobs, run_dict, task_dict

NOW_MS = T0 + 10 * DAY + 4 * 3600_000  # a few hours after the newest runs


@pytest.fixture(autouse=True)
def _now(monkeypatch):
    sw = importlib.import_module("joblens.sweep")  # joblens.sweep is the function

    monkeypatch.setattr(sw.time, "time", lambda: NOW_MS / 1000)


def job_runs(job_id, base, target_secs, n=10, old=False):
    """n baseline runs at about 1200 s and one target run, as run dicts."""
    out = []
    for i in range(n):
        t = task_dict("load", seconds=1200 + (i % 3) * 10, start=T0 + i * DAY)
        out.append(run_dict(base + i, job_id=job_id, index=i, tasks=[t]))
    shift = -30 if old else 0
    t = task_dict("load", seconds=target_secs, start=T0 + (10 + shift) * DAY)
    out.append(run_dict(base + 99, job_id=job_id, index=10 + shift, tasks=[t]))
    return out


class MultiJobs(FakeJobs):
    def __init__(self, runs, names, broken_runs=()):
        super().__init__(runs)
        self.names, self.broken = names, set(broken_runs)

    def get(self, job_id, **_):
        from databricks.sdk.service import jobs

        return jobs.Job.from_dict({"job_id": job_id, "settings": {"name": self.names[job_id]}})

    def get_run(self, run_id, **kw):
        if run_id in self.broken:
            raise PermissionError("PERMISSION_DENIED on run")
        return super().get_run(run_id, **kw)

    def list(self, **_):
        return iter(NS(job_id=j) for j in self.names)


class W:
    def __init__(self, jobs):
        self.jobs = jobs


def fleet():
    runs = (
        job_runs(1, 100, 2400)  # regressed (+100%)
        + job_runs(2, 200, 1210)  # normal
        + job_runs(3, 300, 1200, old=True)  # newest run is 30 days old: nothing in the window
        + job_runs(4, 400, 2400)  # its newest run cannot be read
        + job_runs(5, 500, 1800)  # regressed, but less than job 1
    )
    names = {1: "alpha", 2: "bravo", 3: "charlie", 4: "delta", 5: "echo"}
    return W(MultiJobs(runs, names, broken_runs={499}))


# ------------------------------------------------------------------------ sweep


def test_sweep_ranks_worst_first_and_isolates_failures():
    res = sweep(client=fleet(), since="1d")
    assert [r.job_id for r in res.reports][:2] == [1, 5]  # regressed first, worst first
    assert [r.job_id for r in res.reports] == [1, 5, 2]
    assert [j for j, _ in res.skipped] == [3]
    assert [j for j, _ in res.errors] == [4]
    assert "PERMISSION" in res.errors[0][1] or "Could not read run" in res.errors[0][1]
    assert [r.job_id for r in res.regressed] == [1, 5]


def test_sweep_given_job_ids_and_only_regressed():
    res = sweep([2, 1], client=fleet(), only_regressed=True)
    assert [r.job_id for r in res.reports] == [1]


def test_sweep_text_and_markdown_summaries():
    res = sweep(client=fleet())
    text = res.to_text()
    assert (
        "Most likely cause" in text.splitlines()[0] and "alpha" in text and "5 job(s)" not in text
    )
    assert "3 job(s) checked, 2 regressed, 1 skipped, 1 failed." in text
    md = res.to_markdown(only_regressed=True)
    assert md.count("| 1 |") == 1 and "bravo" not in md
    json.dumps(res.to_dict(), default=str)


def test_sweep_stops_at_max_jobs_and_says_so():
    res = sweep(client=fleet(), max_jobs=2)
    assert len(res.reports) + len(res.skipped) + len(res.errors) == 2
    assert any("max_jobs" in x for x in res.limitations)


def test_sweep_cannot_list_jobs_is_a_limitation_not_a_crash():
    w = fleet()

    def boom(**_):
        raise PermissionError("no")

    w.jobs.list = boom
    res = sweep(client=w)
    assert res.reports == [] and any("Could not list jobs" in x for x in res.limitations)


def test_sweep_bad_since_is_an_error():
    with pytest.raises(ValueError):
        sweep(client=fleet(), since="soon")


# ---------------------------------------------------------------------- compare


def test_compare_against_one_chosen_run_caps_confidence():
    w = fleet()
    r = compare(100, 199, client=w)
    assert r.baseline_run_ids == [100] and r.status == "regressed"
    assert any("Comparing with 1 chosen run" in x for x in r.limitations)
    assert all(s.confidence <= 0.6 * 0.95 + 1e-9 for s in r.suspects)


def test_compare_with_several_runs_matches_diagnose():
    w = fleet()
    r = compare(list(range(100, 110)), 199, client=w)
    d = diagnose(run_id=199, client=w)
    assert r.baseline_run_ids == d.baseline_run_ids[::-1] or set(r.baseline_run_ids) == set(
        d.baseline_run_ids
    )
    assert r.status == d.status


def test_compare_ignores_the_target_in_the_baseline_list():
    r = compare([199, 100, 101, 102], 199, client=fleet())
    assert 199 not in r.baseline_run_ids


# -------------------------------------------------------------------------- CLI


def run_cli(args, w=None, capsys=None):
    code = cli.main(args, client=w or fleet())
    out = capsys.readouterr() if capsys else None
    return code, out


def test_cli_diagnose_text_json_markdown_html(capsys):
    for fmt, needle in (
        ("text", "Slower than usual"),
        ("json", '"status": "regressed"'),
        ("markdown", "**Slower than usual**"),
        ("html", "<style>"),
    ):
        code, out = run_cli(["diagnose", "--job-id", "1", "--format", fmt], capsys=capsys)
        assert code == 0 and needle in out.out, fmt


def test_cli_diagnose_exit_code_threshold(capsys):
    assert run_cli(["diagnose", "--run-id", "199", "--fail-if-slower", "50"], capsys=capsys)[0] == 2
    assert (
        run_cli(["diagnose", "--run-id", "199", "--fail-if-slower", "500"], capsys=capsys)[0] == 0
    )
    assert run_cli(["diagnose", "--run-id", "299", "--fail-if-slower", "50"], capsys=capsys)[0] == 0


def test_cli_compare_and_output_file(tmp_path, capsys):
    f = tmp_path / "out.md"
    code, out = run_cli(
        ["compare", "100", "199", "--format", "markdown", "-o", str(f)], capsys=capsys
    )
    assert code == 0 and out.out == "" and "job 1, run 199" in f.read_text()


def test_cli_sweep_exit_code_and_formats(capsys):
    code, out = run_cli(["sweep", "--since", "1d"], capsys=capsys)
    assert code == 0 and "alpha" in out.out
    assert run_cli(["sweep", "--fail-on-regression"], capsys=capsys)[0] == 2
    code, out = run_cli(["sweep", "--format", "json", "--only-regressed"], capsys=capsys)
    assert [r["job_id"] for r in json.loads(out.out)["reports"]] == [1, 5]
    code, out = run_cli(["sweep", "--format", "html"], capsys=capsys)
    assert code == 1 and "no html format" in out.err


def test_cli_job_selection_inputs_and_flags(capsys):
    code, out = run_cli(
        ["sweep", "--job-id", "2", "--job-id", "1", "--no-collectors", "--workers", "1"],
        capsys=capsys,
    )
    assert code == 0 and "bravo" in out.out and "charlie" not in out.out


def test_cli_errors_are_one_line_not_tracebacks(capsys):
    code, out = run_cli(["diagnose", "--run-id", "999999"], capsys=capsys)
    assert (
        code == 1
        and out.out == ""
        and out.err.startswith("joblens:")
        and "Traceback" not in out.err
    )
    code, out = run_cli(["diagnose"], capsys=capsys)
    assert code == 64 and "--job-id or --run-id" in out.err
    assert cli.main(["nonsense"]) == 64
    assert cli.main(["--version"]) == 0
    with pytest.raises(JoblensError):  # --debug shows the real error
        cli.main(["diagnose", "--run-id", "999999", "--debug"], client=fleet())


def test_cli_entry_point_is_installed():
    from importlib.metadata import entry_points

    eps = [e for e in entry_points(group="console_scripts") if e.name == "joblens"]
    assert eps and eps[0].value == "joblens.cli:main"
    assert joblens.sweep is sweep
