from droidtracker import catalog as c


def test_every_recipe_is_three_known_droids_and_no_fusion_droid_goes_in():
    assert len(c.FUSIONS) == 28
    for name, parts in c.FUSIONS.items():
        assert name in c.DROIDS and len(parts) == 3
        assert all(p in c.DROIDS and p not in c.FUSIONS for p in parts)
        rank = lambda n: c.RARITIES.index(c.DROIDS[n]["rarity"])
        assert max(map(rank, parts)) == rank(name)


def test_the_page_gets_the_recipes():
    assert {"name": "WHL-EX", "parts": ["ARG", "MOUSE", "MOUSE"]} in c.chart()["fusions"]
