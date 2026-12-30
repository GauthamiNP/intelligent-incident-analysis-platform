"""Each test plays a failure through detection, correlation, root cause and severity."""
from analyzer.collectors import build_samples, parse_line
from analyzer.incidents import IncidentManager, to_dict
from analyzer.rules import Detector
from helpers import lines, observation

START = 1_000_000.0


def play(make, bad_ticks=6, good_ticks=5):
    detector, manager, last = Detector(), IncidentManager(), None
    for i in range(bad_ticks + good_ticks):
        ts = START + 5 * i
        obs = make(ts) if i < bad_ticks else observation(ts)
        last = manager.update(obs, detector.update(obs)) or last
    return to_dict(last) if last else None


def test_stopped_service_is_the_root_cause_not_its_callers():
    inc = play(lambda ts: observation(
        ts, lines(ts, "orders", "Could not connect to payments: refused", "payments")
        + lines(ts, "gateway", "Upstream orders responded 502", "orders"),
        payments={"up": False}, orders={"error_rate": 1.0}, gateway={"error_rate": 1.0}))
    assert (inc["root_cause"], inc["category"], inc["severity"]) == ("payments", "outage", 1)
    assert inc["affected"] == ["gateway", "orders", "payments"]
    assert inc["status"] == "resolved"
    assert inc["recovered_at"] == START + 30


def test_slow_dependency_is_blamed_for_timeouts():
    inc = play(lambda ts: observation(
        ts, lines(ts, "orders", "Request to payments timed out after 1.5s", "payments")
        + lines(ts, "gateway", "Upstream orders responded 502", "orders"),
        payments={"p95": 2.8}, orders={"p95": 1.9, "error_rate": 0.3},
        gateway={"p95": 1.9, "error_rate": 0.3}))
    assert (inc["root_cause"], inc["category"], inc["severity"]) == ("payments", "latency", 2)


def test_pool_exhaustion_blames_the_client_while_postgres_is_up():
    leak = "Connection pool timeout: couldn't get a connection after 1.50 sec"

    def tick(ts, postgres_up):
        logs = lines(ts, "orders", leak, "postgres")
        if not postgres_up:
            logs += lines(ts, "orders", "error connecting in 'pool-1': connection refused", "postgres")
        return observation(ts, logs, postgres={"up": postgres_up}, orders={"error_rate": 0.9, "p95": 1.9})

    leaked = play(lambda ts: tick(ts, True))
    stopped = play(lambda ts: tick(ts, False))
    assert (leaked["root_cause"], leaked["category"]) == ("orders", "resource_exhaustion")
    assert (stopped["root_cause"], stopped["category"]) == ("postgres", "outage")


def test_one_bad_tick_is_not_an_incident():
    assert play(lambda ts: observation(ts, gateway={"error_rate": 0.4}), bad_ticks=1) is None


def test_client_mistakes_and_mild_slowness_are_not_incidents():
    warnings = lambda ts: lines(ts, "inventory", "Unknown SKU", level="warning")  # noqa: E731
    assert play(lambda ts: observation(ts, warnings(ts), payments={"p95": 0.5})) is None


def test_quiet_service_does_not_trip_ratio_rules():
    assert play(lambda ts: observation(ts, payments={"rps": 0.05, "error_rate": 1.0, "p95": 9})) is None


def test_incident_survives_a_short_lull_and_a_new_failure_gets_a_new_id():
    detector, manager, ids, ts = Detector(), IncidentManager(), set(), START
    for healthy in [0, 0, 0, 1, 1, 0, 0, 0, 1, 1, 1, 1, 0, 0]:
        ts += 5
        obs = observation(ts) if healthy else observation(ts, redis={"up": False})
        if t := manager.update(obs, detector.update(obs)):
            ids.add(t.id)
    assert len(ids) == 2


def test_repeated_log_lines_are_counted_once():
    same = lines(START, "inventory", "Unhandled KeyError: 'west'")
    inc = play(lambda ts: observation(ts, same, inventory={"error_rate": 0.5}))
    assert inc["log_patterns"][0]["count"] == 20


def test_datastore_without_a_probe_is_not_called_down():
    empty = {"up": {"orders": 0.0}, "dependency": {"redis": 1.0}, "rps": {}, "errors": {}, "p95": {}}
    samples = build_samples(empty)
    assert not samples["orders"].up
    assert samples["postgres"].up and samples["redis"].up


def test_plain_text_log_lines_are_kept():
    line = parse_line("orders", "1000000000", "Traceback (most recent call last):")
    assert (line.level, line.category, line.ts) == ("error", "application_error", 1.0)
