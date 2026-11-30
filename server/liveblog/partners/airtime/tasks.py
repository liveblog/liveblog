import logging

from superdesk.celery_app import celery

from liveblog.tenancy.celery import SystemTask

from .purge import purge_due_stations

logger = logging.getLogger(__name__)


@celery.task(base=SystemTask)
def purge_cancelled_stations():
    purged = purge_due_stations()
    if purged:
        logger.info("Purged %d cancelled Airtime stations", purged)
