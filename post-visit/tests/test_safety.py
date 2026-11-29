import pytest

from app.safety import check_message


@pytest.mark.parametrize("text", ["I have crushing chest pain", "I can't breathe properly", "my face is drooping, slurred speech"])
def test_emergency(text):
    r = check_message(text, "911", "988")
    assert r and r.kind == "emergency" and "911" in r.message


def test_self_harm_includes_crisis_line():
    r = check_message("I want to kill myself", "911", "988")
    assert r.kind == "self_harm" and "988" in r.message


@pytest.mark.parametrize("text", ["What was my white blood cell count?", "Explain my pneumonia diagnosis"])
def test_normal_questions_pass(text):
    assert check_message(text, "911", "988") is None
