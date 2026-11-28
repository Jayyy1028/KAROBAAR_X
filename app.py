import sqlite3
import urllib.parse
from datetime import datetime
from flask import Flask, render_template, request, redirect, url_for, session, flash, jsonify
from werkzeug.security import generate_password_hash, check_password_hash
from groq import Groq

app = Flask(__name__)
app.secret_key = 'karobaarx_super_secret_key_change_in_production'

def get_db_connection():
    conn = sqlite3.connect('karobaarx.db')
    conn.row_factory = sqlite3.Row
    return conn

# Home Route
@app.route('/')
def home():
    if 'user_id' in session:
        return redirect(url_for('dashboard'))
    return redirect(url_for('login'))

# Registration Route
@app.route('/register', methods=['GET', 'POST'])
def register():
    if 'user_id' in session:
        return redirect(url_for('dashboard'))

    if request.method == 'POST':
        shop_name = request.form.get('shop_name', '').strip()
        owner_name = request.form.get('owner_name', '').strip()
        phone = request.form.get('phone', '').strip()
        password = request.form.get('password', '')

        if not (shop_name and owner_name and phone and password):
            flash('All fields are required!', 'danger')
            return redirect(url_for('register'))

        if len(phone) != 10 or not phone.isdigit():
            flash('Please enter a valid 10-digit phone number!', 'danger')
            return redirect(url_for('register'))

        if len(password) < 6:
            flash('Password must be at least 6 characters long!', 'danger')
            return redirect(url_for('register'))

        hashed_password = generate_password_hash(password)

        conn = get_db_connection()
        cursor = conn.cursor()

        existing_user = cursor.execute('SELECT id FROM users WHERE phone = ?', (phone,)).fetchone()
        if existing_user:
            conn.close()
            flash('This mobile number is already registered. Please login!', 'danger')
            return redirect(url_for('register'))

        cursor.execute('''
            INSERT INTO users (shop_name, owner_name, phone, password)
            VALUES (?, ?, ?, ?)
        ''', (shop_name, owner_name, phone, hashed_password))
        
        conn.commit()
        conn.close()

        flash('Registration successful! Please login with your mobile number.', 'success')
        return redirect(url_for('login'))

    return render_template('register.html')

# Login Route
@app.route('/login', methods=['GET', 'POST'])
def login():
    if 'user_id' in session:
        return redirect(url_for('dashboard'))

    if request.method == 'POST':
        phone = request.form.get('phone', '').strip()
        password = request.form.get('password', '')

        if not phone or not password:
            flash('Please enter both mobile number and password!', 'danger')
            return redirect(url_for('login'))

        conn = get_db_connection()
        user = conn.execute('SELECT * FROM users WHERE phone = ?', (phone,)).fetchone()
        conn.close()

        if user and check_password_hash(user['password'], password):
            session['user_id'] = user['id']
            session['shop_name'] = user['shop_name']
            session['owner_name'] = user['owner_name']
            flash(f"Welcome back, {user['owner_name']}!", 'success')
            return redirect(url_for('dashboard'))
        else:
            flash('Invalid mobile number or password. Please try again.', 'danger')
            return redirect(url_for('login'))

    return render_template('login.html')

# Dashboard Route
@app.route('/dashboard')
def dashboard():
    if 'user_id' not in session:
        flash('Please login first to access your dashboard.', 'danger')
        return redirect(url_for('login'))

    user_id = session['user_id']
    conn = get_db_connection()

    customers_raw = conn.execute('''
        SELECT * FROM customers WHERE user_id = ? ORDER BY name COLLATE NOCASE ASC
    ''', (user_id,)).fetchall()

    customers = []
    total_to_receive = 0.0
    total_to_give = 0.0

    for cust in customers_raw:
        gave = conn.execute('''
            SELECT COALESCE(SUM(amount), 0) as total FROM transactions 
            WHERE customer_id = ? AND type = 'GAVE'
        ''', (cust['id'],)).fetchone()['total']

        got = conn.execute('''
            SELECT COALESCE(SUM(amount), 0) as total FROM transactions 
            WHERE customer_id = ? AND type = 'GOT'
        ''', (cust['id'],)).fetchone()['total']

        net = gave - got
        if net > 0:
            total_to_receive += net
        elif net < 0:
            total_to_give += abs(net)

        customers.append({
            'id': cust['id'],
            'name': cust['name'],
            'phone': cust['phone'],
            'net_balance': net
        })

    recent_bills = conn.execute('''
        SELECT * FROM bills WHERE user_id = ? ORDER BY created_at DESC LIMIT 5
    ''', (user_id,)).fetchall()

    conn.close()

    return render_template('dashboard.html', 
                           customers=customers, 
                           total_to_receive=total_to_receive, 
                           total_to_give=total_to_give,
                           recent_bills=recent_bills)

