
from flask import Flask, render_template, request, redirect, url_for, session, flash
from werkzeug.security import generate_password_hash, check_password_hash
from functools import wraps
from datetime import datetime
import sqlite3, os

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "change-this-secret-key-for-production")
DB_PATH = os.environ.get("DATABASE_PATH", os.path.join(os.path.dirname(__file__), "stockflow.db"))

def db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn

def init_db():
    with db() as con:
        con.executescript("""
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT UNIQUE NOT NULL,
            password_hash TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS categories (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT UNIQUE NOT NULL
        );
        CREATE TABLE IF NOT EXISTS products (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            category_id INTEGER,
            price REAL NOT NULL DEFAULT 0 CHECK(price >= 0),
            quantity INTEGER NOT NULL DEFAULT 0 CHECK(quantity >= 0),
            min_quantity INTEGER NOT NULL DEFAULT 0 CHECK(min_quantity >= 0),
            FOREIGN KEY(category_id) REFERENCES categories(id) ON DELETE SET NULL
        );
        CREATE TABLE IF NOT EXISTS sales (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            sale_date TEXT NOT NULL,
            total REAL NOT NULL
        );
        CREATE TABLE IF NOT EXISTS sale_items (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            sale_id INTEGER NOT NULL,
            product_id INTEGER NOT NULL,
            product_name TEXT NOT NULL,
            quantity INTEGER NOT NULL,
            unit_price REAL NOT NULL,
            line_total REAL NOT NULL,
            FOREIGN KEY(sale_id) REFERENCES sales(id) ON DELETE CASCADE,
            FOREIGN KEY(product_id) REFERENCES products(id)
        );
        """)
        user = con.execute("SELECT id FROM users WHERE username='admin'").fetchone()
        if not user:
            con.execute("INSERT INTO users(username,password_hash) VALUES(?,?)",
                        ("admin", generate_password_hash("admin123")))
        if con.execute("SELECT COUNT(*) FROM categories").fetchone()[0] == 0:
            con.executemany("INSERT INTO categories(name) VALUES(?)",
                            [("Épices",), ("Condiments",), ("Autres",)])
        if con.execute("SELECT COUNT(*) FROM products").fetchone()[0] == 0:
            con.executemany("""INSERT INTO products(name,category_id,price,quantity,min_quantity)
                               VALUES(?,?,?,?,?)""",
                            [("Poivre noir",1,1500,25,5), ("Paprika",1,2000,12,4),
                             ("Ail en poudre",2,1750,3,5)])

def login_required(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        if not session.get("user_id"):
            return redirect(url_for("login"))
        return fn(*args, **kwargs)
    return wrapper

@app.route("/login", methods=["GET","POST"])
def login():
    if request.method == "POST":
        username = request.form.get("username","").strip()
        password = request.form.get("password","")
        with db() as con:
            user = con.execute("SELECT * FROM users WHERE username=?", (username,)).fetchone()
        if user and check_password_hash(user["password_hash"], password):
            session.clear()
            session["user_id"] = user["id"]
            session["username"] = user["username"]
            return redirect(url_for("dashboard"))
        flash("Identifiants incorrects.", "danger")
    return render_template("login.html")

@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("login"))

@app.route("/")
@login_required
def dashboard():
    with db() as con:
        product_count = con.execute("SELECT COUNT(*) FROM products").fetchone()[0]
        stock_units = con.execute("SELECT COALESCE(SUM(quantity),0) FROM products").fetchone()[0]
        low_stock = con.execute("""SELECT p.*, c.name category FROM products p
                                   LEFT JOIN categories c ON c.id=p.category_id
                                   WHERE p.quantity <= p.min_quantity ORDER BY p.quantity""").fetchall()
        sales_total = con.execute("SELECT COALESCE(SUM(total),0) FROM sales").fetchone()[0]
        recent = con.execute("SELECT * FROM sales ORDER BY id DESC LIMIT 5").fetchall()
    return render_template("dashboard.html", product_count=product_count, stock_units=stock_units,
                           low_stock=low_stock, sales_total=sales_total, recent=recent)

@app.route("/products", methods=["GET","POST"])
@login_required
def products():
    with db() as con:
        if request.method == "POST":
            name = request.form.get("name","").strip()
            category_id = request.form.get("category_id") or None
            try:
                price = float(request.form.get("price","0"))
                quantity = int(request.form.get("quantity","0"))
                minimum = int(request.form.get("min_quantity","0"))
                if not name or price < 0 or quantity < 0 or minimum < 0: raise ValueError()
                con.execute("""INSERT INTO products(name,category_id,price,quantity,min_quantity)
                               VALUES(?,?,?,?,?)""", (name,category_id,price,quantity,minimum))
                flash("Produit ajouté.", "success")
            except (ValueError, TypeError):
                flash("Vérifie les champs : prix et quantités doivent être valides et positifs.", "danger")
            return redirect(url_for("products"))
        rows = con.execute("""SELECT p.*, c.name category FROM products p
                              LEFT JOIN categories c ON c.id=p.category_id ORDER BY p.name""").fetchall()
        categories = con.execute("SELECT * FROM categories ORDER BY name").fetchall()
    return render_template("products.html", products=rows, categories=categories)

