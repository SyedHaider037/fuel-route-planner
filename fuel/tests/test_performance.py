"""N2: the server's own work (stop search + fuel plan) on a coast-to-coast route stays under 200 ms."""

import time

import numpy as np
from django.conf import settings

from fuel.planner import plan_fuel
from fuel.stops import get_stop_index

# New York -> Pittsburgh -> Chicago -> Omaha -> Denver -> Flagstaff -> Los Angeles, as 20,000 points
# (a real ORS coast-to-coast line has about that many).
WAYPOINTS = np.array([[-74.0, 40.7], [-80.0, 40.4], [-87.6, 41.9], [-95.9, 41.3], [-104.9, 39.7],
                      [-111.7, 35.2], [-118.2, 34.0]])


def coast_to_coast(points=20_000):
    s = np.linspace(0, len(WAYPOINTS) - 1, points)
    i = np.minimum(s.astype(int), len(WAYPOINTS) - 2)
    f = (s - i)[:, None]
    return (WAYPOINTS[i] * (1 - f) + WAYPOINTS[i + 1] * f).tolist()


def test_stop_search_and_plan_take_under_200_ms():
    route, index = coast_to_coast(), get_stop_index()  # the one-time load is not part of a request
    best = float("inf")
    for _ in range(3):  # best of three, so a busy CI machine does not make it flaky
        began = time.perf_counter()
        stops = index.along_route(route, settings.STOP_CORRIDOR_MILES, 2800)
        plan = plan_fuel(stops, 2800, range_miles=settings.FUEL_RANGE_MILES, mpg=settings.FUEL_MPG,
                         start_tank_free=settings.START_TANK_FREE)
        best = min(best, time.perf_counter() - began)
    assert plan.purchases, "a 2,800-mile trip must buy fuel"
    assert best < 0.2, f"took {best * 1000:.0f} ms"
