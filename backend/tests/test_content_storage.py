from utils.content_storage import retained_text_preview


def test_retained_text_preview_caps_long_text():
    text = "abcdef"

    assert retained_text_preview(text, 3) == "abc"


def test_retained_text_preview_leaves_short_text_unchanged():
    text = "abc"

    assert retained_text_preview(text, 10) == text
