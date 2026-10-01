from unittest.mock import Mock, patch

import pytest

from backend.domain.state import AgentState
from backend.services.runtime import QARuntime


def runtime(errors, **kwargs):
    adapter = Mock()
    adapter.navigate.side_effect = errors
    instance = QARuntime(adapter, lambda *_: None, vision_evaluator=False,
                         semantic_evaluator=lambda **_: None, **kwargs)
    instance.graph = Mock()
    instance.graph.invoke.side_effect = lambda state, **_: state
    return instance


@patch('backend.services.runtime.time.sleep')
def test_recovers_transient_navigation_without_repeating_graph(sleep):
    r = runtime([RuntimeError('net::ERR_TIMED_OUT'), None])
    state = r.run('test', start_url='/')
    assert r.adapter.navigate.call_count == 2
    assert r.graph.invoke.call_count == 1
    assert state.retry_count == 1
    assert len(state.navigation_errors) == 1
    assert 'ERR_TIMED_OUT' in state.navigation_errors[0]['error']


@patch('backend.services.runtime.time.sleep')
def test_stops_after_three_attempts_and_retains_all_failures(sleep):
    r = runtime([RuntimeError('net::ERR_CONNECTION_RESET') for _ in range(3)])
    state = r.run('test')
    assert state.test_status == 'error'
    assert r.adapter.navigate.call_count == 3
    assert state.retry_count == 2
    assert len(state.navigation_errors) == 3
    r.graph.invoke.assert_not_called()


@pytest.mark.parametrize('error', ['net::ERR_CERT_AUTHORITY_INVALID',
                                   'net::ERR_NAME_NOT_RESOLVED',
                                   'Page.goto: Timeout 60000ms exceeded'])
def test_does_not_retry_other_navigation_errors(error):
    r = runtime([RuntimeError(error)])
    state = r.run('test')
    assert state.test_status == 'error'
    assert state.retry_count == 0
    r.adapter.navigate.assert_called_once()


def test_cancellation_during_backoff_prevents_retry():
    cancelled = [False]
    r = runtime([RuntimeError('net::ERR_TIMED_OUT')], cancel_check=lambda: cancelled[0])
    with patch('backend.services.runtime.time.sleep', side_effect=lambda _: cancelled.__setitem__(0, True)):
        state = r.run('test')
    assert state.test_status == 'cancelled'
    assert state.retry_count == 0
    r.adapter.navigate.assert_called_once()


def test_budget_expiry_during_backoff_prevents_retry():
    r = runtime([RuntimeError('net::ERR_TIMED_OUT')], timeout_seconds=10)
    state = AgentState(goal='test')
    with patch('backend.services.runtime.time.sleep', side_effect=lambda _: setattr(state, 'started_at', state.started_at - 20)):
        assert not r._navigate_initial(state, '/')
    assert state.test_status == 'review'
    assert state.retry_count == 0
    r.adapter.navigate.assert_called_once()
