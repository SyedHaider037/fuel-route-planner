import pytest
from django.core.cache import cache


@pytest.fixture(autouse=True)
def empty_cache():
    """ORS answers are cached; every test starts without them."""
    cache.clear()
    yield
    cache.clear()
