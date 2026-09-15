"""Debug document search error."""
import sys
sys.path.insert(0, 'D:/MK/LendAIPerfect/EAIP_BK/EAIP_V2/agent/src')
import asyncio
from eaip.engines.document_engine import document_query
from eaip.core.scope_resolver import UserContext
from eaip.db.database import get_db

async def test():
    user = UserContext(
        user_id='test',
        email='admin@eaip.com',
        department='MGMT',
        role='admin',
        access_level=4,
        is_super_admin=True
    )
    
    # Get DB session
    db = next(get_db())
    
    try:
        print("Starting document_query...")
        result = await document_query(
            query='What is ADCB-1420?',
            user=user,
            db=db,
            context_doc_ids=None
        )
        print(f"Result type: {type(result)}")
        answer = result.get("answer", "N/A")
        print(f"Answer ({len(answer)} chars): {answer[:300]}...")
        print(f"Sources: {len(result.get('sources', []))}")
        print(f"Low confidence: {result.get('low_confidence', False)}")
        print(f"Confidence warning: {result.get('confidence_warning', 'None')}")
    except Exception as e:
        print(f"ERROR: {e}")
        import traceback
        traceback.print_exc()

if __name__ == "__main__":
    asyncio.run(test())
