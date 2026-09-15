"""
EAIP Image Extraction & Analysis — Phase 14.

Multi-modal support for extracting and processing images:
1. Extract images from PDFs
2. OCR processing for text within images
3. LLM-powered image description (optional)
4. Create searchable chunks for visual content

This enables queries like:
- "What does the organization chart show?"
- "Find the diagram explaining the workflow"
- "What numbers are in the figure on page 5?"
"""

import base64
import hashlib
import io
import logging
from dataclasses import dataclass, field
from typing import Any, Optional

logger = logging.getLogger(__name__)


# ═══════════════════════════════════════════════════════════════════════════════
# CONFIGURATION
# ═══════════════════════════════════════════════════════════════════════════════

# Minimum image dimensions to extract (pixels)
MIN_IMAGE_WIDTH = 100
MIN_IMAGE_HEIGHT = 100

# Minimum image area (width * height)
MIN_IMAGE_AREA = 20_000  # 200x100 or 100x200 minimum

# Maximum images per page to prevent over-extraction
MAX_IMAGES_PER_PAGE = 10

# Enable LLM-based image description (requires vision model)
ENABLE_LLM_DESCRIPTION = False

# OCR settings
OCR_CONFIDENCE_THRESHOLD = 0.3  # Minimum OCR confidence to include text


# ═══════════════════════════════════════════════════════════════════════════════
# DATA MODELS
# ═══════════════════════════════════════════════════════════════════════════════


@dataclass
class ExtractedImage:
    """Represents an extracted image with metadata and analysis."""
    
    # Image content
    image_bytes: bytes
    format: str  # png, jpeg, etc.
    width: int
    height: int
    
    # Location
    page_number: int = 0
    image_index: int = 0
    x_position: float = 0.0
    y_position: float = 0.0
    
    # Analysis results
    ocr_text: str = ""
    description: str = ""
    caption: Optional[str] = None
    
    # Metadata
    doc_id: str = ""
    chunk_id: str = field(default="")
    content_hash: str = field(default="")
    
    # Classification
    image_type: str = "generic"  # chart, diagram, photo, logo, signature, generic
    
    def __post_init__(self):
        if not self.content_hash:
            self.content_hash = hashlib.sha256(self.image_bytes).hexdigest()[:32]
        if not self.chunk_id:
            self.chunk_id = f"{self.doc_id}_img_{self.content_hash[:16]}"
    
    def get_base64(self) -> str:
        """Get base64-encoded image for API calls."""
        return base64.b64encode(self.image_bytes).decode("utf-8")
    
    def to_searchable_text(self) -> str:
        """
        Convert image to searchable text representation.
        
        Combines:
        - Caption (if available)
        - Description (if generated)
        - OCR text (if extracted)
        - Image metadata
        """
        parts = []
        
        # Location context
        parts.append(f"Image on page {self.page_number}")
        
        # Caption
        if self.caption:
            parts.append(f"Caption: {self.caption}")
        
        # Description
        if self.description:
            parts.append(f"Description: {self.description}")
        
        # OCR text
        if self.ocr_text:
            parts.append(f"Text in image: {self.ocr_text}")
        
        # Image type
        if self.image_type != "generic":
            parts.append(f"Image type: {self.image_type}")
        
        # Dimensions
        parts.append(f"Dimensions: {self.width}x{self.height}px")
        
        return "\n".join(parts)
    
    def to_qdrant_payload(self) -> dict[str, Any]:
        """Create Qdrant-compatible payload for vector indexing."""
        content = self.to_searchable_text()
        
        return {
            # Identifiers
            "chunk_id": self.chunk_id,
            "doc_id": self.doc_id,
            "content_hash": self.content_hash,
            # Text content for embedding
            "text": content,
            "content": content,
            "parent_content": content,
            # Metadata
            "content_type": "image",
            "image_type": self.image_type,
            "page_num": self.page_number,
            "image_index": self.image_index,
            "width": self.width,
            "height": self.height,
            "format": self.format,
            "caption": self.caption,
            "ocr_text": self.ocr_text,
            "description": self.description,
            "section": f"Image (Page {self.page_number})",
        }


# ═══════════════════════════════════════════════════════════════════════════════
# PDF IMAGE EXTRACTION
# ═══════════════════════════════════════════════════════════════════════════════


