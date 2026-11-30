from narrative_graph.entities import AliasResolver, normalize, unique_pairs


def test_normalize_strips_titles_possessives_and_disambiguators():
    assert normalize("Mr. Frodo") == "Frodo"
    assert normalize("Frodo's") == "Frodo"
    assert normalize("King Théoden") == "Théoden"
    assert normalize("Aragorn (character)") == "Aragorn"
    assert normalize("the War of the Ring") == "War of the Ring"
    assert normalize("  ") == ""


def test_resolver_maps_partial_names_to_unique_full_name():
    r = AliasResolver(["Frodo Baggins", "Bilbo Baggins", "Samwise Gamgee", "Gandalf"])
    assert r.resolve("Frodo") == "Frodo Baggins"
    assert r.resolve("Mr. Frodo's") == "Frodo Baggins"
    assert r.resolve("Gamgee") == "Samwise Gamgee"
    assert r.resolve("gandalf") == "Gandalf"


def test_resolver_leaves_ambiguous_and_unknown_names_alone():
    r = AliasResolver(["Frodo Baggins", "Bilbo Baggins"])
    assert r.resolve("Baggins") == "Baggins"      # could be either: don't guess
    assert r.resolve("Tom Bombadil") == "Tom Bombadil"
    assert r.resolve("Mr.") is None


def test_unique_pairs_are_sorted_and_deduplicated():
    assert unique_pairs(["Sam", "Frodo", "Sam", "Gollum"]) == [
        ("Frodo", "Gollum"), ("Frodo", "Sam"), ("Gollum", "Sam")]
    assert unique_pairs(["Frodo"]) == []


def test_nickname_prefix_only_when_unique():
    r = AliasResolver(["Samwise Gamgee", "Peregrin Took", "Meriadoc Brandybuck", "Merry Old Man"])
    assert r.resolve("Sam") == "Samwise Gamgee"
    assert r.resolve("Pe") == "Pe"           # too short to trust
    assert r.resolve("Mer") == "Mer"         # matches two characters: don't guess
