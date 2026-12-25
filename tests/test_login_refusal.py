"""A busy server is retried; a wrong password still asks for sign-in."""

import pytest

from custom_components.robovac_mqtt.api.cloud import (
    EufyLogin,
    EufyLoginError,
    EufyServerBusy,
)


@pytest.mark.parametrize(
    ("refusal", "error"),
    [
        ((429, ""), EufyServerBusy),
        ((503, ""), EufyServerBusy),
        ((200, "1 Too many attempts, try again later"), EufyServerBusy),
        ((200, "26006 wrong password"), EufyLoginError),
        ((401, ""), EufyLoginError),
    ],
)
async def test_refusal_kind(refusal, error):
    login = EufyLogin("a@example.com", "x", "id", websession=object())

    async def refuse(config):
        login.eufyApi.refusals.append(refusal)

    login.eufyApi._attempt_login = refuse
    with pytest.raises(error):
        await login.login({"mqtt": True})


def test_busy_goes_down_the_retry_path():
    """Setup retries on OSError, so the busy error must be one."""
    assert issubclass(EufyServerBusy, OSError)
    assert not issubclass(EufyServerBusy, EufyLoginError)