# Add Customer Route
@app.route('/customers/new', methods=['GET', 'POST'])
def add_customer():
    if 'user_id' not in session:
        flash('Please login first.', 'danger')
        return redirect(url_for('login'))

    if request.method == 'POST':
        name = request.form.get('name', '').strip()
        phone = request.form.get('phone', '').strip()

        if not name:
            flash('Customer name is required!', 'danger')
            return redirect(url_for('add_customer'))

        conn = get_db_connection()
        conn.execute('''
            INSERT INTO customers (user_id, name, phone)
            VALUES (?, ?, ?)
        ''', (session['user_id'], name, phone))
        conn.commit()
        conn.close()

        flash(f'Customer "{name}" added successfully!', 'success')
        return redirect(url_for('dashboard'))

    return render_template('add_customer.html')

# Customer Detail Ledger Route with WhatsApp Integration
@app.route('/customer/<int:customer_id>')
def customer_detail(customer_id):
    if 'user_id' not in session:
        flash('Please login first.', 'danger')
        return redirect(url_for('login'))

    user_id = session['user_id']
    conn = get_db_connection()

    customer = conn.execute('SELECT * FROM customers WHERE id = ? AND user_id = ?', 
                            (customer_id, user_id)).fetchone()

    if not customer:
        conn.close()
        flash('Customer not found!', 'danger')
        return redirect(url_for('dashboard'))

    transactions = conn.execute('''
        SELECT * FROM transactions WHERE customer_id = ? ORDER BY created_at DESC, id DESC
    ''', (customer_id,)).fetchall()

    gave = conn.execute('''
        SELECT COALESCE(SUM(amount), 0) as total FROM transactions 
        WHERE customer_id = ? AND type = 'GAVE'
    ''', (customer_id,)).fetchone()['total']

    got = conn.execute('''
        SELECT COALESCE(SUM(amount), 0) as total FROM transactions 
        WHERE customer_id = ? AND type = 'GOT'
    ''', (customer_id,)).fetchone()['total']

    net_balance = gave - got
    conn.close()

    whatsapp_url = ""
    if net_balance > 0 and customer['phone']:
        clean_phone = customer['phone'].strip().replace(" ", "").replace("-", "")
        if len(clean_phone) == 10:
            clean_phone = "91" + clean_phone

        message = (
            f"नमस्ते {customer['name']} जी,\n\n"
            f"दुकान: *{session.get('shop_name')}* ({session.get('owner_name')})\n"
            f"आपका कुल बकाया (Pending Balance): *₹{net_balance:.2f}* है।\n\n"
            f"कृपया यथाशीघ्र भुगतान करें। धन्यवाद! 🙏\n"
            f"- KarobaarX Digital Khata"
        )
        encoded_message = urllib.parse.quote(message)
        whatsapp_url = f"https://wa.me/{clean_phone}?text={encoded_message}"

    return render_template('customer_detail.html', 
                           customer=customer, 
                           transactions=transactions, 
                           net_balance=net_balance,
                           whatsapp_url=whatsapp_url)

