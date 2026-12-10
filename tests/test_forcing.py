import pytest

from trace_atbasar.common import TraceError
from trace_atbasar.forcing import build_profile, check_paired_profiles, mass_balance, volume_m3


def test_absolute_stage_at_gauge_and_downstream_sign():
    profile = build_profile([0, 30], [110, 111], [200, 500, 2000], 500, [0.001, 0.002])
    assert profile.stages_m[0] == pytest.approx((110.3, 110.0, 108.5))
    assert profile.stages_m[1] == pytest.approx((111.6, 111.0, 108.0))
    with pytest.raises(TraceError):
        check_paired_profiles(
            {"A": profile.content_sha256, "B": "other"},
            profile.content_sha256,
            planned_arms={"A", "B"},
        )


def test_triangle_flow():
    assert volume_m3([0, 1200, 3600], [0, 6, 0]) == 10800.0


def test_signed_flow_crossing_and_internal_transfer():
    # 10s ramp from -4 to +4: 10 m³ out, 10 m³ in. A sustained pump removes 20 m³.
    # Internal transfer between the two storage cells: 30 m³ in opposite directions.
    change = (-30) + (30 - 20)
    report = mass_balance([0, 10], {"river": [-4, 4]}, [0, 0], [0, 0], [2, 2], change, 1)
    assert report["gross_in_m3"] == 10.0
    assert report["absolute_residual_m3"] == 0
    wrong = mass_balance(
        [0, 10], {"river": [-4, 4], "double_count": [3, 3]}, [0, 0], [0, 0], [2, 2], change, 1
    )
    assert wrong["absolute_residual_m3"] == 30


def test_pair_requires_every_planned_arm():
    with pytest.raises(TraceError):
        check_paired_profiles({"A": "a" * 64}, "a" * 64, planned_arms={"A", "B"})
