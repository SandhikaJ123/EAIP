import getpass, sqlite3, sys
sys.path.insert(0, ".")
EMAIL = "admin@eaip.com"
hash_fn = verify_fn = None
try:
    import agent.src.eaip.api.routes.auth as auth
    for n in ("get_password_hash", "hash_password", "_hash_password", "hash_pw"):
        if hasattr(auth, n): hash_fn = getattr(auth, n); break
    for n in ("verify_password", "_verify_password", "check_password"):
        if hasattr(auth, n): verify_fn = getattr(auth, n); break
except Exception as e:
    print("note: could not load the app's auth code:", e)
if hash_fn is None:
    import bcrypt
    hash_fn = lambda p: bcrypt.hashpw(p.encode(), bcrypt.gensalt()).decode()
    print("using bcrypt directly")
else:
    print("using the app's own function:", hash_fn.__name__)
c = sqlite3.connect("data/eaip.db")
cols = [r[1] for r in c.execute("pragma table_info(users)")]
pcol = next((x for x in cols if "pass" in x.lower()), None)
if not pcol:
    sys.exit("STOPPED - no password column found in users: %s" % cols)
if not c.execute("select 1 from users where email=?", (EMAIL,)).fetchone():
    sys.exit("STOPPED - %s not found" % EMAIL)
p1 = getpass.getpass("New password for %s: " % EMAIL)
p2 = getpass.getpass("Type it again: ")
if p1 != p2 or len(p1) < 10:
    sys.exit("STOPPED - passwords did not match, or shorter than 10 characters. Nothing changed.")
h = hash_fn(p1)
c.execute("update users set %s=? where email=?" % pcol, (h, EMAIL))
c.commit()
print("DONE - password updated for", EMAIL, "(column:", pcol + ")")
if verify_fn:
    print("check with the app's own verify function:", verify_fn(p1, h))
