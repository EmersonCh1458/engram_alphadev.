import json
import sys

path = sys.argv[1]
d = json.load(open(path, encoding="utf-8"))
if isinstance(d, list):
    d = d[-1]
print("run", d.get("run"), "status", d.get("status"), "budget", d.get("budget"), "remaining", d.get("remaining"))
for j in d.get("jobs", []):
    reason = (j.get("reason") or "").replace("\n", " ")[:70]
    print("{:<18} {:<8} scanned={:<4} changed={:<4} proposals={:<3} {}".format(
        j.get("name"), j.get("status"), j.get("scanned"), j.get("changed"), j.get("proposals"), reason))