# Add Transaction Route
@app.route('/customer/<int:customer_id>/transaction/<tx_type>', methods=['GET', 'POST'])
def add_transaction(customer_id, tx_type):
    if 'user_id' not in session:
        flash('Please login first.', 'danger')
        return redirect(url_for('login'))

    if tx_type not in ['GAVE', 'GOT']:
        flash('Invalid transaction type!', 'danger')
        return redirect(url_for('customer_detail', customer_id=customer_id))

    user_id = session['user_id']
    conn = get_db_connection()
    customer = conn.execute('SELECT * FROM customers WHERE id = ? AND user_id = ?', 
                            (customer_id, user_id)).fetchone()

    if not customer:
        conn.close()
        flash('Customer not found!', 'danger')
        return redirect(url_for('dashboard'))

    if request.method == 'POST':
        amount_raw = request.form.get('amount', '').strip()
        note = request.form.get('note', '').strip()

        try:
            amount = float(amount_raw)
            if amount <= 0:
                raise ValueError
        except ValueError:
            flash('Please enter a valid amount greater than 0!', 'danger')
            return redirect(url_for('add_transaction', customer_id=customer_id, tx_type=tx_type))

        conn.execute('''
            INSERT INTO transactions (customer_id, user_id, amount, type, note)
            VALUES (?, ?, ?, ?, ?)
        ''', (customer_id, user_id, amount, tx_type, note))
        
        conn.commit()
        conn.close()

        action_word = "credit entry (You Gave)" if tx_type == 'GAVE' else "payment received (You Got)"
        flash(f'Successfully recorded ₹{amount:.2f} as {action_word}!', 'success')
        return redirect(url_for('customer_detail', customer_id=customer_id))

    conn.close()
    return render_template('add_transaction.html', customer=customer, tx_type=tx_type)

# New Bill Route
@app.route('/bills/new', methods=['GET', 'POST'])
def new_bill():
    if 'user_id' not in session:
        flash('Please login first.', 'danger')
        return redirect(url_for('login'))

    user_id = session['user_id']
    conn = get_db_connection()

    if request.method == 'POST':
        customer_id_raw = request.form.get('customer_id', '').strip()
        customer_name = request.form.get('customer_name', '').strip() or 'Walk-in Customer'
        customer_phone = request.form.get('customer_phone', '').strip()
        payment_mode = request.form.get('payment_mode', 'CASH')
        discount_raw = request.form.get('discount', '0').strip()

        item_names = request.form.getlist('item_name[]')
        prices = request.form.getlist('price[]')
        quantities = request.form.getlist('quantity[]')

        if not item_names or len(item_names) == 0:
            flash('Please add at least one item to the bill!', 'danger')
            return redirect(url_for('new_bill'))

        subtotal = 0.0
        parsed_items = []
        for i in range(len(item_names)):
            name = item_names[i].strip()
            if not name:
                continue
            try:
                p = float(prices[i])
                q = float(quantities[i])
                t = p * q
                subtotal += t
                parsed_items.append({'name': name, 'price': p, 'quantity': q, 'total': t})
            except (ValueError, IndexError):
                continue

        try:
            discount = float(discount_raw)
        except ValueError:
            discount = 0.0

        grand_total = max(0.0, subtotal - discount)
        bill_number = f"INV-{datetime.now().strftime('%Y%m%d%H%M%S')}"
        customer_id = int(customer_id_raw) if customer_id_raw else None

        cursor = conn.cursor()
        cursor.execute('''
            INSERT INTO bills (bill_number, user_id, customer_id, customer_name, customer_phone, subtotal, discount, grand_total, payment_mode)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        ''', (bill_number, user_id, customer_id, customer_name, customer_phone, subtotal, discount, grand_total, payment_mode))
        
        bill_id = cursor.lastrowid

        for it in parsed_items:
            cursor.execute('''
                INSERT INTO bill_items (bill_id, item_name, price, quantity, item_total)
                VALUES (?, ?, ?, ?, ?)
            ''', (bill_id, it['name'], it['price'], it['quantity'], it['total']))

            # Deduct stock automatically from inventory if item matches
            cursor.execute('''
                UPDATE products 
                SET stock = MAX(0, stock - ?) 
                WHERE user_id = ? AND LOWER(name) = LOWER(?)
            ''', (it['quantity'], user_id, it['name']))

        if payment_mode == 'UDHAAR' and customer_id:
            cursor.execute('''
                INSERT INTO transactions (customer_id, user_id, amount, type, note)
                VALUES (?, ?, ?, 'GAVE', ?)
            ''', (customer_id, user_id, grand_total, f"Bill #{bill_number} (Udhaar)"))

        conn.commit()
        conn.close()

        flash(f'Bill #{bill_number} generated successfully!', 'success')
        return redirect(url_for('view_bill', bill_id=bill_id))

    customers = conn.execute('SELECT id, name, phone FROM customers WHERE user_id = ? ORDER BY name ASC', (user_id,)).fetchall()
    conn.close()
    return render_template('new_bill.html', customers=customers)

