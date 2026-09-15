"""
EAIP Celery Application

Central Celery configuration with:
- Redis broker (DB 1)
- Redis result backend (DB 2)
- Beat schedule for periodic tasks

Usage:
    celery -A tasks.celery_app worker --loglevel=info
    celery -A tasks.celery_app beat --loglevel=info
"""

from celery import Celery
from celery.schedules import crontab

from ..config import settings

# Create Celery app
app = Celery(
    "eaip",
    broker=settings.CELERY_BROKER_URL,
    backend=settings.CELERY_RESULT_BACKEND,
    include=[
        "tasks.morning_briefing",
        "tasks.backup",
    ],
)

# Configure Celery
app.conf.update(
    # Serialization
    task_serializer="json",
    accept_content=["json"],
    result_serializer="json",
    
    # Timezone
    timezone="UTC",
    enable_utc=True,
    
    # Task settings
    task_track_started=True,
    task_time_limit=settings.CELERY_TASK_TIMEOUT,
    task_soft_time_limit=settings.CELERY_TASK_TIMEOUT - 60,
    
    # Result backend settings
    result_expires=3600,  # 1 hour
    
    # Worker settings
    worker_prefetch_multiplier=1,
    worker_concurrency=4,
    
    # Task acknowledgement
    task_acks_late=True,
    task_reject_on_worker_lost=True,
)

# Beat schedule — periodic tasks
app.conf.beat_schedule = {
    # Daily morning briefing at 09:00 UTC
    "morning-briefing-daily": {
        "task": "tasks.morning_briefing.generate_briefings",
        "schedule": crontab(hour=9, minute=0),
        "options": {"queue": "briefing"},
    },
    
    # Daily backup at 02:00 UTC
    "backup-daily": {
        "task": "tasks.backup.run_backup",
        "schedule": crontab(hour=2, minute=0),
        "options": {"queue": "maintenance"},
    },
}


# Task base class with common settings
class EAIPTask(app.Task):
    """Base task class with retry settings."""
    
    autoretry_for = (Exception,)
    max_retries = 3
    default_retry_delay = 60
    acks_late = True


if __name__ == "__main__":
    app.start()

