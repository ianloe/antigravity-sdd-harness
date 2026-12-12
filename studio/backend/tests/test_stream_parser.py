from app.agent_client import evaluate_turn_result, parse_stream_line


def test_parse_stream_line():
    assert parse_stream_line("") is None
    assert parse_stream_line("   ") is None

    init = parse_stream_line('{"event":"init","conversation_id":"abc"}')
    assert init == {"event": "init", "conversation_id": "abc"}

    # Non-JSON line (e.g. stderr diagnostic) becomes stderr event
    diag = parse_stream_line("jetski: no output produced")
    assert diag == {"event": "stderr", "line": "jetski: no output produced"}


def test_evaluate_turn_result_strict():
    # Exit code 0 without result event is an ERROR
    res = evaluate_turn_result(None, returncode=0)
    assert res["status"] == "ERROR"

    # Non-SUCCESS result status is NOT success even if exit code was 0
    err = evaluate_turn_result({"status": "ERROR", "response": "", "error": "API error"}, returncode=0)
    assert err["status"] == "ERROR"
    assert "API error" in err["error"]

    ok = evaluate_turn_result({"status": "SUCCESS", "response": "done"}, returncode=0)
    assert ok["status"] == "SUCCESS"
