"""Standard Webhooks signatures (P105-S33)."""

from integration_service import signing


def test_reference_vector_of_the_standard():
    # The example of the Standard Webhooks specification.
    secret = "whsec_MfKQ9r8GKYqrTwjUPD8ILPZIo2LaLaSw"
    body = b'{"test": 2432232314}'
    assert (
        signing.sign(secret, "msg_p5jXN8AQM9LWM0D4loKWxJek", 1614265330, body)
        == "v1,g0hM9SsE+OTPJTGt/tmIKtSyZlE3uFJELVlNIOLJ1OE="
    )


def test_round_trip_rotation_and_replay_window():
    old, new = signing.new_secret(), signing.new_secret()
    assert new.startswith("whsec_") and old != new
    body = b'{"type":"document.created"}'
    headers = signing.headers([new, old], "msg_1", 1_800_000_000, body)
    assert len(headers["webhook-signature"].split()) == 2
    assert signing.verify(new, headers, body, now=1_800_000_010)
    assert signing.verify(old, headers, body, now=1_800_000_010)
    assert not signing.verify(signing.new_secret(), headers, body, now=1_800_000_010)
    assert not signing.verify(new, headers, body + b" ", now=1_800_000_010)
    assert not signing.verify(new, headers, body, now=1_800_000_000 + 301)
