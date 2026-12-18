"""Подготовка конфигурации без запуска контейнеров и перезаписи ключей."""

import argparse
import json
import os
import re
import secrets
from pathlib import Path
from uuid import UUID


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "manifest", type=Path, help="JSON словарь slot → organization, port"
    )
    parser.add_argument("directory", type=Path)
    parser.add_argument("--image", required=True)
    args = parser.parse_args()
    if not re.fullmatch(
        r"devlikeapro/waha:(?:[0-9][0-9.a-z_-]*)(?:@sha256:[a-f0-9]{64})?", args.image
    ):
        parser.error("Укажите фиксированную версию образа devlikeapro/waha.")
    nodes = {}
    ports = set()
    files = {}
    for name, slot in json.loads(args.manifest.read_text()).items():
        org = str(UUID(slot["organization"]))
        port = slot["port"]
        if (
            not re.fullmatch("[a-z][a-z0-9-]{0,48}", name)
            or type(port) != int
            or not 1024 <= port <= 65535
            or port in ports
        ):
            parser.error("Проверьте имена узлов и уникальность локальных портов.")
        ports.add(port)
        key = secrets.token_hex(32)
        nodes[name] = dict(organization=org, url=f"http://127.0.0.1:{port}", key=key)
        files[name + ".env"] = (
            f"COMPOSE_PROJECT_NAME=crm-wa-{name}\nCRM_WAHA_IMAGE={args.image}\nCRM_WAHA_PORT={port}\nCRM_WAHA_KEY={key}\n"
        )
    if not nodes:
        parser.error("Нет узлов.")
    files["crm.env"] = (
        "CRM_WAHA_NODES='" + json.dumps(nodes, separators=(",", ":")) + "'\n"
    )
    os.umask(0o077)
    args.directory.mkdir(parents=True, exist_ok=False)
    for filename, content in files.items():
        with (args.directory / filename).open("x") as out:
            out.write(content)
    print(f"Подготовлено узлов: {len(nodes)}. Контейнеры не запущены.")


if __name__ == "__main__":
    main()
