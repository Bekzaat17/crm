"""Запуск с PYTHONPATH=../waha/gateway. Тестовые адреса и локальная SQLite."""

from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter, sleep
from unittest.mock import patch

from routes import Routes

with TemporaryDirectory() as tmp:
    domains = [f"https://c{i}.example.test" for i in range(100)]
    db = Routes(Path(tmp), dict.fromkeys(domains, "synthetic"))
    phones = [f"7700{i:07d}" for i in range(100)]
    for phone, domain in zip(phones, domains):
        db.register(phone, domain)
        db.enqueue(phone, "stop", "first", 1000)
    print("SECOND OWNER", db.register(phones[0], domains[1]))
    with patch("routes.requests.post") as post:
        response = post.return_value.__enter__.return_value
        response.status_code = 200
        response.raw.read.return_value = b'{"status":"ok"}'

        def delayed(*args, **kwargs):
            sleep(0.05)
            return post.return_value

        post.side_effect = delayed
        start = perf_counter()
        from concurrent.futures import ThreadPoolExecutor

        def drain(_):
            while db.deliver():
                pass

        with ThreadPoolExecutor(max_workers=4) as pool:
            list(pool.map(drain, range(4)))
        assert db.counts()[1] == 0 and post.call_count == 100
        print(
            "100 COMMANDS 50ms",
            round(perf_counter() - start, 2),
            "seconds",
            db.counts(),
        )
        db.enqueue(phones[0], "stop", "second", 2000)
        db.remove(phones[0], domains[0])
        print("PENDING AFTER REMOVE", db.counts()[1])
        db.register(phones[0], domains[0])
        assert db.enqueue(phones[0], "start", "old", 999) == 0
        assert db.reserve_send(domains[0], phones[0], "test", "test") == "blocked"
