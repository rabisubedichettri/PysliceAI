import pathlib
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


@pytest.fixture(scope="session", autouse=True)
def ontology_file():
    from report_assets.build_ontology import OUT, build
    if not OUT.exists():
        build()
    return OUT
