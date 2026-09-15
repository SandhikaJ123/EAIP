"""
Document Management Endpoints

GET    /api/v1/documents         - List documents
POST   /api/v1/documents/upload  - Upload document
GET    /api/v1/documents/{id}    - Get document details
DELETE /api/v1/documents/{id}    - Delete document
GET    /api/v1/documents/{id}/download - Download document

Document Intelligence Endpoints (add-on, no impact on above):
GET    /api/v1/documents/{id}/intelligence  - Get intelligence config
PUT    /api/v1/documents/{id}/intelligence  - Save intelligence config
"""

import os
import uuid
from datetime import datetime
from pathlib import Path
from typing import Annotated, Optional

from fastapi import APIRouter, BackgroundTasks, Depends, File, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy import desc
from sqlalchemy.orm import Session

from ...config import settings
from ...db.database import get_db
from ...db.models import Document, AuditLog, SharePointDocument
from ...services.vector_indexer import delete_document_vectors
from .auth import get_current_user, UserContext

router = APIRouter()


# ═══════════════════════════════════════════════════════════════════════════════
# SCHEMAS
# ═══════════════════════════════════════════════════════════════════════════════


class DocumentResponse(BaseModel):
    """Document response schema."""
    doc_id: str
    title: str
    description: Optional[str]
    summary: Optional[str] = None  # AI-generated summary (cached_summary)
    file_type: str
    file_size: int
    department: str
    access_level: str
    tags: Optional[list[str]]
    chunk_count: int
    vectors_indexed: int = 0  # How many vectors in Qdrant
    status: str
    uploaded_by: str
    created_at: datetime
    updated_at: datetime
    # SharePoint integration fields
    sharepoint_linked: bool = False  # True if synced to SharePoint
    sharepoint_web_url: Optional[str] = None  # URL to view in SharePoint
    # Document Intelligence (add-on — None when not configured)
    doc_instructions: Optional[dict] = None


class DocumentListResponse(BaseModel):
    """List of documents."""
    documents: list[DocumentResponse]
    total: int


class DocumentUploadResponse(BaseModel):
    """Upload response schema."""
    doc_id: str
    title: str
    status: str
    message: str


class DocumentUpdate(BaseModel):
    """Update document request."""
    title: Optional[str] = Field(default=None, max_length=255)
    description: Optional[str] = Field(default=None, max_length=500)
    access_level: Optional[str] = Field(default=None, pattern="^L[1-4]$")
    department: Optional[str] = Field(default=None, max_length=50)
    tags: Optional[list[str]] = None


# ─────────────────────────────────────────────────────────────────────────────
# DOCUMENT INTELLIGENCE SCHEMAS (add-on — no impact on existing schemas above)
# ─────────────────────────────────────────────────────────────────────────────

class DocGlossaryTerm(BaseModel):
    """A single business term → definition pair."""
    term: str = Field(..., max_length=100)
    definition: str = Field(..., max_length=500)


class DocSheetRoute(BaseModel):
    """A topic → sheet routing rule."""
    topic: str = Field(..., max_length=200)
    sheet: str = Field(..., max_length=100)


class DocColumnHint(BaseModel):
    """A column name → business meaning pair."""
    column: str = Field(..., max_length=100)
    meaning: str = Field(..., max_length=300)


class DocSampleQA(BaseModel):
    """A sample question with routing hint."""
    question: str = Field(..., max_length=300)
    hint: str = Field(..., max_length=500)


class DocIntelligence(BaseModel):
    """
    Document Intelligence configuration stored in Document.extra_data.
    All fields are optional — configure only what's needed.
    """
    glossary: list[DocGlossaryTerm] = Field(default_factory=list)
    calculation_rules: list[str] = Field(default_factory=list)
    sheet_routing: list[DocSheetRoute] = Field(default_factory=list)
    column_hints: list[DocColumnHint] = Field(default_factory=list)
    sample_qa: list[DocSampleQA] = Field(default_factory=list)
    skip_sheets: list[str] = Field(default_factory=list)
    primary_sheet: Optional[str] = None


