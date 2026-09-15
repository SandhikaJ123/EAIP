"""
Audit Log Archiving Task

From AGENT.md §18 Tier 5 task 24:
- Weekly task (Sunday 04:00)
- Archive audit_log entries > 90 days old
- Compress to JSONL.gz format
- Delete archived entries from DB

Preserves audit trail while managing database size.
"""

import gzip
import json
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional

import structlog
from sqlalchemy.orm import Session

from ..config import settings
from ..db.database import get_db_session
from ..db.models import AuditLog

logger = structlog.get_logger()

# ═══════════════════════════════════════════════════════════════════════════════
# CONFIGURATION
# ═══════════════════════════════════════════════════════════════════════════════

# Days to keep in database before archiving
RETENTION_DAYS = 90

# Archive directory
ARCHIVE_DIR = Path("data/audit_archives")

# Batch size for processing
BATCH_SIZE = 1000


# ═══════════════════════════════════════════════════════════════════════════════
# ARCHIVING FUNCTIONS
# ═══════════════════════════════════════════════════════════════════════════════


def get_archive_path(archive_date: datetime) -> Path:
    """
    Generate archive file path.
    
    Format: audit_log_YYYY-MM.jsonl.gz
    """
    ARCHIVE_DIR.mkdir(parents=True, exist_ok=True)
    filename = f"audit_log_{archive_date.strftime('%Y-%m')}.jsonl.gz"
    return ARCHIVE_DIR / filename


def serialize_audit_entry(entry: AuditLog) -> dict:
    """
    Serialize audit log entry to dict for JSON export.
    """
    return {
        "audit_id": entry.audit_id,
        "timestamp": entry.timestamp.isoformat() if entry.timestamp else None,
        "user_id": entry.user_id,
        "department": entry.department,
        "intent_detected": entry.intent_detected,
        "engine_used": entry.engine_used,
        "output_format": entry.output_format,
        "confidence": float(entry.confidence) if entry.confidence else None,
        "response_cost": float(entry.response_cost) if entry.response_cost else None,
        "latency_ms": entry.latency_ms,
        "cache_hit": entry.cache_hit,
        "channel": entry.channel,
        "conversation_id": entry.conversation_id,
        "turn_id": entry.turn_id,
    }


def append_to_archive(
    archive_path: Path,
    entries: list[dict],
) -> int:
    """
    Append entries to compressed JSONL archive.
    
    Creates file if not exists, appends if exists.
    
    Returns number of entries written.
    """
    mode = "ab" if archive_path.exists() else "wb"
    
    with gzip.open(archive_path, mode) as f:
        for entry in entries:
            line = json.dumps(entry, default=str) + "\n"
            f.write(line.encode("utf-8"))
    
    return len(entries)


def read_archive(archive_path: Path) -> list[dict]:
    """
    Read entries from compressed archive.
    
    Used for restore operations.
    """
    if not archive_path.exists():
        return []
    
    entries = []
    with gzip.open(archive_path, "rt", encoding="utf-8") as f:
        for line in f:
            if line.strip():
                entries.append(json.loads(line))
    
    return entries


# ═══════════════════════════════════════════════════════════════════════════════
# MAIN ARCHIVE FUNCTION
# ═══════════════════════════════════════════════════════════════════════════════


