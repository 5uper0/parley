"""The five-minute script is downloaded from main but runs against the PyPI release."""
import importlib.util
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "examples" / "five_minute_run.py"


def test_runs_when_the_installed_release_does_not_report_owners(tmp_path, monkeypatch, capsys):
    spec = importlib.util.spec_from_file_location("five_minute_run", SCRIPT)
    script = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(script)
    current = script.tool_verify_receipt

    def release_0_2_1(arguments):
        return {k: v for k, v in current(arguments).items()
                if k in ("match", "max_min_verified", "expected_sha256", "recomputed_sha256")}

    monkeypatch.setattr(script, "tool_verify_receipt", release_0_2_1)
    monkeypatch.chdir(tmp_path)
    assert script.main() == 0
    assert "(not reported by this version)" in capsys.readouterr().out