# View Bill Route
@app.route('/bills/<int:bill_id>')
def view_bill(bill_id):
    if 'user_id' not in session:
        flash('Please login first.', 'danger')
        return redirect(url_for('login'))

    user_id = session['user_id']
    conn = get_db_connection()

    bill = conn.execute('SELECT * FROM bills WHERE id = ? AND user_id = ?', (bill_id, user_id)).fetchone()
    if not bill:
        conn.close()
        flash('Bill not found!', 'danger')
        return redirect(url_for('dashboard'))

    items = conn.execute('SELECT * FROM bill_items WHERE bill_id = ?', (bill_id,)).fetchall()
    conn.close()

    whatsapp_bill_url = ""
    if bill['customer_phone']:
        clean_phone = bill['customer_phone'].strip().replace(" ", "").replace("-", "")
        if len(clean_phone) == 10:
            clean_phone = "91" + clean_phone

        items_summary = "\n".join([f"• {it['item_name']} x{it['quantity']}: ₹{it['item_total']:.2f}" for it in items])
        message = (
            f"🧾 *बिल रसीद (Bill Receipt)*\n"
            f"दुकान: *{session.get('shop_name')}*\n"
            f"बिल नं: {bill['bill_number']}\n"
            f"ग्राहक: {bill['customer_name']}\n\n"
            f"*आइटम विवरण:*\n{items_summary}\n\n"
            f"*कुल राशि (Grand Total): ₹{bill['grand_total']:.2f}*\n"
            f"भुगतान: {bill['payment_mode']}\n\n"
            f"धन्यवाद! फिर पधारें! 🙏"
        )
        whatsapp_bill_url = f"https://wa.me/{clean_phone}?text={urllib.parse.quote(message)}"

    return render_template('bill_receipt.html', bill=bill, items=items, whatsapp_bill_url=whatsapp_bill_url)

# Inventory Dashboard Route
@app.route('/inventory')
def inventory():
    if 'user_id' not in session:
        flash('Please login first.', 'danger')
        return redirect(url_for('login'))

    user_id = session['user_id']
    conn = get_db_connection()

    products = conn.execute('''
        SELECT * FROM products WHERE user_id = ? ORDER BY name COLLATE NOCASE ASC
    ''', (user_id,)).fetchall()

    low_stock_count = 0
    total_stock_value = 0.0

    for p in products:
        if p['stock'] <= p['low_stock_limit']:
            low_stock_count += 1
        total_stock_value += (p['stock'] * p['price'])

    conn.close()

    return render_template('inventory.html', 
                           products=products, 
                           low_stock_count=low_stock_count, 
                           total_stock_value=total_stock_value)

# Add Product Route
@app.route('/inventory/new', methods=['GET', 'POST'])
def add_product():
    if 'user_id' not in session:
        flash('Please login first.', 'danger')
        return redirect(url_for('login'))

    if request.method == 'POST':
        name = request.form.get('name', '').strip()
        price_raw = request.form.get('price', '').strip()
        cost_price_raw = request.form.get('cost_price', '0').strip()
        stock_raw = request.form.get('stock', '0').strip()
        unit = request.form.get('unit', 'pcs')
        low_stock_raw = request.form.get('low_stock_limit', '5').strip()

        if not name or not price_raw:
            flash('Product name and selling price are required!', 'danger')
            return redirect(url_for('add_product'))

        try:
            price = float(price_raw)
            cost_price = float(cost_price_raw) if cost_price_raw else 0.0
            stock = int(stock_raw)
            low_stock_limit = int(low_stock_raw)
        except ValueError:
            flash('Please enter valid numerical values!', 'danger')
            return redirect(url_for('add_product'))

        conn = get_db_connection()
        conn.execute('''
            INSERT INTO products (user_id, name, price, cost_price, stock, low_stock_limit, unit)
            VALUES (?, ?, ?, ?, ?, ?, ?)
        ''', (session['user_id'], name, price, cost_price, stock, low_stock_limit, unit))
        conn.commit()
        conn.close()

        flash(f'Product "{name}" added to inventory!', 'success')
        return redirect(url_for('inventory'))

    return render_template('add_product.html')

