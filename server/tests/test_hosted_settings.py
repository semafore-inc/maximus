"""The settings of a hosted model. A screen goes to a service only if somebody has said so."""

import pytest

from maximus_server.settings import BadSettings, Settings

BASE = {
    "MAXIMUS_MODEL_FILE": "models/one.json",
    "MAXIMUS_MODEL_SERVICE": "openrouter",
    "MAXIMUS_MODEL_KEY": "a-key-for-tests",
}


def read(**more):
    return Settings.from_env({k: v for k, v in {**BASE, **more}.items() if v is not None})


def test_the_service_knows_its_address_and_there_are_limits_from_the_start():
    settings = read()
    assert settings.model_url == "https://openrouter.ai/api/v1"
    assert settings.hosted.service == "openrouter"
    assert settings.hosted.usd_per_day > 0
    assert settings.hosted.usd_per_session > 0
    assert (settings.hosted.model, settings.hosted.provider, settings.hosted.thinking) == (None, None, None)


def test_reading_ahead_is_off_unless_somebody_wants_to_pay_for_it():
    assert not read().read_ahead
    assert read(MAXIMUS_READ_AHEAD="yes").read_ahead
    own = {"MAXIMUS_MODEL": "m", "MAXIMUS_MODEL_URL": "http://model:8000/v1"}
    assert not Settings.from_env(own).read_ahead
    assert Settings.from_env(own).hosted is None


def test_no_message_goes_out_without_a_question_unless_somebody_sets_it():
    assert not read().direct_messages
    assert read(MAXIMUS_DIRECT_MESSAGES="yes").direct_messages
    with pytest.raises(BadSettings, match="yes or no"):
        read(MAXIMUS_DIRECT_MESSAGES="1")


def test_everything_can_be_set():
    settings = read(
        MAXIMUS_MODEL="org/model", MAXIMUS_MODEL_PROVIDER="some/fp8", MAXIMUS_MODEL_THINKING="low",
        MAXIMUS_MODEL_USD_PER_DAY="3.5", MAXIMUS_MODEL_USD_PER_SESSION="0.25",
        MAXIMUS_MODEL_SPENT_FILE="/data/spent.json", MAXIMUS_MODEL_URL="http://127.0.0.1:9/v1",
    )  # fmt: skip
    hosted = settings.hosted
    assert (hosted.model, hosted.provider, hosted.thinking) == ("org/model", "some/fp8", "low")
    assert (hosted.usd_per_day, hosted.usd_per_session) == (3.5, 0.25)
    assert str(hosted.spent_file) == "/data/spent.json"
    assert settings.model_url == "http://127.0.0.1:9/v1"


@pytest.mark.parametrize(
    ("more", "about"),
    [
        ({"MAXIMUS_MODEL_SERVICE": "somebody"}, "openrouter"),
        ({"MAXIMUS_MODEL_KEY": None}, "KEY"),
        ({"MAXIMUS_MODEL_KEY": "two words"}, "KEY"),
        ({"MAXIMUS_MODEL_KEY": "kéy"}, "KEY"),
        ({"MAXIMUS_MODEL_FILE": None}, "MAXIMUS_MODEL_FILE"),
        ({"MAXIMUS_MODEL_URL": "http://service.example/v1"}, "https"),
        ({"MAXIMUS_MODEL_URL": "https://a:b@service.example/v1"}, "address"),
        ({"MAXIMUS_MODEL_URL": "https://service.example/v1?x=1"}, "address"),
        ({"MAXIMUS_CHECK_MODEL": "other"}, "CHECK_MODEL"),
        ({"MAXIMUS_CHECK_MODEL_FILE": "other.json"}, "CHECK_MODEL"),
        ({"MAXIMUS_CHECK_MODEL_URL": "https://service.example/v1"}, "CHECK_MODEL"),
        ({"MAXIMUS_MODEL_USD_PER_DAY": "0"}, "PER_DAY"),
        ({"MAXIMUS_MODEL_USD_PER_DAY": "nan"}, "PER_DAY"),
        ({"MAXIMUS_MODEL_USD_PER_DAY": "a lot"}, "PER_DAY"),
        ({"MAXIMUS_MODEL_KEY_LIMIT": "5"}, "KEY_LIMIT"),
        ({"MAXIMUS_MODEL_USD_PER_SESSION": "-1"}, "PER_SESSION"),
        ({"MAXIMUS_MODEL_USD_PER_SESSION": "1001"}, "PER_SESSION"),
        ({"MAXIMUS_MODEL_THINKING": "a bit"}, "THINKING"),
    ],
)
def test_bad_settings_say_what_is_wrong_and_never_the_key(more, about):
    with pytest.raises(BadSettings) as bad:
        read(**more)
    assert about in str(bad.value)
    for secret in ("a-key-for-tests", "two words", "kéy", "a:b"):
        assert secret not in str(bad.value)


