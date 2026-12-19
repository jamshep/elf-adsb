import pytest

from ticker import region
from ticker.preview import EXAMPLE_REGION


@pytest.fixture(autouse=True)
def _no_region():
    """Each test starts with no region set (the renderer's default) and leaves none behind."""
    region.use(region.Region())
    yield
    region.use(region.Region())


@pytest.fixture
def seattle():
    """The region a Seattle .env sets up: SEA by its city, BFI and PAE by code."""
    region.use(EXAMPLE_REGION)
    return EXAMPLE_REGION
