"""Offline diagnostic. PYTHONPATH=../waha/tests python docs/review/gateway_lag_probe.py"""

import json
import time
from unittest.mock import MagicMock, patch

from test_gateway import PHONE, A, GatewayTests, main

fixture = GatewayTests()
fixture.setUp()
try:
    now = int(time.time())
    rows = []

    def fake(method, path, **kwargs):
        result = MagicMock(status_code=200)
        result.__enter__.return_value = result
        if "/sessions/" in path:
            result.json.return_value = dict(
                status="WORKING",
                me=dict(id=PHONE + "@c.us"),
                config=dict(noweb=dict(store=dict(enabled=True))),
            )
        else:
            p = kwargs["params"]
            items = [
                r
                for r in rows
                if p["filter.timestamp.gte"]
                <= r["timestamp"]
                <= p["filter.timestamp.lte"]
            ]
            result.raw.read.return_value = json.dumps(
                items[p["offset"] :][: min(p["limit"], 25)]
            ).encode()
        return result

    with patch.object(main, "waha_request", fake):
        main.replay_commands()
        rows.append(
            {
                "id": "late",
                "from": PHONE + "@c.us",
                "fromMe": False,
                "body": "stop",
                "timestamp": now - 1200,
            }
        )
        main.replay_commands()
        assert main.routes.reserve_send(A, PHONE, "test", "synthetic") == "blocked"
        rows.append(
            {**rows[0], "id": "other", "from": "491234567890@c.us", "timestamp": now}
        )
        for _ in range(2):
            main.replay_commands()
            assert main.history_ready()
        rows.append({**rows[0], "id": "lid", "from": "123456789@lid", "timestamp": now})
        main.replay_commands()
        assert not main.history_ready()
        (main.LID_DIR / "lid-mapping-123456789_reverse.json").write_text(
            json.dumps(PHONE)
        )
        main.replay_commands()
        assert main.history_ready()
        print("Late STOP blocked, foreign skipped, LID resolved")
        domains = [f"https://c{i}.example.test" for i in range(100)]
        numbers = [f"7701{i:07d}" for i in range(100)]
        keys = dict.fromkeys(domains, "synthetic")
        main.routes = main.Routes(fixture.path, keys)
        rows.clear()
        for domain, number in zip(domains, numbers):
            assert main.routes.register(number, domain)
        main.replay_commands()
        for i, number in enumerate(numbers):
            rows.append(
                {
                    "id": str(i),
                    "from": number + "@c.us",
                    "fromMe": False,
                    "timestamp": now - 1200,
                    "body": "STOP",
                }
            )
        main.replay_commands()
        assert not main.history_ready()
        main.routes = main.Routes(fixture.path, keys)
        main.replay_commands()
        assert main.history_ready()
        assert all(
            main.routes.reserve_send(d, p, "recovered", "test") == "blocked"
            for d, p in zip(domains, numbers)
        )
        print("100 delayed STOP, 25 per page, restart, 100 blocked")
finally:
    fixture.doCleanups()
