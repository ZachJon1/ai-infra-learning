from math import ceil
from itertools import combinations

# Architecture assumptions (synthetic, not measured)
ZONES = 3
FAILURES_TO_TOLERATE = 1
THROUGHPUT_PER_REPLICA = 100
TARGET_FRACTION = 0.80
GPU_HOUR_PRICE = 2.00

TARGET_CAPACITY = (
    THROUGHPUT_PER_REPLICA * TARGET_FRACTION
)

WORKLOADS = [
    ("Off-peak", 320, 18),
    ("Peak", 800, 6),
]


def plan_capacity(demand):
    """Calculate balanced, failure-tolerant placement."""

    required = ceil(demand / TARGET_CAPACITY)

    per_zone = ceil(
        required / (ZONES - FAILURES_TO_TOLERATE)
    )

    return [per_zone] * ZONES


def surviving_capacity(placement, failed_zones=()):
    """Return target throughput after specified failures."""

    surviving_replicas = sum(
        count
        for zone, count in enumerate(placement)
        if zone not in failed_zones
    )

    return surviving_replicas * TARGET_CAPACITY


def validate_placement(placement, demand):
    """Test every permitted failure combination."""

    results = []

    for failed in combinations(
        range(ZONES), FAILURES_TO_TOLERATE
    ):
        capacity = surviving_capacity(placement, failed)
        passed = capacity >= demand

        results.append(passed)

        zone_names = ", ".join(
            chr(65 + zone) for zone in failed
        )

        status = "PASS" if passed else "FAIL"

        print(
            f"  Failure of AZ-{zone_names}: "
            f"{capacity:.0f} req/s | {status}"
        )

    return all(results)


def main():
    daily_elastic_cost = 0
    peak_replicas = 0

    print("DAY 71: CLOUD ARCHITECTURE CAPACITY PLANNER")
    print("=" * 48)

    for name, demand, hours in WORKLOADS:
        placement = plan_capacity(demand)
        total_replicas = sum(placement)

        cost = (
            total_replicas * hours * GPU_HOUR_PRICE
        )

        daily_elastic_cost += cost
        peak_replicas = max(
            peak_replicas, total_replicas
        )

        print(f"\n{name.upper()}")
        print(f"Demand: {demand} req/s")
        print(f"GPU placement: {placement}")
        print(f"Total GPUs: {total_replicas}")
        print(f"Period cost: ${cost:.2f}")

        passed = validate_placement(
            placement, demand
        )

        assert passed, "HA requirement violated"

    daily_static_cost = (
        peak_replicas * 24 * GPU_HOUR_PRICE
    )

    savings = daily_static_cost - daily_elastic_cost

    print("\nCOST ANALYSIS")
    print(f"Elastic daily cost: ${daily_elastic_cost:.2f}")
    print(f"Static daily cost:  ${daily_static_cost:.2f}")
    print(f"Daily savings:      ${savings:.2f}")
    print(f"Annual savings:     ${savings * 365:,.2f}")

    print(
        f"Percentage savings: "
        f"{100 * savings / daily_static_cost:.1f}%"
    )

    # Negative test 1: Poor workload placement
    print("\nUNBALANCED PLACEMENT TEST")

    unbalanced = [7, 4, 4]

    passed = validate_placement(
        unbalanced, demand=800
    )

    assert not passed, (
        "Expected unbalanced placement to fail"
    )

    # Negative test 2: Two availability zones fail
    print("\nDOUBLE-ZONE FAILURE TEST")

    peak_placement = plan_capacity(800)

    capacity = surviving_capacity(
        peak_placement, failed_zones=(0, 1)
    )

    print(f"Remaining capacity: {capacity:.0f} req/s")

    assert capacity < 800, (
        "Expected capacity requirement violation"
    )

    print("\nAll expected simulation checks passed.")


if __name__ == "__main__":
    main()
