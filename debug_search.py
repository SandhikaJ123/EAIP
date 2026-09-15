import pandas as pd
import re

# Load the Excel file
df = pd.read_excel('D:/MK/LendAIPerfect/EAIP_BK/EAIP_V2/data/uploads/MGMT/455f4661-ed56-4b9e-ab51-a69ea33250b3.xlsx', sheet_name='All Defects')

question = "solution for the issue Unable to move COP application at any queue"

# Extract search terms (same logic as excel_query_engine)
stopwords = {'what', 'is', 'the', 'for', 'a', 'an', 'to', 'of', 'in', 'how', 'why', 
             'when', 'where', 'which', 'can', 'do', 'does', 'did', 'has', 'have', 
             'be', 'been', 'being', 'are', 'was', 'were', 'will', 'would', 'could',
             'should', 'may', 'might', 'must', 'shall', 'issue', 'problem', 'solution',
             'find', 'show', 'get', 'tell', 'me', 'about', 'with', 'from', 'and', 'or'}

words = re.findall(r'\b[a-zA-Z]{3,}\b', question.lower())
search_terms = [w for w in words if w not in stopwords]
print(f"Search terms: {search_terms}")

# Create combined text column - fixed dtype detection
text_cols = [c for c in df.columns 
            if df[c].dtype == 'object' 
            or 'str' in str(df[c].dtype).lower()
            or 'string' in str(df[c].dtype).lower()
            or pd.api.types.is_string_dtype(df[c])]
print(f"Text columns: {text_cols}")

df['_search_text'] = df[text_cols].fillna('').astype(str).agg(' '.join, axis=1).str.lower()

# Score each row
df['_match_score'] = 0
for term in search_terms[:8]:
    df['_match_score'] += df['_search_text'].str.contains(term.lower(), case=False, na=False).astype(int)

# Check ADCB-954's score
row_954 = df[df['Issue key'] == 'ADCB-954']
print(f"\nADCB-954 score: {row_954['_match_score'].values[0]}")
print(f"ADCB-954 text: {row_954['_search_text'].values[0][:300]}")

# Get top scored rows
min_score = min(2, len(search_terms))
matching = df[df['_match_score'] >= min_score].sort_values('_match_score', ascending=False)
print(f"\nMatching rows (score >= {min_score}): {len(matching)}")
print(f"Score distribution: {df['_match_score'].value_counts().sort_index(ascending=False).head(10).to_dict()}")

print(f"\nTop 10 matches by score:")
for i, (_, row) in enumerate(matching.head(10).iterrows()):
    print(f"  {i+1}. Score={row['_match_score']} | {row['Issue key']} | {row['Summary'][:60]}")
