from mock import patch, MagicMock
from django.test import TestCase
from runner.tasks import _upload_qc_report, complete_job


class CompleteJobWithoutOperatorRunTest(TestCase):
    """Runs submitted straight through the API (e.g. `voyager-sdk operator run`) have no operator_run."""

    @patch("runner.tasks.create_jobs_from_chaining")
    @patch("runner.tasks._job_finished_notify")
    @patch("runner.tasks.RunObjectFactory")
    @patch("runner.tasks.memcache_task_lock")
    def test_complete_job_skips_chaining(self, lock, factory, notify, chaining):
        lock.return_value.__enter__.return_value = True
        run = MagicMock()
        run.run_obj.is_completed = False
        run.run_obj.operator_run = None
        factory.from_db.return_value = run

        complete_job.run("run-id", {"out": 1})

        run.complete.assert_called_once_with({"out": 1})
        run.to_db.assert_called_once()
        notify.assert_called_once()
        chaining.delay.assert_not_called()

    @patch("runner.tasks.OperatorFactory")
    def test_upload_qc_report_skips_runs_without_operator(self, factory):
        run = MagicMock()
        run.operator_run = None
        _upload_qc_report(run)
        factory.get_by_model.assert_not_called()
