"""
EAIP Backup Task

Daily backup at 02:00 UTC:
- SQLite database backup
- Qdrant snapshot (if available)
- Backup rotation (keep last 7 days)

Run manually:
    celery -A tasks.celery_app call tasks.backup.run_backup
"""

import shutil
from datetime import datetime
from pathlib import Path

import structlog
from celery import shared_task

from ..config import settings

logger = structlog.get_logger()


@shared_task(
    name="tasks.backup.run_backup",
    bind=True,
    max_retries=3,
    default_retry_delay=300,
    acks_late=True,
)
def run_backup(self) -> dict:
    """
    Run daily backup of database and vector store.
    
    Returns:
        dict with backup status and file paths
    """
    log = logger.bind(task_id=self.request.id)
    log.info("backup_started")
    
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    backup_dir = Path(settings.BACKUP_DIR)
    backup_dir.mkdir(parents=True, exist_ok=True)
    
    backups = {
        "timestamp": timestamp,
        "database": None,
        "qdrant": None,
        "status": "completed",
    }
    
    try:
        # 1. Backup SQLite database
        db_backup = _backup_database(backup_dir, timestamp)
        if db_backup:
            backups["database"] = str(db_backup)
            log.info("database_backup_complete", path=str(db_backup))
        
        # 2. Backup Qdrant snapshot (if available)
        qdrant_backup = _backup_qdrant(backup_dir, timestamp)
        if qdrant_backup:
            backups["qdrant"] = str(qdrant_backup)
            log.info("qdrant_backup_complete", path=str(qdrant_backup))
        
        # 3. Rotate old backups
        _rotate_backups(backup_dir, keep_days=7)
        
        log.info("backup_completed", backups=backups)
        return backups
        
    except Exception as e:
        log.error("backup_failed", error=str(e))
        backups["status"] = "failed"
        backups["error"] = str(e)
        raise self.retry(exc=e)


def _backup_database(backup_dir: Path, timestamp: str) -> Path | None:
    """Backup SQLite database file."""
    # Extract database path from URL
    db_url = settings.DATABASE_URL
    
    if not db_url.startswith("sqlite"):
        logger.info("skipping_backup", reason="not_sqlite")
        return None
    
    # Parse SQLite path
    db_path = db_url.replace("sqlite:///", "").replace("sqlite://", "")
    db_path = Path(db_path)
    
    if not db_path.exists():
        logger.warning("database_not_found", path=str(db_path))
        return None
    
    backup_path = backup_dir / f"eaip_db_{timestamp}.db"
    shutil.copy2(db_path, backup_path)
    
    return backup_path


def _backup_qdrant(backup_dir: Path, timestamp: str) -> Path | None:
    """
    Create Qdrant snapshot.
    
    Note: Requires Qdrant REST API access.
    Returns snapshot metadata file path.
    """
    try:
        import httpx
        
        qdrant_url = settings.QDRANT_URL
        collection = settings.QDRANT_COLLECTION_NAME
        
        # Create snapshot via Qdrant API
        response = httpx.post(
            f"{qdrant_url}/collections/{collection}/snapshots",
            timeout=300,
        )
        
        if response.status_code == 200:
            snapshot_info = response.json()
            
            # Save snapshot metadata
            meta_path = backup_dir / f"qdrant_snapshot_{timestamp}.json"
            import json
            meta_path.write_text(json.dumps(snapshot_info, indent=2))
            
            return meta_path
        else:
            logger.warning(
                "qdrant_snapshot_failed",
                status=response.status_code,
                body=response.text,
            )
            return None
            
    except Exception as e:
        logger.warning("qdrant_backup_skipped", error=str(e))
        return None


def _rotate_backups(backup_dir: Path, keep_days: int = 7) -> None:
    """Remove backups older than keep_days."""
    from datetime import timedelta
    
    cutoff = datetime.now() - timedelta(days=keep_days)
    
    for path in backup_dir.glob("*"):
        if path.is_file():
            # Parse timestamp from filename
            try:
                # Format: prefix_YYYYMMDD_HHMMSS.ext
                parts = path.stem.split("_")
                if len(parts) >= 2:
                    date_str = parts[-2]
                    file_date = datetime.strptime(date_str, "%Y%m%d")
                    
                    if file_date < cutoff:
                        path.unlink()
                        logger.info("rotated_backup", path=str(path))
            except (ValueError, IndexError):
                # Skip files that don't match expected pattern
                continue

