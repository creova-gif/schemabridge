"""PII heuristic + --write tests."""

from schemabridge import contract_io, pii
from schemabridge.models import ColumnSpec, DataContract, PiiCategory, TypeSystem


def _c(cols):
    return DataContract(name="c", version="1.0.0", dataset="d", owner="o",
                        format=TypeSystem.SQL, columns=cols)


def test_detects_common_names():
    c = _c([ColumnSpec(name="email_address", type="VARCHAR(50)"),
            ColumnSpec(name="user_ssn", type="VARCHAR(11)"),
            ColumnSpec(name="phone_number", type="VARCHAR(15)"),
            ColumnSpec(name="order_id", type="INT")])
    tags = pii.detect(c)
    cats = {t.path: t.category for t in tags}
    assert cats["email_address"] == PiiCategory.EMAIL
    assert cats["user_ssn"] == PiiCategory.SSN
    assert cats["phone_number"] == PiiCategory.PHONE
    assert "order_id" not in cats


def test_description_triggers():
    c = _c([ColumnSpec(name="field_1", type="VARCHAR(50)",
                       description="Customer email address")])
    tags = pii.detect(c)
    assert tags and tags[0].category == PiiCategory.EMAIL


def test_declared_flag_reported():
    c = _c([ColumnSpec(name="email_address", type="VARCHAR(50)", pii=PiiCategory.EMAIL)])
    tags = pii.detect(c)
    assert tags[0].declared == "email"


def test_nested_paths():
    c = _c([ColumnSpec(name="user", type="struct", fields=[
        ColumnSpec(name="email_addr", type="VARCHAR(50)")])])
    tags = pii.detect(c)
    assert tags[0].path == "user.email_addr"


def test_apply_tags_writes_pii_key(write_contract):
    src = """name: x
version: 1.0.0
dataset: d
owner: o
format: sql
columns:
  - name: email_address
    type: VARCHAR(50)
  - name: order_id
    type: INT
"""
    p = write_contract(src)
    c, _, doc = contract_io.load_contract(p)
    tags = pii.detect(c)
    n = pii.apply_tags(doc, tags)
    contract_io.write_atomic(p, doc)
    out = open(p).read()
    assert n == 1 and "pii: email" in out and "order_id" in out


def test_apply_tags_never_clobbers(write_contract):
    src = """name: x
version: 1.0.0
dataset: d
owner: o
format: sql
columns:
  - name: email_address
    type: VARCHAR(50)
    pii: false
"""
    p = write_contract(src)
    c, _, doc = contract_io.load_contract(p)
    # declared `pii: false` -> detect still tags it (name heuristic) but
    # apply_tags only writes when there is no pii key at all
    tags = pii.detect(c)
    n = pii.apply_tags(doc, tags)
    contract_io.write_atomic(p, doc)
    out = open(p).read()
    assert out.count("pii:") == 1
