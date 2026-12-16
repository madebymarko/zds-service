from zds.domain.classification import (
    KINDS_FOR,
    LABELS,
    Classification,
    InstallationKind,
    classifications_for,
    label,
)


def test_every_classification_is_mapped_and_labelled() -> None:
    assert set(KINDS_FOR) == set(Classification)
    assert set(LABELS) == set(Classification)
    assert all(LABELS[c] for c in Classification)


def test_every_kind_has_classifications_including_other() -> None:
    for kind in InstallationKind:
        options = classifications_for(kind)
        assert options
        assert Classification.other in options


def test_classifications_are_scoped_to_their_system() -> None:
    gate = classifications_for(InstallationKind.gate)
    assert Classification.gate_not_opening in gate
    assert Classification.cctv_no_picture not in gate
    assert Classification.mains_power in gate


def test_label_reads_as_a_client_would_describe_it() -> None:
    assert label(Classification.gate_not_opening) == "Gate will not open"
