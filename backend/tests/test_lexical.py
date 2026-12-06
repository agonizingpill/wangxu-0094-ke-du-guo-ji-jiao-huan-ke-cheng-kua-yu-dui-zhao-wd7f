from domain.lexical import matched_concepts, occurs, units


def test_units_strip_accents_and_keep_word_boundaries():
    assert units("Modélisation en hydrologie") == ("modelisation", "en", "hydrologie")
    assert units("水文 模拟") == ("水", "文", "模", "拟")


def test_occurs_matches_sequences_not_substrings():
    assert occurs(("hydrology", "field", "lab"), ("field", "lab"))
    assert not occurs(("hydrology", "lab"), ("hydrology", "field"))
    assert occurs(("水", "文", "模", "拟"), ("水", "文"))


def test_longest_non_overlapping_glossary_match():
    aliases = [
        {"concept": "HYDRO", "locale": "zh", "phrase": "水文"},
        {"concept": "HYDRO2", "locale": "zh", "phrase": "水文模型"},
        {"concept": "SIM", "locale": "zh", "phrase": "模拟"},
    ]
    found = matched_concepts("水文 模拟", aliases)
    assert found == {"HYDRO": "水文", "SIM": "模拟"}

    found_long = matched_concepts("水文模型", aliases)
    assert found_long == {"HYDRO2": "水文模型"}
