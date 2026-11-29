import pytest

from dash_router import MorphGroup, morph


def test_morph_single_and_multi_part_keys():
    assert morph("hero-title") == {"data-morph": "hero-title"}
    assert morph("order", 1003, child=".badge", alias=("row", 2)) == {
        "data-morph": "order:1003",
        "data-morph-child": ".badge",
        "data-morph-alias": "order@alias:row:2",
    }


def test_morph_requires_key():
    with pytest.raises(ValueError, match="at least one"):
        morph()


def test_morph_group_explicit_and_automatic_prefixes():
    explicit = morph.group("risk-step")
    assert isinstance(explicit, MorphGroup)
    assert explicit("abc", "fetch-data", child=".icon", alias=(0, "fetch-data")) == {
        "data-morph": "risk-step:abc:fetch-data",
        "data-morph-child": ".icon",
        "data-morph-alias": "risk-step@alias:0:fetch-data",
    }
    assert explicit.alias(0, "fetch-data", child=".icon") == {
        "data-morph": "risk-step@alias:0:fetch-data",
        "data-morph-child": ".icon",
    }

    auto_a = morph.group()
    auto_b = morph.group()
    assert auto_a.prefix != auto_b.prefix
    assert "test_morph:" in auto_a.prefix
    assert auto_a("id")["data-morph"].startswith(auto_a.prefix)
    assert auto_a(1, alias=0)["data-morph-alias"] == auto_a.alias(0)["data-morph"]
