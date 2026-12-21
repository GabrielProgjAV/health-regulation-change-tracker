from pathlib import Path

import pytest

from hrct.models import ActType, LegalAct

FIXTURES = Path(__file__).parent / "fixtures"

# Fictional act used by every fixture. Not a real regulation.
FIXTURE_ACT_ID = "co-minsalud-res-9001-2099"
FIXTURE_URL = "https://normograma.example.test/compilacion/docs/resolucion_ficticia_9001_2099.htm"


def load_fixture(name: str) -> bytes:
    return (FIXTURES / name).read_bytes()


@pytest.fixture
def fixture_act() -> LegalAct:
    return LegalAct(
        id=FIXTURE_ACT_ID,
        act_type=ActType.RESOLUCION,
        number="9001",
        year=2099,
        issuer="Entidad ficticia",
        source_url=FIXTURE_URL,
        url_to_verify=False,
    )
