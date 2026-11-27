import sqlite3
c = sqlite3.connect("data/eaip.db")

mapping = {
    "HR": "HR",
    "MGMT": "MGMT",
    "IT": "IT",
    "FIN": "FIN",
    "OTHERS": "OTHERS",
    "Admin": "ADMIN",
    "Admin Internal KB": "ADMIN",
    "MAINT": "OTHERS",
    "Root": "OTHERS",
}

for folder, dept in mapping.items():
    c.execute("UPDATE sharepoint_folders SET department = ? WHERE folder_name = ?", (dept, folder))
c.commit()

print("--- folder to department ---")
for r in c.execute("SELECT folder_name, department FROM sharepoint_folders ORDER BY folder_name"):
    print(f"  {r[0]:22} {r[1]}")
