"""Restaurant QR ordering system (Flask + SQLite)."""
import csv
import hmac
import hashlib
import io
import os
import secrets
import sqlite3
from datetime import datetime
from functools import wraps

from flask import (Flask, Response, abort, g, jsonify, redirect,
                   render_template, request, session, url_for)

# ---------------------------------------------------------------- settings
RESTAURANT_NAME = os.environ.get("RESTAURANT_NAME", "Your Restaurant")
CURRENCY = os.environ.get("CURRENCY", "$")
TABLE_COUNT = int(os.environ.get("TABLE_COUNT", 10))
STAFF_PASSWORD = os.environ.get("STAFF_PASSWORD", "staff123")
SECRET_KEY = os.environ.get("SECRET_KEY", "change-this-secret-key")
DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "restaurant.db")
FMT = "%Y-%m-%d %H:%M:%S"
STATUSES = ("new", "preparing", "ready", "served", "cancelled")

app = Flask(__name__)
app.secret_key = SECRET_KEY


@app.context_processor
def inject_globals():
    return dict(restaurant=RESTAURANT_NAME, currency=CURRENCY)


# ---------------------------------------------------------------- database
SCHEMA = """
CREATE TABLE IF NOT EXISTS menu_items(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  category TEXT NOT NULL, name TEXT NOT NULL, description TEXT DEFAULT '',
  price REAL NOT NULL, emoji TEXT DEFAULT '', available INTEGER DEFAULT 1);
CREATE TABLE IF NOT EXISTS orders(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  code TEXT UNIQUE NOT NULL, table_no INTEGER NOT NULL,
  status TEXT NOT NULL DEFAULT 'new', note TEXT DEFAULT '',
  total REAL NOT NULL, prep_minutes INTEGER,
  created_at TEXT NOT NULL, started_at TEXT, ready_at TEXT, served_at TEXT);
CREATE TABLE IF NOT EXISTS order_items(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  order_id INTEGER NOT NULL REFERENCES orders(id),
  name TEXT NOT NULL, price REAL NOT NULL, qty INTEGER NOT NULL);
"""

# Edit these to your real menu (only used the first time the database is created)
SEED = [
    ("Starters", "Crispy Samosa", "Golden pastry, spiced potato and peas, mint chutney", 4.5, "🥟"),
    ("Starters", "Chicken Wings", "Smoky glaze, charred lime, house dip", 7.0, "🍗"),
    ("Starters", "Garden Salad", "Seasonal greens, cucumber, lemon dressing", 5.5, "🥗"),
    ("Mains", "Beef Tehari", "Fragrant mustard-oil rice, slow-cooked beef, boiled egg", 11.0, "🍛"),
    ("Mains", "Grilled Chicken Plate", "Herb marinade, roasted vegetables, garlic rice", 12.5, "🍽️"),
    ("Mains", "Kacchi Biryani", "Layered basmati and marinated mutton, borhani on the side", 14.0, "🍚"),
    ("Mains", "Margherita Pizza", "Wood-fired base, tomato, mozzarella, basil", 10.0, "🍕"),
    ("Drinks", "Fresh Lime Soda", "Sweet, salty or mixed", 3.0, "🍋"),
    ("Drinks", "Mango Lassi", "Thick, chilled, lightly spiced", 4.0, "🥭"),
    ("Drinks", "Masala Tea", "Brewed with ginger and cardamom", 2.0, "🍵"),
    ("Desserts", "Rasmalai", "Soft cheese dumplings in saffron milk", 4.5, "🍮"),
    ("Desserts", "Chocolate Brownie", "Warm, with vanilla ice cream", 5.5, "🍫"),
]


def init_db():
    db = sqlite3.connect(DB_PATH)
    db.executescript(SCHEMA)
    if db.execute("SELECT COUNT(*) FROM menu_items").fetchone()[0] == 0:
        db.executemany(
            "INSERT INTO menu_items(category,name,description,price,emoji) VALUES (?,?,?,?,?)", SEED)
    db.commit()
    db.close()