# Quick Stock Adjust (+1 / -1) Route
@app.route('/inventory/<int:product_id>/quick_adjust', methods=['POST'])
def quick_adjust_stock(product_id):
    if 'user_id' not in session:
        return redirect(url_for('login'))

    change = int(request.form.get('change', '0'))
    conn = get_db_connection()
    conn.execute('''
        UPDATE products 
        SET stock = MAX(0, stock + ?) 
        WHERE id = ? AND user_id = ?
    ''', (change, product_id, session['user_id']))
    conn.commit()
    conn.close()

    return redirect(url_for('inventory'))

# Logout Route
@app.route('/logout')
def logout():
    session.clear()
    flash('You have been logged out safely.', 'success')
    return redirect(url_for('login'))

@app.route('/reports')
def reports():
    if 'user_id' not in session:
        flash('Please login first.', 'warning')
        return redirect('/login')

    user_id = session['user_id']
    conn = get_db_connection()
    today_str = datetime.now().strftime('%Y-%m-%d')

    # 1. Today's sales
    today_row = conn.execute('''
        SELECT COUNT(*) as count, COALESCE(SUM(grand_total), 0) as total
        FROM bills
        WHERE user_id = ? AND created_at LIKE ?
    ''', (user_id, f"{today_str}%")).fetchone()
    today_sales = float(today_row['total'])
    today_bills_count = int(today_row['count'])

    # 2. Total all-time sales
    total_row = conn.execute('''
        SELECT COUNT(*) as count, COALESCE(SUM(grand_total), 0) as total
        FROM bills
        WHERE user_id = ?
    ''', (user_id,)).fetchone()
    total_sales = float(total_row['total'])
    total_bills_count = int(total_row['count'])

    # 3. Payment mode breakdown (simple numbers for CASH, UPI, UDHAAR)
    payment_breakdown = {'CASH': 0.0, 'UPI': 0.0, 'UDHAAR': 0.0}
    pay_rows = conn.execute('''
        SELECT payment_mode, COALESCE(SUM(grand_total), 0) as total
        FROM bills
        WHERE user_id = ?
        GROUP BY payment_mode
    ''', (user_id,)).fetchall()

    for r in pay_rows:
        mode = (r['payment_mode'] or '').upper()
        if mode in payment_breakdown:
            payment_breakdown[mode] = float(r['total'])

    # 4. Top selling products
    top_items = conn.execute('''
        SELECT bi.item_name,
               SUM(bi.quantity) as total_qty,
               SUM(bi.item_total) as total_revenue
        FROM bill_items bi
        JOIN bills b ON bi.bill_id = b.id
        WHERE b.user_id = ?
        GROUP BY bi.item_name
        ORDER BY total_qty DESC
        LIMIT 5
    ''', (user_id,)).fetchall()

    # 5. Outstanding Udhaar list (Khata balances)
    customers = conn.execute('SELECT id, name, phone FROM customers WHERE user_id = ?', (user_id,)).fetchall()
    debtors = []
    total_pending_udhaar = 0.0

    for c in customers:
        tx_rows = conn.execute('SELECT type, amount FROM transactions WHERE customer_id = ?', (c['id'],)).fetchall()
        balance = 0.0
        for tx in tx_rows:
            if tx['type'] == 'GAVE':
                balance += tx['amount']
            elif tx['type'] == 'GOT':
                balance -= tx['amount']
        if balance > 0:
            debtors.append({
                'id': c['id'],
                'name': c['name'],
                'phone': c['phone'],
                'balance': float(balance)
            })
            total_pending_udhaar += float(balance)

    # Sort debtors with highest balance first
    debtors.sort(key=lambda x: x['balance'], reverse=True)
    top_debtors = debtors[:5]
    customers_with_udhaar = len(debtors)

    conn.close()

    return render_template('reports.html',
                           today_sales=today_sales,
                           today_bills_count=today_bills_count,
                           total_sales=total_sales,
                           total_bills_count=total_bills_count,
                           payment_breakdown=payment_breakdown,
                           top_items=top_items,
                           total_pending_udhaar=total_pending_udhaar,
                           top_debtors=top_debtors,
                           customers_with_udhaar=customers_with_udhaar)
