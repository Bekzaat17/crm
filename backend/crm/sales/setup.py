"""Подготовка новой компании к работе отдела приёма (Facade).

Создающему компанию коду не нужно знать, из каких справочников состоит
стартовая настройка воронки.
"""

from .pipeline import create_default_stages
from .sources import create_default_sources


def prepare_company(organization):
    create_default_stages(organization)
    create_default_sources(organization)