def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(DB_PATH)
        g.db.row_factory = sqlite3.Row
    return g.db


@app.teardown_appcontext
def close_db(_exc=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


init_db()


# ---------------------------------------------------------------- helpers
def now():
    return datetime.now().strftime(FMT)


def table_token(table_no):
    """Secret per-table key printed inside the QR code, so only real table QR codes work."""
    return hmac.new(SECRET_KEY.encode(), str(table_no).encode(), hashlib.sha256).hexdigest()[:12]


def valid_table(table_no, key):
    return 1 <= table_no <= TABLE_COUNT and hmac.compare_digest(table_token(table_no), str(key))


def order_dict(row, db):
    items = db.execute("SELECT name, price, qty FROM order_items WHERE order_id=?",
                       (row["id"],)).fetchall()
    remaining = None
    if row["status"] == "preparing" and row["started_at"] and row["prep_minutes"]:
        elapsed = (datetime.now() - datetime.strptime(row["started_at"], FMT)).total_seconds()
        remaining = max(0, int(row["prep_minutes"] * 60 - elapsed))
    d = dict(row)
    d["items"] = [dict(i) for i in items]
    d["remaining"] = remaining
    d["time"] = row["created_at"][11:16]
    return d


def staff_required(view):
    @wraps(view)
    def wrapper(*args, **kwargs):
        if not session.get("staff"):
            if request.path.startswith("/api/"):
                return jsonify(error="Login required"), 401
            return redirect(url_for("staff_login"))
        return view(*args, **kwargs)
    return wrapper


# ---------------------------------------------------------------- customer side
@app.route("/")
def home():
    return render_template("index.html")


@app.route("/t/<int:table_no>")
def menu(table_no):
    key = request.args.get("k", "")
    if not valid_table(table_no, key):
        return render_template("index.html", error="This QR code isn't valid. "
                               "Please scan the code on your table."), 403
    rows = get_db().execute(
        "SELECT * FROM menu_items WHERE available=1 ORDER BY id").fetchall()
    categories = {}
    for r in rows:
        categories.setdefault(r["category"], []).append(dict(r))
    lookup = {r["id"]: {"name": r["name"], "price": r["price"]} for r in rows}
    return render_template("menu.html", table=table_no, key=key,
                           categories=categories, lookup=lookup)


@app.post("/api/order")
def create_order():
    data = request.get_json(silent=True) or {}
    try:
        table_no = int(data.get("table"))
    except (TypeError, ValueError):
        return jsonify(error="Missing table number."), 400
    if not valid_table(table_no, data.get("k", "")):
        return jsonify(error="Invalid QR code. Please scan the code on your table."), 403

    db = get_db()
    chosen, total = [], 0.0
    for line in data.get("items") or []:
        try:
            item_id, qty = int(line["id"]), int(line["qty"])
        except (KeyError, TypeError, ValueError):
            continue
        if not 1 <= qty <= 20:
            continue
        item = db.execute("SELECT * FROM menu_items WHERE id=? AND available=1",
                          (item_id,)).fetchone()
        if item:
            chosen.append((item, qty))
            total += item["price"] * qty
    if not chosen:
        return jsonify(error="Your order is empty. Add at least one item."), 400

    code = secrets.token_urlsafe(6)
    cur = db.execute(
        "INSERT INTO orders(code, table_no, note, total, created_at) VALUES (?,?,?,?,?)",
        (code, table_no, str(data.get("note") or "")[:300], round(total, 2), now()))
    db.executemany(
        "INSERT INTO order_items(order_id, name, price, qty) VALUES (?,?,?,?)",
        [(cur.lastrowid, i["name"], i["price"], q) for i, q in chosen])
    db.commit()
    return jsonify(url=url_for("order_status", code=code))


@app.route("/order/<code>")
def order_status(code):
    row = get_db().execute("SELECT * FROM orders WHERE code=?", (code,)).fetchone()
    if not row:
        abort(404)
    return render_template("status.html", order=order_dict(row, get_db()))


@app.route("/api/order/<code>")
def order_status_api(code):
    db = get_db()
    row = db.execute("SELECT * FROM orders WHERE code=?", (code,)).fetchone()
    if not row:
        abort(404)
    o = order_dict(row, db)
    return jsonify(status=o["status"], remaining=o["remaining"], prep_minutes=o["prep_minutes"])


# ---------------------------------------------------------------- staff side
@app.route("/staff/login", methods=["GET", "POST"])
def staff_login():
    error = None
    if request.method == "POST":
        if hmac.compare_digest(request.form.get("password", ""), STAFF_PASSWORD):
            session["staff"] = True
            return redirect(url_for("staff_board"))
        error = "Wrong password. Try again."
    return render_template("login.html", error=error)


@app.route("/staff/logout")
def staff_logout():
    session.clear()
    return redirect(url_for("staff_login"))


def board_data():
    db = get_db()
    rows = db.execute("SELECT * FROM orders WHERE status IN ('new','preparing','ready') "
                      "ORDER BY id").fetchall()
    cols = {"new": [], "preparing": [], "ready": []}
    for r in rows:
        cols[r["status"]].append(order_dict(r, db))
    return cols


@app.route("/staff")
@staff_required
def staff_board():
    return render_template("staff.html", cols=board_data())


@app.route("/api/staff/board")
@staff_required
def staff_board_fragment():
    return render_template("_board.html", cols=board_data())


@app.post("/api/staff/order/<int:order_id>")
@staff_required
def update_order(order_id):
    data = request.get_json(silent=True) or {}
    status = data.get("status")
    if status not in STATUSES:
        return jsonify(error="Bad status"), 400
    db = get_db()
    if status == "preparing":
        try:
            minutes = max(1, min(180, int(data.get("minutes"))))
        except (TypeError, ValueError):
            return jsonify(error="Enter preparation minutes"), 400
        db.execute("UPDATE orders SET status=?, prep_minutes=?, started_at=? WHERE id=?",
                   (status, minutes, now(), order_id))
    elif status == "ready":
        db.execute("UPDATE orders SET status=?, ready_at=? WHERE id=?", (status, now(), order_id))
    elif status == "served":
        db.execute("UPDATE orders SET status=?, served_at=? WHERE id=?", (status, now(), order_id))
    else:
        db.execute("UPDATE orders SET status=? WHERE id=?", (status, order_id))
    db.commit()
    return jsonify(ok=True)


def history_rows(day):
    db = get_db()
    if day:
        rows = db.execute("SELECT * FROM orders WHERE created_at LIKE ? ORDER BY id DESC",
                          (day + "%",)).fetchall()
    else:
        rows = db.execute("SELECT * FROM orders ORDER BY id DESC LIMIT 500").fetchall()
    return [order_dict(r, db) for r in rows]


@app.route("/staff/history")
@staff_required
def staff_history():
    day = request.args.get("date", "")
    orders = history_rows(day)
    revenue = sum(o["total"] for o in orders if o["status"] != "cancelled")
    return render_template("history.html", orders=orders, day=day, revenue=revenue)


@app.route("/staff/export.csv")
@staff_required
def export_csv():
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(["Order", "Table", "Status", "Items", "Total", "Note", "Placed",
                "Cooking started", "Ready", "Served", "Prep minutes"])
    for o in reversed(history_rows(request.args.get("date", ""))):
        items = "; ".join(f"{i['qty']}x {i['name']}" for i in o["items"])
        w.writerow([o["id"], o["table_no"], o["status"], items, o["total"], o["note"],
                    o["created_at"], o["started_at"], o["ready_at"], o["served_at"],
                    o["prep_minutes"]])
    return Response(out.getvalue(), mimetype="text/csv",
                    headers={"Content-Disposition": "attachment; filename=orders.csv"})


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000, debug=True)
