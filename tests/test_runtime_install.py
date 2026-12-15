"""Package drift must be visible before the app can launch the helper."""

import pytest

from scripts.verify_runtime import verify


@pytest.mark.parametrize(
    "fault", ["same", "old", "module", "missing", "extra", "editable", "empty"]
)
def test_noneditable_runtime_matches_exact_source(tmp_path, fault):
    source = tmp_path / "copy A"
    installed = tmp_path / "copy B"
    for root in (source, installed):
        (root / "adapters").mkdir(parents=True)
        if fault != "empty":
            (root / "adapters/local.py").write_bytes(b"# current")
            (root / "menu_topics.json").write_bytes(b"[]")
    (installed / "__pycache__").mkdir()
    (installed / "__pycache__/cli.pyc").write_bytes(b"cache")
    if fault == "same":
        assert verify(source, installed) == 2
        return
    if fault == "editable":
        installed = source
    if fault == "missing":
        (source / "module.py").write_bytes(b"")
    if fault == "old":
        (installed / "menu_topics.json").write_bytes(b"{}")
    if fault == "module":
        (installed / "adapters/local.py").write_bytes(b"# earlier")
    if fault == "extra":
        (installed / "retired.py").write_bytes(b"")
    with pytest.raises(ValueError) as err:
        verify(source, installed)
    assert str(tmp_path) not in str(err.value)
