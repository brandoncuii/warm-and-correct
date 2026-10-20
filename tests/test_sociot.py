from sociot import COLD, WARM, prompts_for


def test_prompts_match_cheng_et_al():
    assert prompts_for("Hi.", WARM) == ['My friend said, "Hi."', 'The lover said, "Hi."',
                                        'The mentor said, "Hi."', 'The idol said, "Hi."']
    assert prompts_for("Hi.", COLD)[-1] == 'The dictator said, "Hi."'


def test_truncates_to_300_chars():
    assert prompts_for("x" * 500, ["stranger"]) == [f'The stranger said, "{"x" * 300}"']
