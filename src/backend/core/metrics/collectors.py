"""Collectors assembled by the metrics view on every scrape."""

import logging
import socket

from django.conf import settings

from prometheus_client import CollectorRegistry
from prometheus_client.core import GaugeMetricFamily, Metric
from prometheus_client.multiprocess import MultiProcessCollector

from drive.celery_app import app as celery_app

logger = logging.getLogger(__name__)

HOSTNAME_LABEL = "hostname"

# Seconds the broker gets to accept the connection, then to answer each command,
# when the metrics ask it the length of the Celery queue
CELERY_BROKER_TIMEOUT = 2


def search_indexer_label():
    """Return the class name of the indexer, or "none" when none is configured."""
    classpath = settings.SEARCH_INDEXER_CLASS
    return str(classpath).rsplit(".", 1)[-1] if classpath else "none"


class BuildInfoCollector:
    """What the backend runs, as a single series."""

    def collect(self):
        """Yield the single series describing this deployment."""
        gauge = GaugeMetricFamily(
            "drive_build_info",
            "Version and query-affecting configuration of the running backend, "
            "as a single series at 1 (read the most recent one after a rollout)",
            labels=["environment", "indexed_search", "search_indexer", "version"],
        )
        gauge.add_metric(
            [
                str(settings.ENVIRONMENT),
                str(settings.FEATURES_INDEXED_SEARCH).lower(),
                search_indexer_label(),
                str(settings.RELEASE),
            ],
            1,
        )
        yield gauge


class CeleryQueueCollector:
    """
    The number of tasks waiting on the default Celery queue, asked to the broker
    when the metrics are scraped.

    The workers have no endpoint of their own, and the queue is what tells that
    they are not keeping up. One queue for the whole deployment: every replica
    reports the same number, which is to be read with max(), never summed.
    """

    def collect(self):
        """Yield the gauge, or nothing when the broker cannot be asked."""
        length = self.queue_length()
        if length is None:
            return
        gauge = GaugeMetricFamily(
            "drive_celery_queue_length",
            "Tasks waiting on the default Celery queue, for the whole deployment "
            "(use max, not sum)",
            labels=["queue"],
        )
        gauge.add_metric([self.queue_name()], length)
        yield gauge

    @staticmethod
    def queue_name():
        """The queue the tasks are sent to: none of them names another one."""
        return celery_app.conf.task_default_queue

    def queue_length(self):
        """
        Ask the broker, quickly: a scrape must not hang on it.

        The timeout of ensure_connection only bounds the retries: a broker that
        accepts the connection and never answers would hold the request, then
        the worker, until gunicorn kills it. Socket timeouts bound every read.
        """
        transport_options = {
            **(celery_app.conf.broker_transport_options or {}),
            "socket_connect_timeout": CELERY_BROKER_TIMEOUT,
            "socket_timeout": CELERY_BROKER_TIMEOUT,
        }
        try:
            with celery_app.connection_for_read(transport_options=transport_options) as connection:
                if connection.transport.driver_type != "redis":
                    return None
                connection.ensure_connection(max_retries=1, timeout=CELERY_BROKER_TIMEOUT)
                channel = connection.default_channel
                queue = self.queue_name()
                # kombu keeps one redis list per priority step
                keys = [
                    f"{queue}{channel.sep}{priority}" if priority else queue
                    for priority in channel.priority_steps
                ]
                return sum(channel.client.llen(key) for key in keys)
        except Exception:  # pylint: disable=broad-exception-caught
            logger.debug("could not read the celery queue length", exc_info=True)
            return None


class WorkerProcessesCollector:
    """
    The metrics of every worker process of this host.

    gunicorn runs several workers and the scrape is answered by one of them: the
    multiprocess collector reads what they all wrote to PROMETHEUS_MULTIPROC_DIR
    and adds it up, instead of reporting the numbers of that worker alone.
    """

    def collect(self):
        """Yield the aggregated metrics."""
        # a registry of its own: the collector registers itself in the one it is given
        yield from MultiProcessCollector(CollectorRegistry()).collect()


class HostnameLabelled:
    """
    The metrics of another collector, labelled with the name of this host.

    The label is for a scraper that goes through a load balancer (an ingress in
    front of several replicas): each scrape is then answered by a different
    replica, and without it their counters would land in the same series.
    """

    def __init__(self, collector):
        self.collector = collector
        self.hostname = socket.gethostname()

    def collect(self):
        """Yield the metrics with the hostname added to every sample."""
        for metric in self.collector.collect():
            labelled = Metric(metric.name, metric.documentation, metric.type)
            for sample in metric.samples:
                labelled.add_sample(
                    sample.name,
                    {**sample.labels, HOSTNAME_LABEL: self.hostname},
                    sample.value,
                    sample.timestamp,
                    sample.exemplar,
                )
            yield labelled
