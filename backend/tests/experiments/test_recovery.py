"""Recovery never reruns the model, changes completed results or edits frozen inputs."""

import pytest

from app.modules.experiments.models import Experiment, Run


@pytest.mark.parametrize("case", ["interrupted", "partial", "finished"])
def test_restart_recovery(db, service, selection, store, worker, case):
    detail, requests = service.prepare_experiment(db, "project-a", selection)
    db.commit()
    if case == "interrupted":
        db.get(Run, detail.runs[0].id).status = "running"
    else:
        worker.execute_experiment_sync(detail.id, requests)
        db.expire_all()
        if case == "partial":
            db.get(Run, detail.runs[-1].id).status = "running"
    # Process was interrupted before it could finalize the experiment.
    db.get(Experiment, detail.id).status = "running"
    db.commit()
    expected = {"interrupted": len(requests), "partial": 1, "finished": 0}[case]
    assert store.settle_interrupted_runs() == expected
    assert store.settle_interrupted_runs() == 0
    db.expire_all()
    result = service.get_experiment(db, detail.id)
    assert result.finished_at and all(r.finished_at for r in result.runs)
    assert (
        result.status
        == {
            "interrupted": "failed",
            "partial": "partial_failed",
            "finished": "completed",
        }[case]
    )
    assert result.snapshot == detail.snapshot
    assert sum(r.status == "completed" for r in result.runs) == len(requests) - expected
    assert all("重启" in r.failure_reason for r in result.runs if r.status == "failed")
    retry, _ = service.prepare_experiment(db, "project-a", selection)
    assert retry.id != result.id and retry.snapshot == result.snapshot


def test_lock_is_exclusive_and_released(tmp_path):
    from app.main import claim_local_owner

    with claim_local_owner(tmp_path):
        with pytest.raises(RuntimeError):
            claim_local_owner(tmp_path)
    with claim_local_owner(tmp_path):
        pass