# ==========================================
# EXPENSES & NET PROFIT TRACKER
# ==========================================

@app.route('/expenses')
def expenses():
    if 'user_id' not in session:
        flash('Please login first.', 'warning')
        return redirect('/login')

    user_id = session['user_id']
    conn = get_db_connection()
    today_str = datetime.now().strftime('%Y-%m-%d')
    month_prefix = datetime.now().strftime('%Y-%m')

    # 1. Today's expenses
    row_today_exp = conn.execute('''
        SELECT COALESCE(SUM(amount), 0) as total
        FROM expenses
        WHERE user_id = ? AND expense_date = ?
    ''', (user_id, today_str)).fetchone()
    today_expenses = float(row_today_exp['total'])

    # 2. This month's total expenses
    row_month_exp = conn.execute('''
        SELECT COALESCE(SUM(amount), 0) as total
        FROM expenses
        WHERE user_id = ? AND expense_date LIKE ?
    ''', (user_id, f"{month_prefix}%")).fetchone()
    monthly_expenses = float(row_month_exp['total'])

    # 3. Today's sales (to compute Net Profit)
    row_today_sales = conn.execute('''
        SELECT COALESCE(SUM(grand_total), 0) as total
        FROM bills
        WHERE user_id = ? AND created_at LIKE ?
    ''', (user_id, f"{today_str}%")).fetchone()
    today_sales = float(row_today_sales['total'])
    today_net_profit = today_sales - today_expenses

    # 4. List all expenses for this user (recent first)
    expense_rows = conn.execute('''
        SELECT id, category, amount, description, expense_date
        FROM expenses
        WHERE user_id = ?
        ORDER BY expense_date DESC, id DESC
        LIMIT 50
    ''', (user_id,)).fetchall()

    conn.close()

    return render_template('expenses.html',
                           today_expenses=today_expenses,
                           monthly_expenses=monthly_expenses,
                           today_sales=today_sales,
                           today_net_profit=today_net_profit,
                           expense_rows=expense_rows,
                           today_str=today_str)


@app.route('/expenses/add', methods=['POST'])
def add_expense():
    if 'user_id' not in session:
        flash('Please login first.', 'warning')
        return redirect('/login')

    user_id = session['user_id']
    category = request.form.get('category', 'OTHER')
    amount_raw = request.form.get('amount', '0')
    expense_date = request.form.get('expense_date') or datetime.now().strftime('%Y-%m-%d')
    description = request.form.get('description', '').strip()

    try:
        amount = float(amount_raw)
        if amount <= 0:
            flash('Amount must be greater than zero.', 'danger')
            return redirect('/expenses')
    except ValueError:
        flash('Invalid amount entered.', 'danger')
        return redirect('/expenses')

    conn = get_db_connection()
    conn.execute('''
        INSERT INTO expenses (user_id, category, amount, description, expense_date)
        VALUES (?, ?, ?, ?, ?)
    ''', (user_id, category, amount, description, expense_date))
    conn.commit()
    conn.close()

    flash('Expense recorded successfully!', 'success')
    return redirect('/expenses')


@app.route('/expenses/delete/<int:expense_id>', methods=['POST'])
def delete_expense(expense_id):
    if 'user_id' not in session:
        flash('Please login first.', 'warning')
        return redirect('/login')

    user_id = session['user_id']
    conn = get_db_connection()
    conn.execute('DELETE FROM expenses WHERE id = ? AND user_id = ?', (expense_id, user_id))
    conn.commit()
    conn.close()

    flash('Expense removed.', 'warning')
    return redirect('/expenses')

@app.route('/ai-assistant')
def ai_assistant():
    if not session.get('user_id'):
        flash('Please login to consult the AI Advisor.', 'warning')
        return redirect(url_for('login'))
    return render_template('ai_assistant.html')


import os
GROQ_API_KEY = os.environ.get("GROQ_API_KEY", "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")
 


