from django.conf import settings
from voyager_sdk.configuration import OperatorConfiguration
from voyager_sdk.operator.container_runner import OperatorContainerRunner
from voyager_sdk.operator.operator_runner import OperatorRunner
from operator_manager.models import OperatorStatus
from operator_manager.tasks import fetch_operator_repository
from runner.models import Pipeline
from runner.operator.operator import Operator
from runner.run.objects.run_creator_object import RunCreator


class SDKOperatorNotReadyException(Exception):
    pass


class SDKOperator(Operator):
    """
    Runs a voyager-sdk (V2) operator. The operator's image (built by operator_manager when it was
    registered) is started with `voyager-sdk operator run_production`; the jobs it prints become
    RunCreators, so the rest of Beagle (OperatorRun, chaining, notifications) treats it like any
    other operator.

    The container gets the `environment` and `volumes` declared in the "operator" section of the
    operator repository's .voyager/config.json.
    """

    def __init__(self, model, **kwargs):
        super().__init__(model, **kwargs)
        self._operator_config = None

    def get_jobs(self, **kwargs):
        if self.model.status != OperatorStatus.READY or not self.model.docker_image_tag:
            raise SDKOperatorNotReadyException(
                f"Operator {self.model.name} ({self.model.id}) has no built image yet "
                f"(status {OperatorStatus(self.model.status).name})"
            )
        jobs = self.container_runner().get_jobs(
            request_id=self.request_id,
            pairs=self.pairing,
            runs=list(self.run_ids or []),
            job_group_id=self.job_group_id,
            job_group_notifier_id=self.job_group_notifier_id,
        )
        return [self.to_run_creator(job) for job in jobs]

    def container_runner(self):
        section = self.operator_config.operator
        kwargs = {
            "config": self.service_config(),
            "environment": dict(section.get("environment") or {}),
            # `volumes` is a field on newer voyager-sdk versions and kept in `extra` on older ones;
            # section.get() reads both
            "volumes": dict(section.get("volumes") or {}),
            "timeout": settings.VOYAGER_SDK_CONTAINER_TIMEOUT,
        }
        if settings.VOYAGER_SDK_CONTAINER_NETWORK:
            kwargs["network_mode"] = settings.VOYAGER_SDK_CONTAINER_NETWORK
        return OperatorContainerRunner(self.model.docker_image_tag, **kwargs)

    def service_config(self):
        # The SDK's Config raises for any key it reads that is missing (no defaults when the file exists),
        # so send every key it uses; OperatorContainerRunner replaces pipeline_cache with the container's path.
        return {
            "mode": "SERVICE",
            "service_token": settings.VOYAGER_SDK_SERVICE_TOKEN,
            "base_url": settings.VOYAGER_SDK_BASE_URL,
            "email": None,
            "auth_token": None,
            "refresh_token": None,
            "default_file_group": str(self.file_group) if self.file_group else None,
            "output_file_group": None,
            "output_directory": settings.VOYAGER_SDK_OUTPUT_DIRECTORY,
            "pipeline_cache": None,
        }

    @property
    def operator_config(self):
        """The operator's .voyager/config.json at the registered version (cached checkout)."""
        if self._operator_config is None:
            repo_path = fetch_operator_repository(self.model.github_url, self.model.version or "main")
            runner = OperatorRunner(repo_path, configuration_path=OperatorConfiguration.config_path(repo_path))
            self._operator_config = runner.operator_config
        return self._operator_config

    def get_pipeline_id(self):
        if self._pipeline:
            return str(self._pipeline)
        pipeline = self.model.pipeline_set.filter(default=True).first() or self.model.pipeline_set.first()
        if pipeline:
            return str(pipeline.pk)
        # Not linked yet: fall back to the pipeline the operator was registered with
        pipeline_id = self.operator_config.pipeline.get("pipeline_id")
        if pipeline_id and Pipeline.objects.filter(id=pipeline_id).exists():
            return str(pipeline_id)
        raise Pipeline.DoesNotExist(f"No pipeline linked to operator {self.model.name} ({self.model.id})")

    def to_run_creator(self, job):
        return RunCreator(
            app=job.get("app") or self.get_pipeline_id(),
            inputs=job["inputs"],
            name=job.get("name"),
            tags=job.get("tags") or {},
            output_directory=job.get("output_directory"),
            output_metadata=job.get("output_metadata") or {},
        )
