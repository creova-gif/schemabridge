import os
import sys

import pytest

FIXTURES = os.path.join(os.path.dirname(__file__), "fixtures")
GOLDEN = os.path.join(os.path.dirname(__file__), "golden")


@pytest.fixture
def old_contract():
    from schemabridge.contract_io import load_contract
    return load_contract(os.path.join(FIXTURES, "old.yaml"))[0]


@pytest.fixture
def new_contract():
    from schemabridge.contract_io import load_contract
    return load_contract(os.path.join(FIXTURES, "new.yaml"))[0]


@pytest.fixture
def write_contract(tmp_path):
    """Materialize YAML text into a tmp file; return its path."""
    def _w(text: str, name: str = "c.yaml") -> str:
        p = tmp_path / name
        p.write_text(text)
        return str(p)
    return _w
