"""Keep the publishing check consistent with the scored solver capture."""
from workspace import runner
from workspace.package import need


def published_model(session, verifier, rollout, *, observed, stream, models, calls):
    """Return the single observed response revision without modifying the record."""
    expected = runner.MODEL
    need(verifier.get('model') == rollout.get('model') == expected, 'wrong requested solver')
    need(type(calls) is int and calls > 0 and
         calls == verifier.get('tool_calls') == rollout.get('tool_calls'),
         'solver tool count differs from the release')
    actual = runner._solver_identity(session, verifier)
    need(actual in (expected, runner.DISCOVERY_REVISION), 'missing observed revision')
    need(set(observed) == {actual} and set(stream) <= {actual},
         'mixed assistant or stream revisions')
    need(set(models) == {expected, actual}, 'unexpected release model labels')
    return actual
