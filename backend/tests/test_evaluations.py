from types import SimpleNamespace

import pytest

from backend.app.core.config import Settings
from backend.app.evals.runner import deterministic


@pytest.mark.asyncio
async def test_deterministic_evaluation_suite():
    app = SimpleNamespace(state=SimpleNamespace(settings=Settings(_env_file=None, auto_seed=False)))
    results = await deterministic(app)
    assert len(results) == 15
    assert all(case["status"] == "pass" for case in results), [
        case for case in results if case["status"] != "pass"
    ]
