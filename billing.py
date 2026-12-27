"""Limit, VIP va to'lov cheklari."""
import json, os, time, uuid

PATH = os.path.join(os.environ.get("DATA_DIR", "."), "users.json")
FREE = int(os.environ.get("FREE_LIMIT", 5))
PRICE_ONE = int(os.environ.get("PRICE_ONE", 1000))     # 1 ta video, so'm
PRICE_VIP = int(os.environ.get("PRICE_VIP", 30000))    # VIP, so'm
VIP_DAYS = int(os.environ.get("VIP_DAYS", 30))


def _load():
    try:
        with open(PATH) as f:
            return json.load(f)
    except FileNotFoundError:
        return {"users": {}, "orders": {}}


def _save(db):
    with open(PATH + ".tmp", "w") as f:
        json.dump(db, f)
    os.replace(PATH + ".tmp", PATH)


def _user(db, uid):
    return db["users"].setdefault(str(uid), {"left": FREE, "vip": 0})


def status(uid):
    u = _user(_load(), uid)
    if u["vip"] > time.time():
        return "💎 VIP: " + time.strftime("%d.%m.%Y", time.localtime(u["vip"])) + " gacha cheksiz"
    return f"🎟 Qolgan videolar: {u['left']}"


def can_make(uid):
    u = _user(_load(), uid)
    return u["vip"] > time.time() or u["left"] > 0


def spend(uid):
    db = _load()
    u = _user(db, uid)
    if u["vip"] <= time.time():
        u["left"] = max(u["left"] - 1, 0)
    _save(db)


def price(count):
    """count=0 bu VIP."""
    return count * PRICE_ONE if count else PRICE_VIP


def new_order(uid, count):
    db = _load()
    oid = uuid.uuid4().hex[:10]
    db["orders"][oid] = {"uid": uid, "count": count, "sum": price(count), "done": False}
    _save(db)
    return oid


def close(oid, approve):
    db = _load()
    o = db["orders"].get(oid)
    if not o or o["done"]:
        return None
    o["done"] = True
    if approve:
        u = _user(db, o["uid"])
        if o["count"]:
            u["left"] += o["count"]
        else:
            u["vip"] = max(u["vip"], time.time()) + VIP_DAYS * 86400
    _save(db)
    return o
