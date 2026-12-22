from django.urls import path, include

from rest_framework import routers
from runner.views.run_view import RunViewSet, UpdateJob
from runner.views.port_view import PortViewSet
from runner.views.sdk_run_view import SDKRunViewSet
from runner.views.operator_run_view import OperatorRunViewSet
from runner.views.run_api_view import (
    RunApiViewSet,
    OperatorErrorViewSet,
    RequestOperatorViewSet,
    RunOperatorViewSet,
    AionViewSet,
    TempoMPGenViewSet,
    ArgosPairingViewSet,
    ArgosMappingViewSet,
    ArgosDataClinicalViewSet,
    CWLJsonViewSet,
    PairsOperatorViewSet,
    SamplesOperatorViewSet,
    BulkSamplesOperatorViewSet,
    RunApiRestartViewSet,
    RunSamplesViewSet,
    OperatorSamplesLatestViewSet,
    OperatorSamplesAllViewSet,
)
from operator_manager.views import SDKOperatorRegisterView
from runner.views.pipeline_view import PipelineViewSet, PipelineResolveViewSet, PipelineDownloadViewSet


router = routers.DefaultRouter()
router.register("pipelines", PipelineViewSet)
router.register("runs", RunViewSet)
router.register("samples", RunSamplesViewSet, basename="run-samples")
router.register("port", PortViewSet)
router.register("api", RunApiViewSet, basename="run-api")
router.register("sdk/runs", SDKRunViewSet, basename="sdk-runs")
router.register("operator/latest", OperatorSamplesLatestViewSet)
router.register("operator/all", OperatorSamplesAllViewSet, basename="operator-samples-all")
router.register("operator-errors", OperatorErrorViewSet)


urlpatterns = [
    path("", include(router.urls)),
    path("pipeline/resolve/<uuid:pk>", PipelineResolveViewSet.as_view(), name="resolve-pipeline"),
    path("pipeline/download/<uuid:pk>", PipelineDownloadViewSet.as_view(), name="resolve-download"),
    path("run/update/<uuid:pk>", UpdateJob.as_view()),
    path("restart/", RunApiRestartViewSet.as_view()),
    path("operator-runs/", OperatorRunViewSet.as_view({"get": "list"})),
    path("operator/request/", RequestOperatorViewSet.as_view()),
    path("operator/runs/", RunOperatorViewSet.as_view()),
    path("operator/pairs/", PairsOperatorViewSet.as_view()),
    path("operator/samples/", SamplesOperatorViewSet.as_view()),
    path("operator/samples/bulk/", BulkSamplesOperatorViewSet.as_view()),
    path("operator/aion/", AionViewSet.as_view()),
    path("operator/tempo_mpgen/", TempoMPGenViewSet.as_view()),
    path("operator/argos-pairing/", ArgosPairingViewSet.as_view()),
    path("operator/argos-mapping/", ArgosMappingViewSet.as_view()),
    path("operator/argos-dataclinical/", ArgosDataClinicalViewSet.as_view()),
    path("cwljson/", CWLJsonViewSet.as_view()),
    path("sdk-operator/", SDKOperatorRegisterView.as_view(), name="sdk-operator-register"),
]
