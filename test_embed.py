import asyncio
import sys
sys.path.insert(0, 'D:/MK/LendAIPerfect/EAIP_BK/EAIP_V2/agent/src')

async def test_embed():
    from eaip.services.vector_indexer import get_embedding
    from eaip.config import get_settings
    
    settings = get_settings()
    print('Settings:')
    print(f'  use_github_embeddings: {settings.use_github_embeddings}')
    print(f'  github_token exists: {bool(settings.github_token)}')
    print(f'  github_embed_model: {getattr(settings, "github_embed_model", "NOT SET")}')
    
    print('')
    print('Testing embedding...')
    try:
        emb = await get_embedding('test text')
        print(f'Got {len(emb)} dimensions')
    except Exception as e:
        print(f'ERROR: {e}')
        import traceback
        traceback.print_exc()

asyncio.run(test_embed())