def extract_images_from_pdf(
    pdf_bytes: bytes,
    doc_id: str,
    enable_ocr: bool = True,
    enable_description: bool = False,
) -> list[ExtractedImage]:
    """
    Extract images from a PDF document.
    
    Args:
        pdf_bytes: PDF file content as bytes
        doc_id: Document ID for tracking
        enable_ocr: Whether to run OCR on extracted images
        enable_description: Whether to generate LLM descriptions
        
    Returns:
        List of ExtractedImage objects
    """
    try:
        import fitz  # PyMuPDF
    except ImportError:
        logger.warning("pymupdf_not_installed_skipping_image_extraction")
        return []
    
    images: list[ExtractedImage] = []
    seen_hashes: set[str] = set()  # For deduplication
    
    try:
        pdf = fitz.open(stream=pdf_bytes, filetype="pdf")
        
        for page_num, page in enumerate(pdf, start=1):
            page_images = 0
            
            # Get images from page
            image_list = page.get_images(full=True)
            
            for img_idx, img_info in enumerate(image_list):
                if page_images >= MAX_IMAGES_PER_PAGE:
                    break
                
                try:
                    xref = img_info[0]
                    
                    # Extract image bytes
                    base_image = pdf.extract_image(xref)
                    image_bytes = base_image["image"]
                    img_format = base_image["ext"]
                    width = base_image["width"]
                    height = base_image["height"]
                    
                    # Check minimum size
                    if width < MIN_IMAGE_WIDTH or height < MIN_IMAGE_HEIGHT:
                        continue
                    if width * height < MIN_IMAGE_AREA:
                        continue
                    
                    # Deduplicate by hash
                    img_hash = hashlib.sha256(image_bytes).hexdigest()[:32]
                    if img_hash in seen_hashes:
                        continue
                    seen_hashes.add(img_hash)
                    
                    # Create image object
                    image = ExtractedImage(
                        image_bytes=image_bytes,
                        format=img_format,
                        width=width,
                        height=height,
                        page_number=page_num,
                        image_index=img_idx,
                        doc_id=doc_id,
                        content_hash=img_hash,
                    )
                    
                    # Classify image type
                    image.image_type = _classify_image_type(image_bytes, width, height)
                    
                    # Run OCR if enabled
                    if enable_ocr:
                        image.ocr_text = _extract_ocr_text(image_bytes)
                    
                    # Generate description if enabled
                    if enable_description and ENABLE_LLM_DESCRIPTION:
                        image.description = _generate_image_description(image)
                    
                    # Try to find caption
                    image.caption = _find_image_caption(page, img_idx)
                    
                    images.append(image)
                    page_images += 1
                    
                except Exception as e:
                    logger.debug(f"Failed to extract image {img_idx} from page {page_num}: {e}")
                    continue
        
        pdf.close()
        
        logger.info(
            "pdf_image_extraction_complete",
            doc_id=doc_id,
            image_count=len(images),
        )
        
    except Exception as e:
        logger.error("pdf_image_extraction_failed", doc_id=doc_id, error=str(e))
    
    return images


def _classify_image_type(image_bytes: bytes, width: int, height: int) -> str:
    """
    Classify the type of image based on characteristics.
    
    Types: chart, diagram, photo, logo, signature, generic
    """
    # Size-based heuristics
    aspect_ratio = width / height if height > 0 else 1
    
    # Very wide images might be charts/diagrams
    if aspect_ratio > 2.5:
        return "chart"
    
    # Very tall images might be diagrams
    if aspect_ratio < 0.4:
        return "diagram"
    
    # Small square-ish images might be logos
    if width < 200 and height < 200 and 0.7 < aspect_ratio < 1.4:
        return "logo"
    
    # Very small images might be signatures or icons
    if width < 150 or height < 150:
        return "signature"
    
    # Large images are likely photos or diagrams
    if width * height > 200_000:
        return "photo"
    
    return "generic"


