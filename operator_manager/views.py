from django.db import transaction
from rest_framework import mixins, status
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework.viewsets import GenericViewSet
from drf_yasg.utils import swagger_auto_schema
from operator_manager.models import Operator, OperatorStatus, OperatorVersion
from operator_manager.serializers import OperatorSerializer, OperatorQuerySerializer, SDKOperatorRegisterSerializer
from runner.models import Pipeline
from operator_manager.tasks import build_operator_image


class OperatorViewSet(
    mixins.CreateModelMixin,
    mixins.RetrieveModelMixin,
    mixins.UpdateModelMixin,
    mixins.ListModelMixin,
    GenericViewSet,
):
    queryset = Operator.objects.select_related("notifier").order_by("id")
    serializer_class = OperatorSerializer
    filter_backends = ()

    def perform_create(self, serializer):
        operator = serializer.save()
        if operator.type == OperatorVersion.V2:
            self._schedule_build(operator)
        else:
            # Legacy operators live in the beagle codebase, there is no image to build
            operator.status = OperatorStatus.READY
            operator.save(update_fields=["status"])

    def perform_update(self, serializer):
        previous = (serializer.instance.github_url, serializer.instance.version, serializer.instance.type)
        operator = serializer.save()
        if operator.type == OperatorVersion.V2 and previous != (operator.github_url, operator.version, operator.type):
            operator.status = OperatorStatus.INSTALLING
            operator.save(update_fields=["status"])
            self._schedule_build(operator)

    @staticmethod
    def _schedule_build(operator):
        # Dispatch after commit so the worker is guaranteed to see the saved row
        transaction.on_commit(lambda: build_operator_image.delay(operator.id))

    @swagger_auto_schema(query_serializer=OperatorQuerySerializer)
    def list(self, request, *args, **kwargs):
        query = OperatorQuerySerializer(data=request.query_params)
        if not query.is_valid():
            return Response(query.errors, status=status.HTTP_400_BAD_REQUEST)
        params = query.validated_data
        queryset = self.get_queryset()
        if params.get("name"):
            queryset = queryset.filter(name=params["name"])
        if params.get("type"):
            queryset = queryset.filter(type=OperatorVersion[params["type"]].value)
        if params.get("status"):
            queryset = queryset.filter(status=OperatorStatus[params["status"]].value)
        if params.get("active") is not None:
            queryset = queryset.filter(active=params["active"])
        if params.get("trigger"):
            queryset = queryset.filter(trigger__contains=[params["trigger"]])
        page = self.paginate_queryset(queryset)
        return self.get_paginated_response(self.get_serializer(page, many=True).data)


class SDKOperatorRegisterView(APIView):
    """
    `voyager-sdk operator register`: create or update a V2 operator from its GitHub repo and tag, link it
    to the pipeline it runs, and build its image when the repo or tag changed. Registering a new tag of an
    existing operator (same name and repo) updates it instead of creating a second one.
    """

    @swagger_auto_schema(request_body=SDKOperatorRegisterSerializer, responses={200: OperatorSerializer})
    def post(self, request):
        body = SDKOperatorRegisterSerializer(data=request.data)
        if not body.is_valid():
            return Response(body.errors, status=status.HTTP_400_BAD_REQUEST)
        data = body.validated_data
        try:
            pipeline = Pipeline.objects.get(id=data["pipeline_id"])
        except Pipeline.DoesNotExist:
            return Response(
                {"pipeline_id": [f"Pipeline {data['pipeline_id']} not found"]}, status=status.HTTP_400_BAD_REQUEST
            )

        with transaction.atomic():
            operator = Operator.objects.filter(
                type=OperatorVersion.V2, name=data["name"], github_url=data["github"]
            ).first()
            created = operator is None
            if created:
                operator = Operator.objects.create(
                    type=OperatorVersion.V2,
                    name=data["name"],
                    class_name=data["class_name"],
                    github_url=data["github"],
                    version=data["version"],
                    status=OperatorStatus.INSTALLING,
                )
                rebuild = True
            else:
                rebuild = operator.version != data["version"] or operator.status == OperatorStatus.FAILED
                operator.class_name = data["class_name"]
                operator.version = data["version"]
                if rebuild:
                    operator.status = OperatorStatus.INSTALLING
                operator.save(update_fields=["class_name", "version", "status"])
            if pipeline.operator_id != operator.id:
                pipeline.operator = operator
                pipeline.save(update_fields=["operator"])
            if rebuild:
                OperatorViewSet._schedule_build(operator)

        return Response(
            OperatorSerializer(operator).data, status=status.HTTP_201_CREATED if created else status.HTTP_200_OK
        )
