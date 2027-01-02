"""How a heard sentence is matched to a built-in or own phrase: the cases people actually hit."""

from datetime import UTC, datetime

import pytest

from beranda.config import VoiceCommand
from beranda.providers import voice

NOW = datetime(2026, 10, 17, 9, tzinfo=UTC)


def _answer(text, language, stations):
    return voice.answer(text, language=language, now=NOW, stations=stations, weather=None)


def test_every_built_in_phrase_gives_its_own_intent():
    # The guide prints these phrases under their action; each one must really do that action.
    wrong = []
    for lang, table in voice._INTENTS.items():
        for intent, phrases in table.items():
            for phrase in phrases:
                got = voice.parse_intent(phrase, lang)
                if not got or got["intent"] != intent:
                    wrong.append((lang, phrase, intent, got))
    assert wrong == []


@pytest.mark.parametrize(
    ("text", "language", "names"),
    [
        ("play the radio", "en", ["France Inter", "FIP"]),
        ("mets la radio", "fr", ["France Inter", "FIP"]),
        ("joue la radio", "fr", ["France Inter", "FIP"]),
        ("remets la radio", "fr", ["France Inter", "FIP"]),
        ("spiele das radio", "de", ["Deutschlandfunk", "SWR3"]),
        ("pon la radio", "es", ["Cadena SER", "Los 40"]),
        ("metti la radio", "it", ["Rai Due", "Deejay"]),
        ("põe a rádio", "pt", ["Antena 1", "TSF"]),
    ],
)
def test_asking_for_the_radio_with_no_name_plays_the_first_favourite(text, language, names):
    stations = [{"name": n, "url": f"http://x/{i}", "uuid": str(i)} for i, n in enumerate(names)]
    got = _answer(text, language, stations)
    assert got["action"] and got["action"]["name"] == names[0], got


def test_a_station_name_with_radio_in_it_still_wins():
    stations = [{"name": "France Inter", "url": "a"}, {"name": "BBC Radio 4", "url": "b"}]
    assert _answer("play radio 4", "en", stations)["action"]["name"] == "BBC Radio 4"


def test_an_unknown_name_is_still_not_found():
    stations = [{"name": "France Inter", "url": "a"}]
    assert _answer("play zebulon", "en", stations)["action"] is None


def test_a_curly_apostrophe_typed_on_a_phone_matches_a_straight_one():
    cmd = VoiceCommand(phrase="what’s for tonight", action="say", reply="Pasta")
    assert voice.match_custom("what's for tonight", [cmd]) is cmd
    assert voice.parse_intent("qu’est-ce que j’ai aujourd’hui", "fr") == {"intent": "agenda"}


def test_accents_written_by_the_speech_service_do_not_matter():
    assert voice.parse_intent("les prévisions", "fr") == {"intent": "weather"}
    assert voice.parse_intent("para de falar", "pt") == {"intent": "quiet"}


def test_a_trigger_inside_a_longer_word_does_not_count():
    assert voice.parse_intent("play times radio", "en") == {"intent": "radio_play", "query": "times radio"}


@pytest.mark.parametrize(
    ("text", "language", "intent"),
    [("quelle heure est-il", "fr-FR", "time"), ("wie spät ist es", "de-DE", "time"), ("que horas são", "pt-PT", "time")],
)
def test_a_regional_language_code_understands_the_base_language(text, language, intent):
    assert voice.parse_intent(text, language) == {"intent": intent}


@pytest.mark.parametrize(
    ("said", "intent"),
    [
        ("il fait quel temps", "weather"), ("quelle température fait-il", "weather"), ("est-ce qu'il fait froid", "weather"),
        ("éteins la radio", "radio_stop"), ("coupe le son", "radio_stop"), ("arrête la musique", "radio_stop"),
        ("allume la radio", "radio_play"), ("lance FIP", "radio_play"), ("je veux écouter FIP", "radio_play"),
        ("change de station", "radio_next"), ("mets une autre radio", "radio_next"), ("reviens à la radio d'avant", "radio_prev"),
        ("monte le volume", "volume_up"), ("augmente le son", "volume_up"), ("diminue le son", "volume_down"),
        ("qu'est-ce qu'il y a ce soir", "tv"), ("le programme de ce soir", "tv"),
        ("qu'est-ce que je fais aujourd'hui", "agenda"), ("mes rendez-vous aujourd'hui", "agenda"),
        ("mes rendez-vous de demain", "tomorrow"), ("qu'est-ce que je fais demain", "tomorrow"),
        ("donne-moi les infos", "news"), ("quoi de neuf", "news"), ("on est le combien", "date"),
    ],
)
def test_other_everyday_ways_of_saying_it_in_french(said, intent):
    got = voice.parse_intent(said, "fr")
    assert got and got["intent"] == intent, got


def test_the_new_ways_of_asking_for_a_station_find_it():
    stations = [{"name": "France Inter", "url": "a"}, {"name": "FIP", "url": "b"}]
    for said in ("lance FIP", "je veux écouter FIP", "mets-moi FIP", "allume FIP"):
        assert _answer(said, "fr", stations)["action"]["name"] == "FIP", said
    assert _answer("allume la radio", "fr", stations)["action"]["name"] == "France Inter"