def _extract_ocr_text(image_bytes: bytes) -> str:
    """
    Extract text from image using OCR.
    
    Tries multiple OCR backends in order:
    1. pytesseract (most accurate)
    2. easyocr (good for multi-language)
    """
    ocr_text = ""
    
    # Try pytesseract first
    try:
        from PIL import Image
        import pytesseract
        
        image = Image.open(io.BytesIO(image_bytes))
        ocr_text = pytesseract.image_to_string(image)
        ocr_text = _clean_ocr_text(ocr_text)
        
        if ocr_text:
            return ocr_text
            
    except ImportError:
        pass
    except Exception as e:
        logger.debug(f"pytesseract OCR failed: {e}")
    
    # Try easyocr as fallback
    try:
        import easyocr
        
        reader = easyocr.Reader(["en"], gpu=False, verbose=False)
        result = reader.readtext(image_bytes)
        
        texts = [text for _, text, conf in result if conf > OCR_CONFIDENCE_THRESHOLD]
        ocr_text = " ".join(texts)
        ocr_text = _clean_ocr_text(ocr_text)
        
    except ImportError:
        pass
    except Exception as e:
        logger.debug(f"easyocr failed: {e}")
    
    return ocr_text


def _clean_ocr_text(text: str) -> str:
    """Clean OCR text output."""
    if not text:
        return ""
    
    # Remove excessive whitespace
    import re
    text = re.sub(r'\s+', ' ', text)
    text = text.strip()
    
    # Remove very short results (likely noise)
    if len(text) < 5:
        return ""
    
    return text


def _generate_image_description(image: ExtractedImage) -> str:
    """
    Generate a natural language description of the image using LLM.
    
    Requires a vision-capable model (GPT-4V, Claude 3, etc.)
    """
    # This would call a vision model to describe the image
    # For now, return empty - would need async implementation
    return ""


def _find_image_caption(page, image_index: int) -> Optional[str]:
    """
    Try to find a caption for the image from nearby text.
    
    Looks for patterns like "Figure 1:", "Fig. 2:", "Image:", etc.
    """
    try:
        text = page.get_text() or ""
        
        import re
        
        # Look for figure/image captions
        patterns = [
            r'(?:Figure|Fig\.?|Image|Chart|Diagram)\s*\d+[\s:.\-]+([^\n]+)',
            r'(?:Source|Note):\s*([^\n]+)',
        ]
        
        for pattern in patterns:
            match = re.search(pattern, text, re.IGNORECASE)
            if match:
                caption = match.group(1).strip()
                if len(caption) > 10 and len(caption) < 200:
                    return caption
                    
    except Exception:
        pass
    
    return None


# ═══════════════════════════════════════════════════════════════════════════════
# UTILITY FUNCTIONS
# ═══════════════════════════════════════════════════════════════════════════════


def images_to_chunks(
    images: list[ExtractedImage],
    doc_id: str,
    start_chunk_index: int = 0,
) -> list[dict]:
    """
    Convert extracted images to indexable chunks.
    
    Args:
        images: List of ExtractedImage objects
        doc_id: Document ID
        start_chunk_index: Starting index for chunk numbering
        
    Returns:
        List of chunk dictionaries ready for vector indexing
    """
    chunks = []
    
    for i, image in enumerate(images):
        payload = image.to_qdrant_payload()
        payload["chunk_index"] = start_chunk_index + i
        chunks.append(payload)
    
    return chunks


def extract_images_from_document(
    content: bytes,
    file_extension: str,
    doc_id: str,
    enable_ocr: bool = True,
) -> list[ExtractedImage]:
    """
    Extract images from any supported document type.
    
    Args:
        content: File content as bytes
        file_extension: File extension (.pdf, etc.)
        doc_id: Document ID
        enable_ocr: Whether to run OCR
        
    Returns:
        List of ExtractedImage objects
    """
    ext = file_extension.lower().lstrip(".")
    
    if ext == "pdf":
        return extract_images_from_pdf(content, doc_id, enable_ocr=enable_ocr)
    else:
        logger.debug("no_image_extraction_for_file_type", file_type=ext)
        return []


# ═══════════════════════════════════════════════════════════════════════════════
# EXPORTS
# ═══════════════════════════════════════════════════════════════════════════════

__all__ = [
    "ExtractedImage",
    "extract_images_from_pdf",
    "extract_images_from_document",
    "images_to_chunks",
    "MIN_IMAGE_WIDTH",
    "MIN_IMAGE_HEIGHT",
    "MIN_IMAGE_AREA",
]
