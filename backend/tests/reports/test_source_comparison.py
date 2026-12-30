from .conftest import BASE, created


def test_retest_can_compare_with_original_plan(client, parent, change):
    child = created(
        client.post(
            f"{BASE}/experiments/{parent['id']}/retests",
            json={**change, "compare_with_source": True},
        )
    )
    assert child["baseline_plan_version_id"] == change["base_plan_version_id"]
    assert len(child["runs"]) == 2
    assert child["snapshot"] == parent["snapshot"]
