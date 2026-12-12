from eurofin.concepts import LINE_ITEMS, items_for


def test_names_are_unique_snake_case() -> None:
    names = [i.name for i in LINE_ITEMS]
    assert len(names) == len(set(names))
    assert all(n == n.lower() and " " not in n for n in names)


def test_only_standard_ifrs_concepts_are_mapped() -> None:
    for item in LINE_ITEMS:
        assert item.concepts, item.name
        assert all(c.startswith("ifrs-full:") for c in item.concepts), item.name


def test_balance_items_are_instants_and_flows_are_durations() -> None:
    assert all(i.instant for i in items_for("balance"))
    assert not any(i.instant for i in items_for("income") + items_for("cash_flow"))


def test_about_thirty_items_or_more() -> None:
    assert len(LINE_ITEMS) >= 30