@pytest.mark.parametrize("url", ["https://openrouter.ai/api/v1", "https://eu.OpenRouter.ai/api/v1"])
def test_a_service_is_never_asked_as_if_it_were_our_own_machine(url):
    """Without the rules for privacy and money, that is."""
    own = {"MAXIMUS_MODEL": "m", "MAXIMUS_MODEL_URL": "http://model:8000/v1"}
    with pytest.raises(BadSettings, match="MAXIMUS_MODEL_SERVICE"):
        Settings.from_env({**own, "MAXIMUS_MODEL_URL": url})
    with pytest.raises(BadSettings, match="MAXIMUS_MODEL_SERVICE"):
        Settings.from_env({**own, "MAXIMUS_CHECK_MODEL": "c", "MAXIMUS_CHECK_MODEL_URL": url})


@pytest.mark.parametrize(
    "name", ["PROVIDER", "THINKING", "USD_PER_DAY", "USD_PER_SESSION", "SPENT_FILE", "KEY_LIMIT"]
)  # fmt: skip
def test_a_limit_that_nobody_would_keep_is_refused(name):
    own = {"MAXIMUS_MODEL": "m", "MAXIMUS_MODEL_URL": "http://model:8000/v1", f"MAXIMUS_MODEL_{name}": "1"}
    with pytest.raises(BadSettings, match="MAXIMUS_MODEL_SERVICE"):
        Settings.from_env(own)


def test_the_key_can_stand_in_a_file(tmp_path):
    file = tmp_path / "model-key"
    file.write_text("from-a-file\n")
    settings = read(MAXIMUS_MODEL_KEY=None, MAXIMUS_MODEL_KEY_FILE=str(file))
    assert settings.model_key == "from-a-file"
    assert "from-a-file" not in repr(settings)
    with pytest.raises(BadSettings, match="not both"):
        read(MAXIMUS_MODEL_KEY_FILE=str(file))
    with pytest.raises(BadSettings, match="MAXIMUS_MODEL_KEY_FILE"):
        read(MAXIMUS_MODEL_KEY=None, MAXIMUS_MODEL_KEY_FILE=str(tmp_path / "none"))
    file.write_text(" \n")
    with pytest.raises(BadSettings, match="MAXIMUS_MODEL_KEY_FILE"):
        read(MAXIMUS_MODEL_KEY=None, MAXIMUS_MODEL_KEY_FILE=str(file))


def test_a_limit_in_all_needs_a_file_that_remembers_it():
    more = {"MAXIMUS_MODEL_USD_IN_ALL": "4.80"}
    with pytest.raises(BadSettings, match="SPENT_FILE"):
        Settings.from_env({**BASE, **more})
    hosted = Settings.from_env({**BASE, **more, "MAXIMUS_MODEL_SPENT_FILE": "~/spent.json"}).hosted
    assert hosted.usd_in_all == 4.8
    assert hosted.spent_file.is_absolute()


def test_providers_have_an_order():
    named = {**BASE, "MAXIMUS_MODEL_PROVIDER": " first/fp8, second ,"}
    assert Settings.from_env(named).hosted.providers == ("first/fp8", "second")
    assert Settings.from_env(BASE).hosted.providers == ()
