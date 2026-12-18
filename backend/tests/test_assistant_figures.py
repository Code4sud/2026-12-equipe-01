from app.routers.assistant import _answer_numbers, _numeric_values


def test_french_thousands_separators_are_read_as_one_number():
    data = {"total_value_excl_tax": 149746.69, "items": [{"tied_up_value_excl_tax": 56026.74}]}
    verified = _numeric_values(data)
    for answer in (
        "Cela immobilise 149 746,69 € HT.",
        "Cela immobilise 149\u00a0746,69 € HT.",
        "Cela immobilise 149\u202f746,69 € HT, dont 56 026,74 € pour 0001-00408.",
    ):
        assert _answer_numbers(answer) <= verified, answer


def test_plain_numbers_and_identifiers():
    assert _answer_numbers("938 pièces à MAG_03 depuis 268 mois") == {"938", "268"}
    assert _answer_numbers("La pièce 0001-00408 coûte 59,73 €") == {"59.73"}


def test_invented_figure_is_still_caught():
    verified = _numeric_values({"total_value_excl_tax": 149746.69})
    assert not _answer_numbers("environ 150 000 €") <= verified