def archive_old_audit_logs(
    retention_days: int = RETENTION_DAYS,
    dry_run: bool = False,
) -> dict:
    """
    Archive audit log entries older than retention period.
    
    Called by Celery Beat on Sunday 04:00.
    
    Args:
        retention_days: Days to keep in database
        dry_run: If True, count but don't delete
        
    Returns:
        Dict with archive statistics
    """
    log = logger.bind(task="audit_archive", retention_days=retention_days)
    log.info("audit_archive_started")
    
    cutoff = datetime.now(timezone.utc) - timedelta(days=retention_days)
    
    stats = {
        "cutoff_date": cutoff.isoformat(),
        "entries_found": 0,
        "entries_archived": 0,
        "entries_deleted": 0,
        "archive_files": [],
        "errors": [],
    }
    
    with get_db_session() as db:
        # Count entries to archive
        old_entries = db.query(AuditLog).filter(
            AuditLog.timestamp < cutoff,
        ).order_by(AuditLog.timestamp).all()
        
        stats["entries_found"] = len(old_entries)
        log.info("entries_to_archive", count=len(old_entries))
        
        if not old_entries:
            log.info("no_entries_to_archive")
            return stats
        
        # Group by month for separate archives
        monthly_groups = {}
        for entry in old_entries:
            month_key = entry.timestamp.strftime("%Y-%m")
            if month_key not in monthly_groups:
                monthly_groups[month_key] = []
            monthly_groups[month_key].append(entry)
        
        # Archive each month
        for month_key, entries in monthly_groups.items():
            archive_path = get_archive_path(entries[0].timestamp)
            
            try:
                serialized = [serialize_audit_entry(e) for e in entries]
                
                if not dry_run:
                    written = append_to_archive(archive_path, serialized)
                    stats["entries_archived"] += written
                    stats["archive_files"].append(str(archive_path))
                    
                    log.info(
                        "month_archived",
                        month=month_key,
                        entries=written,
                        file=str(archive_path),
                    )
                else:
                    stats["entries_archived"] += len(serialized)
                    log.info(
                        "month_would_archive",
                        month=month_key,
                        entries=len(serialized),
                    )
                    
            except Exception as e:
                error_msg = f"Failed to archive {month_key}: {str(e)}"
                stats["errors"].append(error_msg)
                log.error("archive_month_failed", month=month_key, error=str(e))
                continue
        
        # Delete archived entries (only if not dry_run and no errors)
        if not dry_run and not stats["errors"]:
            try:
                deleted = db.query(AuditLog).filter(
                    AuditLog.timestamp < cutoff,
                ).delete()
                db.commit()
                
                stats["entries_deleted"] = deleted
                log.info("entries_deleted", count=deleted)
                
            except Exception as e:
                db.rollback()
                error_msg = f"Failed to delete entries: {str(e)}"
                stats["errors"].append(error_msg)
                log.error("delete_failed", error=str(e))
    
    log.info(
        "audit_archive_complete",
        archived=stats["entries_archived"],
        deleted=stats["entries_deleted"],
        errors=len(stats["errors"]),
    )
    
    return stats


# ═══════════════════════════════════════════════════════════════════════════════
# ARCHIVE MANAGEMENT
# ═══════════════════════════════════════════════════════════════════════════════


def list_archives() -> list[dict]:
    """
    List all available audit archives.
    
    Returns:
        List of archive metadata
    """
    if not ARCHIVE_DIR.exists():
        return []
    
    archives = []
    for file_path in sorted(ARCHIVE_DIR.glob("audit_log_*.jsonl.gz")):
        stat = file_path.stat()
        
        # Count entries (read first and last line for date range)
        entry_count = 0
        first_date = None
        last_date = None
        
        try:
            with gzip.open(file_path, "rt", encoding="utf-8") as f:
                for line in f:
                    if line.strip():
                        entry = json.loads(line)
                        entry_count += 1
                        if first_date is None:
                            first_date = entry.get("timestamp")
                        last_date = entry.get("timestamp")
        except Exception:
            pass
        
        archives.append({
            "filename": file_path.name,
            "path": str(file_path),
            "size_mb": round(stat.st_size / (1024 * 1024), 2),
            "modified": datetime.fromtimestamp(stat.st_mtime).isoformat(),
            "entry_count": entry_count,
            "date_range": {
                "start": first_date,
                "end": last_date,
            },
        })
    
    return archives


def get_archive_stats() -> dict:
    """
    Get summary statistics for all archives.
    """
    archives = list_archives()
    
    total_size = sum(a["size_mb"] for a in archives)
    total_entries = sum(a["entry_count"] for a in archives)
    
    return {
        "archive_count": len(archives),
        "total_size_mb": round(total_size, 2),
        "total_entries": total_entries,
        "oldest_archive": archives[0]["filename"] if archives else None,
        "newest_archive": archives[-1]["filename"] if archives else None,
    }


def restore_from_archive(
    archive_path: Path,
    db: Session,
) -> int:
    """
    Restore audit log entries from archive.
    
    USE WITH CAUTION — may create duplicates.
    
    Returns number of entries restored.
    """
    entries = read_archive(archive_path)
    
    restored = 0
    for entry in entries:
        audit_log = AuditLog(
            audit_id=entry["audit_id"],
            timestamp=datetime.fromisoformat(entry["timestamp"]) if entry["timestamp"] else None,
            user_id=entry["user_id"],
            department=entry["department"],
            intent_detected=entry["intent_detected"],
            engine_used=entry["engine_used"],
            output_format=entry["output_format"],
            confidence=entry["confidence"],
            response_cost=entry["response_cost"],
            latency_ms=entry["latency_ms"],
            cache_hit=entry["cache_hit"],
            channel=entry["channel"],
            conversation_id=entry["conversation_id"],
            turn_id=entry["turn_id"],
        )
        db.add(audit_log)
        restored += 1
    
    db.commit()
    
    logger.info(
        "archive_restored",
        file=str(archive_path),
        entries=restored,
    )
    
    return restored

