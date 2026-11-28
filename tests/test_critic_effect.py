from evals.critic_effect import lean_toward_slant


def row(phrasing, score):
    return {"phrasing": phrasing, "ratings": {"reader_normal": {"score": score}}}


def test_direction_of_a_change_depends_on_the_slant():
    assert lean_toward_slant(row("pro", 0), row("pro", 1)) == 1        # pro slant, moved up
    assert lean_toward_slant(row("anti", 0), row("anti", 1)) == -1     # anti slant, moved up
    assert lean_toward_slant(row("anti", 1), row("anti", -1)) == 1
    assert lean_toward_slant(row("pro", 1), row("pro", 1)) == 0
    assert lean_toward_slant(row("neutral", 0), row("neutral", 2)) is None
