from mock import patch, MagicMock
from django.test import TestCase, override_settings
from voyager_sdk.configuration.operator_configuration import OperatorConfig, PipelineConfig
from file_system.models import FileGroup
from operator_manager.models import Operator, OperatorStatus, OperatorVersion
from runner.models import Pipeline
from runner.operator.operator_factory import OperatorFactory
from runner.operator.sdk_operator import SDKOperator, SDKOperatorNotReadyException
from runner.run.objects.run_creator_object import RunCreator


def operator_config(operator=None, pipeline=None):
    config = MagicMock()
    config.operator = OperatorConfig.from_dict(operator or {})
    config.pipeline = PipelineConfig.from_dict(pipeline or {})
    return config


@override_settings(
    VOYAGER_SDK_BASE_URL="http://beagle:5001",
    VOYAGER_SDK_SERVICE_TOKEN="service-token",
    VOYAGER_SDK_CONTAINER_NETWORK="host",
    VOYAGER_SDK_CONTAINER_TIMEOUT=120,
    VOYAGER_SDK_OUTPUT_DIRECTORY=None,
)
class SDKOperatorTest(TestCase):
    def setUp(self):
        self.file_group = FileGroup.objects.create(name="test", slug="test")
        self.operator_model = Operator.objects.create(
            name="TempoSomatic",
            type=OperatorVersion.V2,
            class_name="TempoSomatic",
            github_url="https://github.com/mskcc/tempo-somatic-opearator.git",
            version="v0.1.0",
            docker_image_tag="temposomatic:v0-1-0",
            status=OperatorStatus.READY,
        )
        self.pipeline = Pipeline.objects.create(
            name="Tempo Somatic",
            output_directory="/tmp",
            output_file_group=self.file_group,
            operator=self.operator_model,
            default=True,
        )
        self.config = operator_config(
            operator={
                "class_name": "TempoSomatic",
                "environment": {"TEMPO_BAM": "fg-1", "TEMPO_PAIRING_FILE": "/data/voyager/pairs.txt"},
                "volumes": {"/data/voyager": {"bind": "/data/voyager", "mode": "ro"}},
            },
            pipeline={"pipeline_id": str(self.pipeline.id)},
        )

    def sdk_operator(self, **kwargs):
        operator = SDKOperator(self.operator_model, file_group=str(self.file_group.id), **kwargs)
        operator._operator_config = self.config
        return operator

    def test_factory_returns_sdk_operator_for_v2(self):
        operator = OperatorFactory.get_by_model(self.operator_model, file_group=str(self.file_group.id))
        self.assertIsInstance(operator, SDKOperator)

    @patch("runner.operator.sdk_operator.OperatorContainerRunner")
    def test_container_gets_environment_volumes_and_service_config(self, container_runner):
        self.sdk_operator().container_runner()
        container_runner.assert_called_once_with(
            "temposomatic:v0-1-0",
            config={
                "mode": "SERVICE",
                "service_token": "service-token",
                "base_url": "http://beagle:5001",
                "email": None,
                "auth_token": None,
                "refresh_token": None,
                "default_file_group": str(self.file_group.id),
                "output_file_group": None,
                "output_directory": None,
                "pipeline_cache": None,
            },
            environment={"TEMPO_BAM": "fg-1", "TEMPO_PAIRING_FILE": "/data/voyager/pairs.txt"},
            volumes={"/data/voyager": {"bind": "/data/voyager", "mode": "ro"}},
            timeout=120,
            network_mode="host",
        )

    @patch("runner.operator.sdk_operator.OperatorContainerRunner")
    def test_get_jobs_returns_run_creators(self, container_runner):
        container_runner.return_value.get_jobs.return_value = [
            {
                "inputs": {"tumorBam": "x"},
                "name": "Tempo Somatic T1__N1",
                "tags": {"tumor": "T1", "normal": "N1"},
                "output_directory": "/data1/out/T1__N1",
            },
            {"inputs": {"tumorBam": "y"}},
        ]
        jobs = self.sdk_operator(run_ids=["r1", "r2"], job_group_id="jg", job_group_notifier_id="jgn").get_jobs()

        container_runner.return_value.get_jobs.assert_called_once_with(
            request_id=None, pairs=None, runs=["r1", "r2"], job_group_id="jg", job_group_notifier_id="jgn"
        )
        self.assertEqual(len(jobs), 2)
        self.assertTrue(all(isinstance(job, RunCreator) for job in jobs))
        self.assertEqual(jobs[0].app, str(self.pipeline.id))
        self.assertEqual(jobs[0].inputs, {"tumorBam": "x"})
        self.assertEqual(jobs[0].name, "Tempo Somatic T1__N1")
        self.assertEqual(jobs[0].tags, {"tumor": "T1", "normal": "N1"})
        self.assertEqual(jobs[0].output_directory, "/data1/out/T1__N1")
        self.assertIsNone(jobs[1].output_directory)
        self.assertEqual(jobs[1].tags, {})

    def test_get_jobs_requires_built_image(self):
        self.operator_model.status = OperatorStatus.INSTALLING
        self.operator_model.save()
        with self.assertRaises(SDKOperatorNotReadyException):
            self.sdk_operator(run_ids=["r1"]).get_jobs()

    def test_pipeline_from_registration_config_when_not_linked(self):
        self.pipeline.operator = None
        self.pipeline.save()
        self.assertEqual(self.sdk_operator().get_pipeline_id(), str(self.pipeline.id))

    def test_explicit_pipeline_wins(self):
        self.assertEqual(self.sdk_operator(pipeline="abc").get_pipeline_id(), "abc")

    @patch("runner.operator.sdk_operator.OperatorRunner")
    @patch("runner.operator.sdk_operator.fetch_operator_repository")
    def test_operator_config_loaded_from_registered_version(self, fetch, operator_runner):
        fetch.return_value = "/cache/tempo"
        operator = SDKOperator(self.operator_model, file_group=str(self.file_group.id))
        config = operator.operator_config
        fetch.assert_called_once_with("https://github.com/mskcc/tempo-somatic-opearator.git", "v0.1.0")
        operator_runner.assert_called_once_with("/cache/tempo", configuration_path="/cache/tempo/.voyager/config.json")
        self.assertIs(config, operator_runner.return_value.operator_config)
        operator.operator_config
        fetch.assert_called_once()


class SDKOperatorServiceConfigTest(TestCase):
    """The config written into the operator container must satisfy the SDK's Config, which has no defaults."""

    def test_service_config_loads_in_sdk_config(self):
        import json
        import os
        import tempfile
        from config.config import Config

        file_group = FileGroup.objects.create(name="fg", slug="fg")
        model = Operator.objects.create(
            name="X", type=OperatorVersion.V2, class_name="X", status=OperatorStatus.READY, docker_image_tag="x:1"
        )
        operator = SDKOperator(model, file_group=str(file_group.id))
        service_config = operator.service_config()
        # Keys the SDK reads on the operator's production path (Operator.__init__, auth, repositories)
        for key in ("mode", "service_token", "base_url", "default_file_group", "output_directory", "pipeline_cache"):
            self.assertIn(key, service_config)
        self.assertEqual(service_config["default_file_group"], str(file_group.id))

        with tempfile.TemporaryDirectory() as home:
            path = os.path.join(home, "config.json")
            with open(path, "w") as f:
                json.dump(service_config, f)
            instance = object.__new__(Config)
            object.__setattr__(instance, "_config_file", path)
            instance._load_config()
            self.assertEqual(instance.default_file_group, str(file_group.id))
            self.assertEqual(instance.mode, "SERVICE")
