import sqlite3
c = sqlite3.connect("data/eaip.db")

fixes = [
    ("ADMIN_Office_Facilities_And_Access_Policy", "ADMIN", "L1"),
    ("FIN_Expense_And_Reimbursement_Policy",      "FIN",   "L2"),
    ("MGMT_Board_Delegation_Of_Authority",        "MGMT",  "L3"),
]

for title, dept, level in fixes:
    n = c.execute("UPDATE documents SET department = ?, access_level = ? WHERE title = ?",
                  (dept, level, title)).rowcount
    print(f"  {title[:44]:46} -> {dept:7} {level}   ({n} row)")
c.commit()

print()
print("--- test documents now ---")
for r in c.execute("""SELECT title, department, access_level FROM documents
                      WHERE title LIKE 'ADMIN%' OR title LIKE 'FIN%' OR title LIKE 'IT_%'
                      OR title LIKE 'HR_%' OR title LIKE 'MGMT%' OR title LIKE 'OTHERS%'
                      ORDER BY title"""):
    print(f"  {r[0][:44]:46} {r[1]:8} {r[2]}")