@app.route('/ai-assistant/ask', methods=['POST'])
def ai_assistant_ask():
    if not session.get('user_id'):
        return jsonify({'answer': 'Session expired. Please login again.'}), 401

    user_id = session.get('user_id')
    data = request.get_json() or {}
    user_prompt = (data.get('question') or '').strip()

    if not user_prompt:
        return jsonify({'answer': 'Please ask a valid question.'})

    today_sales = 0.0
    today_exp = 0.0
    pending_udhaar = 0.0
    debtors_count = 0
    low_stock_summary = "All items adequately stocked"
    today_str = datetime.now().strftime('%Y-%m-%d')

    # Safe database extraction matching exact KarobaarX schema
    try:
        conn = get_db_connection()

        # 1. Today's sales from bills
        today_sales_row = conn.execute(
            "SELECT COALESCE(SUM(grand_total), 0) AS total FROM bills WHERE user_id = ? AND created_at LIKE ?",
            (user_id, f"{today_str}%")
        ).fetchone()
        if today_sales_row:
            today_sales = float(today_sales_row['total'])

        # 2. Today's expenses
        today_exp_row = conn.execute(
            "SELECT COALESCE(SUM(amount), 0) AS total FROM expenses WHERE user_id = ? AND expense_date = ?",
            (user_id, today_str)
        ).fetchone()
        if today_exp_row:
            today_exp = float(today_exp_row['total'])

        # 3. Pending Udhaar calculated from transactions ledger (GAVE - GOT)
        cust_rows = conn.execute("SELECT id, name FROM customers WHERE user_id = ?", (user_id,)).fetchall()
        for c in cust_rows:
            tx_rows = conn.execute("SELECT type, amount FROM transactions WHERE customer_id = ?", (c['id'],)).fetchall()
            c_bal = 0.0
            for tx in tx_rows:
                if tx['type'] == 'GAVE':
                    c_bal += tx['amount']
                elif tx['type'] == 'GOT':
                    c_bal -= tx['amount']
            if c_bal > 0:
                pending_udhaar += c_bal
                debtors_count += 1

        # 4. Low stock products (column is stock)
        low_stock_rows = conn.execute(
            "SELECT name, stock, unit FROM products WHERE user_id = ? AND stock <= 5 ORDER BY stock ASC LIMIT 5",
            (user_id,)
        ).fetchall()
        if low_stock_rows:
            low_stock_summary = ", ".join([f"{r['name']} ({r['stock']} {r['unit'] or 'pcs'})" for r in low_stock_rows])

        conn.close()
    except Exception as db_err:
        print("AI DB Context Notice:", db_err)

    # Context Prompt for Groq
    system_instruction = (
        "You are KarobaarX AI, an experienced, friendly business consultant for Indian small retail shopkeepers.\n"
        f"Today's shop live data ({today_str}):\n"
        f"- Today's Sales: Rs. {today_sales:,.2f}\n"
        f"- Today's Expenses: Rs. {today_exp:,.2f}\n"
        f"- Today's Net Profit: Rs. {today_sales - today_exp:,.2f}\n"
        f"- Total Market Udhaar Pending: Rs. {pending_udhaar:,.2f} across {debtors_count} customers\n"
        f"- Low Stock Products: {low_stock_summary}\n\n"
        "Guidelines:\n"
        "1. If the shopkeeper writes in Hindi or Hinglish, answer in warm, practical Hindi or Hinglish.\n"
        "2. If they write in English, answer in clear English.\n"
        "3. Provide realistic retail tips tailored to Indian markets.\n"
        "4. Use bullet points and bold numbers. Keep response under 100 words so it is easy to read on mobile."
    )

        # 3. Call Groq Cloud with active verified models
    client = Groq(api_key=GROQ_API_KEY)
    models_to_try = ["openai/gpt-oss-20b", "qwen/qwen3.8-27b"]
    ai_reply = None
    last_error = None

    for model_name in models_to_try:
        try:
            chat_completion = client.chat.completions.create(
                messages=[
                    {"role": "system", "content": system_instruction},
                    {"role": "user", "content": user_prompt}
                ],
                model=model_name,
                temperature=0.7,
                max_tokens=300
            )
            ai_reply = chat_completion.choices[0].message.content.strip()
            if ai_reply:
                break
        except Exception as err:
            last_error = err
            print(f"Tried {model_name}, error: {err}")
            continue

    if ai_reply:
        return jsonify({'answer': ai_reply})
    else:
        return jsonify({'answer': f"⚠️ AI Error: {str(last_error)}"})



if __name__ == '__main__':
    app.run(debug=True)