@app.route("/products/<int:pid>/edit", methods=["GET","POST"])
@login_required
def edit_product(pid):
    with db() as con:
        product = con.execute("SELECT * FROM products WHERE id=?", (pid,)).fetchone()
        if not product: return redirect(url_for("products"))
        categories = con.execute("SELECT * FROM categories ORDER BY name").fetchall()
        if request.method == "POST":
            try:
                name=request.form.get("name","").strip()
                price=float(request.form.get("price","0"))
                quantity=int(request.form.get("quantity","0"))
                minimum=int(request.form.get("min_quantity","0"))
                category_id=request.form.get("category_id") or None
                if not name or price < 0 or quantity < 0 or minimum < 0: raise ValueError()
                con.execute("""UPDATE products SET name=?,category_id=?,price=?,quantity=?,min_quantity=?
                               WHERE id=?""", (name,category_id,price,quantity,minimum,pid))
                flash("Produit modifié.", "success")
                return redirect(url_for("products"))
            except (ValueError, TypeError):
                flash("Valeurs invalides.", "danger")
    return render_template("edit_product.html", product=product, categories=categories)

@app.route("/products/<int:pid>/delete", methods=["POST"])
@login_required
def delete_product(pid):
    with db() as con:
        used = con.execute("SELECT COUNT(*) FROM sale_items WHERE product_id=?", (pid,)).fetchone()[0]
        if used:
            flash("Suppression impossible : ce produit figure dans l'historique des ventes.", "warning")
        else:
            con.execute("DELETE FROM products WHERE id=?", (pid,))
            flash("Produit supprimé.", "success")
    return redirect(url_for("products"))

@app.route("/categories", methods=["GET","POST"])
@login_required
def categories():
    with db() as con:
        if request.method == "POST":
            name=request.form.get("name","").strip()
            if name:
                try:
                    con.execute("INSERT INTO categories(name) VALUES(?)",(name,))
                    flash("Catégorie ajoutée.", "success")
                except sqlite3.IntegrityError:
                    flash("Cette catégorie existe déjà.", "warning")
            else: flash("Le nom est obligatoire.", "danger")
            return redirect(url_for("categories"))
        rows=con.execute("SELECT * FROM categories ORDER BY name").fetchall()
    return render_template("categories.html", categories=rows)

@app.route("/sales", methods=["GET","POST"])
@login_required
def sales():
    with db() as con:
        if request.method == "POST":
            product_ids=request.form.getlist("product_id")
            quantities=request.form.getlist("quantity")
            items=[]
            try:
                for pid, qty_text in zip(product_ids, quantities):
                    qty=int(qty_text)
                    if qty <= 0: raise ValueError()
                    product=con.execute("SELECT * FROM products WHERE id=?", (pid,)).fetchone()
                    if not product or product["quantity"] < qty:
                        raise ValueError("stock")
                    items.append((product,qty))
                if not items: raise ValueError()
                total=sum(p["price"]*q for p,q in items)
                cur=con.execute("INSERT INTO sales(sale_date,total) VALUES(?,?)",
                                (datetime.now().strftime("%Y-%m-%d %H:%M:%S"),total))
                sale_id=cur.lastrowid
                for p,q in items:
                    con.execute("""INSERT INTO sale_items(sale_id,product_id,product_name,quantity,unit_price,line_total)
                                   VALUES(?,?,?,?,?,?)""",
                                (sale_id,p["id"],p["name"],q,p["price"],p["price"]*q))
                    con.execute("UPDATE products SET quantity=quantity-? WHERE id=?", (q,p["id"]))
                flash("Vente enregistrée et stock mis à jour.", "success")
            except (ValueError, TypeError):
                flash("Vente refusée : vérifie les quantités et le stock disponible.", "danger")
            return redirect(url_for("sales"))
        products=con.execute("SELECT * FROM products WHERE quantity>0 ORDER BY name").fetchall()
        history=con.execute("SELECT * FROM sales ORDER BY id DESC").fetchall()
    return render_template("sales.html", products=products, sales=history)

@app.route("/sales/<int:sid>")
@login_required
def sale_detail(sid):
    with db() as con:
        sale=con.execute("SELECT * FROM sales WHERE id=?", (sid,)).fetchone()
        items=con.execute("SELECT * FROM sale_items WHERE sale_id=?", (sid,)).fetchall()
    return render_template("sale_detail.html", sale=sale, items=items)

@app.route("/stock")
@login_required
def stock():
    with db() as con:
        rows=con.execute("""SELECT p.*, c.name category FROM products p
                            LEFT JOIN categories c ON c.id=p.category_id
                            ORDER BY p.quantity ASC""").fetchall()
    return render_template("stock.html", products=rows)

if __name__ == "__main__":
    init_db()
    app.run(debug=True)