class DocIntelligenceResponse(BaseModel):
    """Response for GET /intelligence."""
    doc_id: str
    file_type: str
    intelligence: Optional[DocIntelligence] = None
    is_configured: bool = False


class DepartmentsListResponse(BaseModel):
    """List of available departments."""
    departments: list[str]


# ═══════════════════════════════════════════════════════════════════════════════
# HELPERS
# ═══════════════════════════════════════════════════════════════════════════════


ALLOWED_EXTENSIONS = {".pdf", ".docx", ".doc", ".xlsx", ".xls", ".txt", ".csv", ".pptx", ".ppt"}
MAX_FILE_SIZE = 50 * 1024 * 1024  # 50MB

MIME_MAP = {
    "pdf": "application/pdf",
    "txt": "text/plain",
    "csv": "text/csv",
    "html": "text/html",
    "md": "text/markdown",
    "json": "application/json",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "xls": "application/vnd.ms-excel",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "doc": "application/msword",
    "pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    "ppt": "application/vnd.ms-powerpoint",
}


def _user_can_access_doc(document: Document, user: "UserContext") -> bool:
    """Check if user has permission to access a document (wildcard-aware)."""
    # Department check — '*' wildcard grants access to all departments
    if "*" not in (user.permitted_departments or []):
        if document.department not in (user.permitted_departments or []):
            return False
    # Access-level check — always enforced
    if document.access_level not in (user.permitted_levels or []):
        return False
    return True


def _doc_to_response(doc: Document) -> DocumentResponse:
    """Convert a Document ORM object to DocumentResponse (single source of truth)."""
    return DocumentResponse(
        doc_id=doc.doc_id,
        title=doc.title,
        description=doc.description,
        summary=doc.cached_summary,
        file_type=doc.file_type,
        file_size=doc.file_size,
        department=doc.department,
        access_level=doc.access_level,
        tags=doc.tags.split(",") if doc.tags else None,
        chunk_count=doc.chunk_count,
        vectors_indexed=doc.vectors_indexed or 0,
        status=doc.status,
        uploaded_by=doc.uploaded_by,
        created_at=doc.created_at,
        updated_at=doc.updated_at,
        sharepoint_linked=bool(doc.sharepoint_item_id),
        sharepoint_web_url=doc.sharepoint_web_url,
        doc_instructions=(doc.extra_data or {}).get("doc_instructions"),
    )


def validate_file(file: UploadFile) -> tuple[str, str]:
    """Validate uploaded file and return extension and filename."""
    if not file.filename:
        raise HTTPException(status_code=400, detail="No filename provided")

    ext = Path(file.filename).suffix.lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise HTTPException(
            status_code=400,
            detail=f"File type not allowed. Allowed: {', '.join(ALLOWED_EXTENSIONS)}",
        )

    return ext, file.filename


# ═══════════════════════════════════════════════════════════════════════════════
# ENDPOINTS
# ═══════════════════════════════════════════════════════════════════════════════


