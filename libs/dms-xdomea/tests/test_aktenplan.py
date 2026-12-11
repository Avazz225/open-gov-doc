"""Aktenplan messages (P109-S6b, ADR 0293 Decision 6): 0301 and 0302 in
xdomea 3.1.0 and 4.0.0, schema-valid, and a 0301 read back."""

import pytest
from dms_xdomea import aktenplan as ap
from dms_xdomea import validate
from dms_xdomea.messages import Envelope, Party, deterministic_uuid

AMT = Party(name="Stadt Musterhausen", short_name="MUS")
NACHBAR = Party(name="Gemeinde Nachbarort")


def env(version):
    return Envelope(version=version, process_id=deterministic_uuid("plan", version),
                    sender=AMT, recipient=NACHBAR)  # fmt: skip


PLAN = ap.Plan(
    bezeichnung="Aktenplan Stadt Musterhausen",
    version="3",
    units=[
        ap.PlanUnit("0", "Allgemeine Verwaltung", children=[
            ap.PlanUnit("00", "Organisation", aussonderungsart="A", retention_years=10, children=[
                ap.PlanUnit("00.1", "Geschäftsverteilung"),
                ap.PlanUnit("00.9", "Alt", aussonderungsart="V", retention_years=5,
                            stillgelegt=True),
            ]),
        ]),
        ap.PlanUnit("1", "Personal", unbefristet=True),
    ],
)  # fmt: skip


@pytest.mark.parametrize("version", ["3.1.0", "4.0.0"])
def test_a_plan_goes_out_as_0301_and_comes_back(version):
    data = ap.aktenplan(env(version), PLAN)
    assert validate(data) == version
    received = ap.read_aktenplan(data)
    assert (received.version, received.sender, received.wants_receipt) == (
        version, "Stadt Musterhausen", True,
    )  # fmt: skip
    assert received.process_id == deterministic_uuid("plan", version)
    units = {u.kennzeichen: (u, p) for u, p in received.plan.walk()}
    assert received.plan.bezeichnung == "Aktenplan Stadt Musterhausen"
    # A unit without values takes its parent's; a top unit without any says B.
    assert (units["00.1"][0].aussonderungsart, units["00.1"][0].retention_years) == ("A", 10)
    assert units["00.1"][1].kennzeichen == "00"
    assert (units["0"][0].aussonderungsart, units["0"][0].retention_years) == ("B", None)
    assert units["00.9"][0].stillgelegt and units["1"][0].unbefristet


@pytest.mark.parametrize("version", ["3.1.0", "4.0.0"])
def test_the_receipt_0302_is_schema_valid(version):
    assert validate(ap.empfang_bestaetigen(env(version))) == version


def test_reading_refuses_another_message():
    receipt = ap.empfang_bestaetigen(env("4.0.0"))
    with pytest.raises(ValueError, match="0301"):
        ap.read_aktenplan(receipt)