@router.get("", response_model=DocumentListResponse)
async def list_documents(
    user: Annotated[UserContext, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
    search: Optional[str] = Query(default=None, max_length=100),
    department: Optional[str] = Query(default=None),
    access_level: Optional[str] = Query(default=None, pattern="^L[1-4]$"),
    status: Optional[str] = Query(default=None),
    file_type: Optional[str] = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
) -> DocumentListResponse:
    """List documents accessible to the user."""
    query = db.query(Document)

    # Debug log
    import structlog
    log = structlog.get_logger()
    log.info("list_documents_access_check", 
             user_id=user.user_id,
             permitted_departments=user.permitted_departments,
             permitted_levels=user.permitted_levels,
             is_super_admin=user.is_super_admin)

    # Access control: filter by permitted departments and levels
    # Super admins (permitted_departments=['*']) can access all departments
    if user.permitted_departments and "*" not in user.permitted_departments:
        query = query.filter(Document.department.in_(user.permitted_departments))
    
    # Filter by permitted access levels (already 'L1', 'L2', etc. from auth.py)
    if user.permitted_levels:
        query = query.filter(Document.access_level.in_(user.permitted_levels))

    if search:
        query = query.filter(
            (Document.title.ilike(f"%{search}%")) |
            (Document.description.ilike(f"%{search}%"))
        )

    if department:
        query = query.filter(Document.department == department)

    if access_level:
        query = query.filter(Document.access_level == access_level)

    if status:
        query = query.filter(Document.status == status)

    if file_type:
        query = query.filter(Document.file_type == file_type)

    total = query.count()
    documents = query.order_by(desc(Document.created_at)).offset(offset).limit(limit).all()

    return DocumentListResponse(
        documents=[_doc_to_response(doc) for doc in documents],
        total=total,
    )


@router.get("/departments", response_model=DepartmentsListResponse)
async def list_departments(
    user: Annotated[UserContext, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> DepartmentsListResponse:
    """
    Get list of available departments.
    
    - Super admins see all departments from SharePoint folders only
    - Dept admins see their own department
    - Regular users see their own department
    
    Departments are dynamically populated exclusively from SharePoint folder names.
    """
    from ...db.models import SharePointFolder
    
    if user.is_super_admin:
        # Get departments ONLY from SharePoint folders
        sp_folder_depts = db.query(SharePointFolder.department).distinct().all()
        sp_folder_names = db.query(SharePointFolder.folder_name).distinct().all()
        
        # Only include departments that exist in SharePoint folders
        all_depts = set()
        
        # Add SharePoint folder departments
        for d in sp_folder_depts:
            if d[0]:
                all_depts.add(d[0].upper())
        
        # Add SharePoint folder names (folder names become departments)
        for d in sp_folder_names:
            if d[0] and d[0].upper() != 'ROOT':  # Skip 'Root' folder
                all_depts.add(d[0].upper())
        
        # Only add GENERAL as fallback if no SharePoint folders exist
        if not all_depts:
            all_depts.add("GENERAL")
        
        departments = sorted(list(all_depts))
    else:
        # Non-admin users only see their own department
        departments = [user.department]
    
    return DepartmentsListResponse(departments=departments)


@router.post("/upload", response_model=DocumentUploadResponse)
async def upload_document(
    user: Annotated[UserContext, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
    background_tasks: BackgroundTasks,
    file: UploadFile = File(...),
    title: Optional[str] = Query(default=None, max_length=255),
    description: Optional[str] = Query(default=None, max_length=500),
    access_level: str = Query(default="L1", pattern="^L[1-4]$"),
    tags: Optional[str] = Query(default=None),
    department: Optional[str] = Query(default=None, max_length=50, description="Target department (admin only)"),
) -> DocumentUploadResponse:
    """
    Upload a new document.
    
    The document will be processed asynchronously:
    1. Stored in the file system
    2. Chunked and embedded
    3. Indexed in vector database
    
    Admin users (is_super_admin or is_dept_admin) can specify a target department.
    Regular users' documents go to their own department.
    """
    ext, filename = validate_file(file)

    # Determine target department: admins can upload to any dept, others use their own
    target_department = user.department
    if department and (user.is_super_admin or user.is_dept_admin):
        target_department = department.upper()

    # Generate unique ID and file path
    doc_id = str(uuid.uuid4())
    file_dir = settings.upload_dir / target_department
    file_dir.mkdir(parents=True, exist_ok=True)
    file_path = file_dir / f"{doc_id}{ext}"

    # Read and validate file size
    content = await file.read()
    if len(content) > MAX_FILE_SIZE:
        raise HTTPException(
            status_code=400,
            detail=f"File too large. Maximum size: {MAX_FILE_SIZE // (1024*1024)}MB",
        )

    # Save file
    with open(file_path, "wb") as f:
        f.write(content)

    # Determine title: use provided title or filename WITHOUT extension (consistent with SharePoint sync)
    doc_title = title or Path(filename).stem

    # Create document record
    document = Document(
        doc_id=doc_id,
        title=doc_title,
        description=description,
        file_path=str(file_path),
        file_type=ext[1:],  # Remove the dot
        file_size=len(content),
        department=target_department,
        access_level=access_level,
        tags=tags,
        status="pending",
        uploaded_by=user.user_id,
    )
    db.add(document)

    # Audit log
    audit = AuditLog(
        user_id=user.user_id,
        department=target_department,
        action="document_upload",
        extra_data={"doc_id": doc_id, "filename": filename, "size": len(content), "target_department": target_department},
    )
    db.add(audit)
    db.commit()

    # Process document in background (chunking, summary generation, vector indexing)
    # Using FastAPI BackgroundTasks for reliable execution
    from ...services.document_processor import process_document_sync
    
    background_tasks.add_task(
        process_document_sync,
        doc_id=doc_id,
        file_path=str(file_path),
        title=document.title,
        department=target_department,
        access_level=access_level,
    )

    return DocumentUploadResponse(
        doc_id=doc_id,
        title=document.title,
        status="pending",
        message="Document uploaded successfully. Processing in background.",
    )


# ═══════════════════════════════════════════════════════════════════════════════
# DOCUMENT METADATA (Excel Engine Support)
# ═══════════════════════════════════════════════════════════════════════════════


class DocumentMetadataResponse(BaseModel):
    """Document metadata for Excel Query Engine support."""
    doc_id: str
    title: str
    doc_type: str
    file_type: str
    is_excel: bool
    sheet_names: list[str] = []
    column_profiles: dict = {}
    aggregates: dict = {}
    row_count: int = 0
    column_count: int = 0


@router.get("/{doc_id}/metadata", response_model=DocumentMetadataResponse)
async def get_document_metadata(
    doc_id: str,
    user: Annotated[UserContext, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> DocumentMetadataResponse:
    """
    Get document metadata for Excel Query Engine.
    
    Returns lightweight metadata including sheet names, column profiles,
    and aggregates for Excel files. Used by frontend to populate sheet selector.
    """
    document = db.query(Document).filter(Document.doc_id == doc_id).first()

    if not document:
        raise HTTPException(status_code=404, detail="Document not found")

    # Access control
    if not _user_can_access_doc(document, user):
        raise HTTPException(status_code=403, detail="Access denied")

    # Check if Excel file
    excel_extensions = {'.xlsx', '.xls', '.xlsm', '.xlsb', '.csv'}
    file_ext = Path(document.file_path).suffix.lower()
    is_excel = file_ext in excel_extensions
    
    # Default response for non-Excel files
    response = DocumentMetadataResponse(
        doc_id=document.doc_id,
        title=document.title,
        doc_type=file_ext.lstrip('.'),
        file_type=document.file_type,
        is_excel=is_excel,
    )
    
    # Extract Excel metadata if applicable
    if is_excel and Path(document.file_path).exists():
        try:
            from ...services.excel_context_builder import extract_excel_metadata
            
            metadata = extract_excel_metadata(document.file_path)
            
            response.sheet_names = metadata.get("sheets", [])
            response.column_profiles = metadata.get("column_profiles", {})
            response.aggregates = metadata.get("aggregates", {})
            
            # Calculate totals
            total_rows = sum(
                agg.get("row_count", 0) 
                for agg in metadata.get("aggregates", {}).values()
            )
            total_cols = sum(
                agg.get("col_count", 0) 
                for agg in metadata.get("aggregates", {}).values()
            )
            response.row_count = total_rows
            response.column_count = total_cols
            
        except Exception as e:
            # Log error but return basic response
            import structlog
            logger = structlog.get_logger(__name__)
            logger.warning("excel_metadata_extraction_failed", doc_id=doc_id, error=str(e))
    
    return response


@router.get("/{doc_id}", response_model=DocumentResponse)
async def get_document(
    doc_id: str,
    user: Annotated[UserContext, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> DocumentResponse:
    """Get document details."""
    document = db.query(Document).filter(Document.doc_id == doc_id).first()

    if not document:
        raise HTTPException(status_code=404, detail="Document not found")

    # Access control
    if not _user_can_access_doc(document, user):
        raise HTTPException(status_code=403, detail="Access denied")

    return _doc_to_response(document)


@router.patch("/{doc_id}", response_model=DocumentResponse)
async def update_document(
    doc_id: str,
    request: DocumentUpdate,
    user: Annotated[UserContext, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> DocumentResponse:
    """Update document metadata."""
    document = db.query(Document).filter(Document.doc_id == doc_id).first()

    if not document:
        raise HTTPException(status_code=404, detail="Document not found")

    # Access control - must be uploader or admin
    if document.uploaded_by != user.user_id and not user.is_dept_admin and not user.is_super_admin:
        raise HTTPException(status_code=403, detail="Access denied")

    if request.title is not None:
        document.title = request.title
    if request.description is not None:
        document.description = request.description
    if request.access_level is not None:
        document.access_level = request.access_level
    if request.department is not None:
        # Only dept admins and super admins can change department
        if not user.is_dept_admin and not user.is_super_admin:
            raise HTTPException(status_code=403, detail="Only admins can change document department")
        document.department = request.department
    if request.tags is not None:
        document.tags = ",".join(request.tags) if request.tags else None

    document.updated_at = datetime.utcnow()
    db.commit()
    db.refresh(document)

    return DocumentResponse(
        doc_id=document.doc_id,
        title=document.title,
        description=document.description,
        file_type=document.file_type,
        file_size=document.file_size,
        department=document.department,
        access_level=document.access_level,
        tags=document.tags.split(",") if document.tags else None,
        chunk_count=document.chunk_count,
        vectors_indexed=document.vectors_indexed or 0,
        status=document.status,
        uploaded_by=document.uploaded_by,
        created_at=document.created_at,
        updated_at=document.updated_at,
        doc_instructions=(document.extra_data or {}).get("doc_instructions"),
    )


@router.delete("/{doc_id}")
async def delete_document(
    doc_id: str,
    user: Annotated[UserContext, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    """Delete a document."""
    document = db.query(Document).filter(Document.doc_id == doc_id).first()

    if not document:
        raise HTTPException(status_code=404, detail="Document not found")

    # Access control - must be uploader or admin
    if document.uploaded_by != user.user_id and not user.is_dept_admin and not user.is_super_admin:
        raise HTTPException(status_code=403, detail="Access denied")

    # Delete file
    if os.path.exists(document.file_path):
        os.remove(document.file_path)

    # Delete vectors from Qdrant
    await delete_document_vectors(doc_id)

    # Delete related SharePoint document record if exists
    sp_doc = db.query(SharePointDocument).filter(SharePointDocument.document_id == doc_id).first()
    if sp_doc:
        db.delete(sp_doc)

    # Delete from database
    db.delete(document)

    # Audit log
    audit = AuditLog(
        user_id=user.user_id,
        department=user.department,
        action="document_delete",
        extra_data={"doc_id": doc_id, "title": document.title},
    )
    db.add(audit)
    db.commit()

    return {"message": "Document deleted"}


@router.get("/{doc_id}/download")
async def download_document(
    doc_id: str,
    user: Annotated[UserContext, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
):
    """Download a document."""
    document = db.query(Document).filter(Document.doc_id == doc_id).first()

    if not document:
        raise HTTPException(status_code=404, detail="Document not found")

    # Access control
    if not _user_can_access_doc(document, user):
        raise HTTPException(status_code=403, detail="Access denied")

    if not os.path.exists(document.file_path):
        raise HTTPException(status_code=404, detail="File not found")

    # Audit log
    audit = AuditLog(
        user_id=user.user_id,
        department=user.department,
        action="document_download",
        extra_data={"doc_id": doc_id, "title": document.title},
    )
    db.add(audit)
    db.commit()

    # Use correct MIME type so browsers can render PDFs/Office files inline
    media_type = MIME_MAP.get(document.file_type.lower(), "application/octet-stream")
    safe_filename = f"{document.title}.{document.file_type}"
    return FileResponse(document.file_path, filename=safe_filename, media_type=media_type)


@router.post("/{doc_id}/reprocess")
async def reprocess_document(
    doc_id: str,
    user: Annotated[UserContext, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    """
    Reprocess a document (re-run chunking and indexing).
    
    Useful for:
    - Documents that failed initial processing
    - Documents stuck in 'pending' status
    - Refreshing summaries after schema changes
    """
    document = db.query(Document).filter(Document.doc_id == doc_id).first()

    if not document:
        raise HTTPException(status_code=404, detail="Document not found")

    # Access control - must be uploader or admin
    if document.uploaded_by != user.user_id and not user.is_dept_admin and not user.is_super_admin:
        raise HTTPException(status_code=403, detail="Access denied")

    if not os.path.exists(document.file_path):
        raise HTTPException(status_code=404, detail="Source file not found")

    # Reset status
    document.status = "pending"
    document.chunk_count = 0
    document.vectors_indexed = 0
    db.commit()

    # Trigger processing
    from ...services.document_processor import process_document
    
    result = await process_document(
        doc_id=doc_id,
        file_path=document.file_path,
        title=document.title,
        department=document.department,
        access_level=document.access_level,
    )

    # Audit log
    audit = AuditLog(
        user_id=user.user_id,
        department=user.department,
        action="document_reprocess",
        extra_data={"doc_id": doc_id, "title": document.title, "result": result["status"]},
    )
    db.add(audit)
    db.commit()

    return {
        "message": "Document reprocessing complete",
        "status": result["status"],
        "chunk_count": result.get("chunk_count", 0),
        "summary_generated": result.get("summary_generated", False),
    }


# ═══════════════════════════════════════════════════════════════════════════════
# DOCUMENT INTELLIGENCE — GET & PUT (add-on endpoints, no impact on existing)
# ═══════════════════════════════════════════════════════════════════════════════


@router.get("/{doc_id}/intelligence", response_model=DocIntelligenceResponse)
async def get_document_intelligence(
    doc_id: str,
    user: Annotated[UserContext, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> DocIntelligenceResponse:
    """
    Fetch the Document Intelligence configuration for a document.
    Returns empty DocIntelligence when not yet configured.
    All authenticated users can read; only admins can write (PUT).
    """
    document = db.query(Document).filter(Document.doc_id == doc_id).first()
    if not document:
        raise HTTPException(status_code=404, detail="Document not found")

    extra = document.extra_data or {}
    raw = extra.get("doc_instructions")

    intelligence = None
    if raw:
        try:
            intelligence = DocIntelligence(**raw)
        except Exception:
            intelligence = DocIntelligence()

    return DocIntelligenceResponse(
        doc_id=doc_id,
        file_type=document.file_type,
        intelligence=intelligence,
        is_configured=bool(raw),
    )


@router.put("/{doc_id}/intelligence", response_model=DocIntelligenceResponse)
async def save_document_intelligence(
    doc_id: str,
    payload: DocIntelligence,
    user: Annotated[UserContext, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> DocIntelligenceResponse:
    """
    Save Document Intelligence configuration for a document.
    Stored in Document.extra_data['doc_instructions'] — additive, safe.
    Restricted to dept admins and super admins.
    """
    # Access control — only admins can configure intelligence
    if not user.is_dept_admin and not user.is_super_admin:
        raise HTTPException(status_code=403, detail="Only admins can configure document intelligence")

    document = db.query(Document).filter(Document.doc_id == doc_id).first()
    if not document:
        raise HTTPException(status_code=404, detail="Document not found")

    # Merge into existing extra_data (never overwrite other keys like formula_heavy, epm_sheets_skipped)
    extra = dict(document.extra_data or {})
    extra["doc_instructions"] = payload.model_dump()
    document.extra_data = extra
    document.updated_at = datetime.utcnow()
    db.commit()
    db.refresh(document)

    # Audit log
    audit = AuditLog(
        user_id=user.user_id,
        department=user.department,
        action="document_intelligence_save",
        extra_data={
            "doc_id": doc_id,
            "title": document.title,
            "glossary_count": len(payload.glossary),
            "rules_count": len(payload.calculation_rules),
        },
    )
    db.add(audit)
    db.commit()

    return DocIntelligenceResponse(
        doc_id=doc_id,
        file_type=document.file_type,
        intelligence=payload,
        is_configured=True,
    )


# ═══════════════════════════════════════════════════════════════════════════════
# VECTOR INDEXING
# ═══════════════════════════════════════════════════════════════════════════════


class IndexingResponse(BaseModel):
    """Indexing operation response."""
    message: str
    documents_processed: int
    vectors_created: int
    errors: list[str] = []


@router.post("/index/all", response_model=IndexingResponse)
async def index_all_documents(
    user: Annotated[UserContext, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> IndexingResponse:
    """
    Index all documents into Qdrant vector database.
    
    This endpoint:
    1. Retrieves all indexed documents from SQLite
    2. Extracts text content from files
    3. Chunks the text
    4. Generates embeddings using Ollama
    5. Stores vectors in Qdrant for semantic search
    
    Requires super admin access.
    """
    if not user.is_super_admin:
        raise HTTPException(status_code=403, detail="Super admin access required")

    from ...services.document_processor import extract_text_from_file
    from ...services.vector_indexer import index_documents_to_qdrant
    
    # Get all indexed documents
    documents = db.query(Document).filter(Document.status == "indexed").all()
    
    if not documents:
        return IndexingResponse(
            message="No indexed documents found",
            documents_processed=0,
            vectors_created=0,
        )
    
    # Index documents
    result = await index_documents_to_qdrant(documents)
    
    # Audit log
    audit = AuditLog(
        user_id=user.user_id,
        department=user.department,
        action="vector_index_all",
        extra_data={
            "documents_processed": result["documents_processed"],
            "vectors_created": result["vectors_created"],
        },
    )
    db.add(audit)
    db.commit()
    
    return IndexingResponse(
        message="Vector indexing complete",
        documents_processed=result["documents_processed"],
        vectors_created=result["vectors_created"],
        errors=result.get("errors", []),
    )


@router.post("/{doc_id}/index")
async def index_single_document(
    doc_id: str,
    user: Annotated[UserContext, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    """
    Index a single document into Qdrant vector database.
    """
    document = db.query(Document).filter(Document.doc_id == doc_id).first()
    
    if not document:
        raise HTTPException(status_code=404, detail="Document not found")
    
    if document.status != "indexed":
        raise HTTPException(status_code=400, detail="Document must be processed (indexed) first")
    
    # Access control
    if document.uploaded_by != user.user_id and not user.is_dept_admin and not user.is_super_admin:
        raise HTTPException(status_code=403, detail="Access denied")
    
    from ...services.vector_indexer import index_single_document_to_qdrant
    
    result = await index_single_document_to_qdrant(document)
    
    # Audit log
    audit = AuditLog(
        user_id=user.user_id,
        department=user.department,
        action="vector_index_single",
        extra_data={"doc_id": doc_id, "vectors_created": result["vectors_created"]},
    )
    db.add(audit)
    db.commit()
    
    return {
        "message": f"Document '{document.title}' indexed",
        "vectors_created": result["vectors_created"],
    }
