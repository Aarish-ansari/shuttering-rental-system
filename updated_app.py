from flask import Flask, render_template, request, jsonify, session, redirect, url_for, send_file
import sqlite3
from datetime import datetime
import io

# ReportLab libraries for professional PDF generation
try:
    from reportlab.lib.pagesizes import A4
    from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle
    from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
    from reportlab.lib import colors
except ImportError:
    # Fallback indicator if reportlab isn't installed yet
    pass

app = Flask(__name__)
app.secret_key = 'ansari_shuttering_super_secret_key_2026'

def get_db_connection():
    conn = sqlite3.connect('database.db')
    conn.row_factory = sqlite3.Row
    return conn

def init_db():
    conn = get_db_connection()
    cursor = conn.cursor()
    
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS customers (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            phone TEXT NOT NULL,
            village TEXT,
            notes TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    ''')
    
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS issued_items (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            customer_id INTEGER,
            item_name TEXT NOT NULL,
            size TEXT,
            quantity INTEGER NOT NULL,
            returned_qty INTEGER DEFAULT 0,
            issue_date DATE NOT NULL,
            status TEXT DEFAULT 'Pending',
            FOREIGN KEY (customer_id) REFERENCES customers (id)
        )
    ''')
    
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS rates (
            item_name TEXT PRIMARY KEY,
            daily_rate REAL NOT NULL
        )
    ''')

    cursor.execute('''
        CREATE TABLE IF NOT EXISTS return_history (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            issued_item_id INTEGER,
            return_date DATE NOT NULL,
            returned_qty INTEGER NOT NULL,
            FOREIGN KEY (issued_item_id) REFERENCES issued_items (id)
        )
    ''')
    
    default_rates = [
        ('Balli', 2), ('Gatar', 5), ('Fantti', 15), ('Challi', 1),
        ('Badi Chadar', 10), ('Chotti Chadar', 8), ('Bamboo', 3),
        ('Dhurmatt', 15), ('Seedhi', 20), ('Sandhli', 5),
        ('Drum', 5), ('Farma (9x9)', 6), ('Farma (16x9)', 10),
        ('Other', 0)
    ]
    for item, rate in default_rates:
        cursor.execute('INSERT OR IGNORE INTO rates (item_name, daily_rate) VALUES (?, ?)', (item, rate))
    
    conn.commit()
    conn.close()

with app.app_context():
    init_db()

@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        username = request.form.get('username')
        password = request.form.get('password')
        if username == 'admin' and password == 'ansari123':
            session['admin_logged_in'] = True
            return redirect(url_for('index'))
        else:
            return render_template('login.html', error="Invalid Username or Password!")
    return render_template('login.html')

@app.route('/logout')
def logout():
    session.pop('admin_logged_in', None)
    return redirect(url_for('login'))

@app.route('/')
def index():
    if 'admin_logged_in' not in session: return redirect(url_for('login'))
    return render_template('index.html')

@app.route('/api/all_customers', methods=['GET'])
def get_all_customers():
    if 'admin_logged_in' not in session: return jsonify({"error": "Unauthorized"}), 401
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute('SELECT id, name, phone, village, notes FROM customers ORDER BY name ASC')
    customers = [dict(row) for row in cursor.fetchall()]
    conn.close()
    return jsonify(customers)

@app.route('/api/save_order', methods=['POST'])
def save_order():
    if 'admin_logged_in' not in session: return jsonify({"error": "Unauthorized"}), 401
    data = request.json
    conn = get_db_connection()
    cursor = conn.cursor()
    try:
        customer_id = data.get('customerId')
        if not customer_id:
            customer_name = data['customerName'].strip()
            customer_phone = data['customerPhone'].strip() if data['customerPhone'] else ''
            if customer_phone:
                cursor.execute('SELECT id FROM customers WHERE LOWER(TRIM(name)) = LOWER(?) AND TRIM(phone) = ?', (customer_name, customer_phone))
            else:
                cursor.execute('SELECT id FROM customers WHERE LOWER(TRIM(name)) = LOWER(?)', (customer_name,))
            existing_customer = cursor.fetchone()
            if existing_customer:
                customer_id = existing_customer['id']
            else:
                cursor.execute('INSERT INTO customers (name, phone, village, notes) VALUES (?, ?, ?, ?)', 
                               (customer_name, customer_phone, data['customerVillage'].strip(), data['customerNotes'].strip()))
                customer_id = cursor.lastrowid

        for item in data['items']:
            cursor.execute('INSERT INTO issued_items (customer_id, item_name, size, quantity, issue_date) VALUES (?, ?, ?, ?, ?)', 
                           (customer_id, item['name'], item['size'], item['qty'], data['issueDate']))
        conn.commit()
        return jsonify({"status": "success", "message": "Order successfully saved and linked to the account!"})
    except Exception as e:
        conn.rollback()
        return jsonify({"status": "error", "message": str(e)}), 500
    finally:
        conn.close()

@app.route('/api/active_customers', methods=['GET'])
def get_active_customers():
    if 'admin_logged_in' not in session: return jsonify({"error": "Unauthorized"}), 401
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute('''SELECT DISTINCT c.id, c.name, c.phone FROM customers c JOIN issued_items i ON c.id = i.customer_id''')
    customers = [dict(row) for row in cursor.fetchall()]
    conn.close()
    return jsonify(customers)

@app.route('/api/customer_items/<int:customer_id>', methods=['GET'])
def get_customer_items(customer_id):
    if 'admin_logged_in' not in session: return jsonify({"error": "Unauthorized"}), 401
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute('SELECT * FROM customers WHERE id = ?', (customer_id,))
    customer = dict(cursor.fetchone())
    cursor.execute('''SELECT id, item_name as name, size, quantity as total, returned_qty as alreadyReturned, issue_date
                      FROM issued_items WHERE customer_id = ?''', (customer_id,))
    items = []
    for row in cursor.fetchall():
        item = dict(row)
        item['pending'] = item['total'] - item['alreadyReturned']
        cursor.execute('SELECT id, return_date, returned_qty FROM return_history WHERE issued_item_id = ? ORDER BY return_date DESC', (item['id'],))
        item['history'] = [dict(h) for h in cursor.fetchall()]
        items.append(item)
    conn.close()
    return jsonify({"customer": customer, "items": items})

@app.route('/api/process_return', methods=['POST'])
def process_return():
    if 'admin_logged_in' not in session: return jsonify({"error": "Unauthorized"}), 401
    data = request.json
    return_date = data.get('return_date')
    conn = get_db_connection()
    cursor = conn.cursor()
    try:
        for item in data['items']:
            if item['return_qty'] > 0:
                cursor.execute('UPDATE issued_items SET returned_qty = returned_qty + ? WHERE id = ? AND customer_id = ?', 
                               (item['return_qty'], item['id'], data['customer_id']))
                cursor.execute('INSERT INTO return_history (issued_item_id, return_date, returned_qty) VALUES (?, ?, ?)', 
                               (item['id'], return_date, item['return_qty']))
        conn.commit()
        return jsonify({"status": "success", "message": "Return data updated successfully with history!"})
    except Exception as e:
        conn.rollback()
        return jsonify({"status": "error", "message": str(e)}), 500
    finally:
        conn.close()

@app.route('/api/undo_return/<int:history_id>', methods=['POST'])
def undo_return(history_id):
    if 'admin_logged_in' not in session: return jsonify({"error": "Unauthorized"}), 401
    conn = get_db_connection()
    cursor = conn.cursor()
    try:
        cursor.execute('SELECT issued_item_id, returned_qty FROM return_history WHERE id = ?', (history_id,))
        history = cursor.fetchone()
        if not history: return jsonify({"status": "error", "message": "Return record not found!"})
        cursor.execute('UPDATE issued_items SET returned_qty = returned_qty - ? WHERE id = ?', (history['returned_qty'], history['issued_item_id']))
        cursor.execute('DELETE FROM return_history WHERE id = ?', (history_id,))
        conn.commit()
        return jsonify({"status": "success", "message": "Return undone successfully!"})
    except Exception as e:
        conn.rollback()
        return jsonify({"status": "error", "message": str(e)}), 500
    finally:
        conn.close()

@app.route('/api/delete_issued_item/<int:item_id>', methods=['DELETE'])
def delete_issued_item(item_id):
    if 'admin_logged_in' not in session: return jsonify({"error": "Unauthorized"}), 401
    conn = get_db_connection()
    cursor = conn.cursor()
    try:
        cursor.execute('DELETE FROM return_history WHERE issued_item_id = ?', (item_id,))
        cursor.execute('DELETE FROM issued_items WHERE id = ?', (item_id,))
        conn.commit()
        return jsonify({"status": "success", "message": "Item completely deleted!"})
    except Exception as e:
        conn.rollback()
        return jsonify({"status": "error", "message": str(e)}), 500
    finally:
        conn.close()

@app.route('/api/rates', methods=['GET'])
def get_rates():
    if 'admin_logged_in' not in session: return jsonify({"error": "Unauthorized"}), 401
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute('SELECT item_name, daily_rate FROM rates')
    rates = {row['item_name']: row['daily_rate'] for row in cursor.fetchall()}
    conn.close()
    return jsonify(rates)

@app.route('/api/update_rates', methods=['POST'])
def update_rates():
    if 'admin_logged_in' not in session: return jsonify({"error": "Unauthorized"}), 401
    data = request.json
    conn = get_db_connection()
    cursor = conn.cursor()
    try:
        for item_name, daily_rate in data.items():
            cursor.execute('UPDATE rates SET daily_rate = ? WHERE item_name = ?', (daily_rate, item_name))
        conn.commit()
        return jsonify({"status": "success", "message": "Rates permanently saved in database!"})
    except Exception as e:
        conn.rollback()
        return jsonify({"status": "error", "message": str(e)}), 500
    finally:
        conn.close()

@app.route('/api/delete_customer/<int:customer_id>', methods=['DELETE'])
def delete_customer(customer_id):
    if 'admin_logged_in' not in session: return jsonify({"error": "Unauthorized"}), 401
    conn = get_db_connection()
    cursor = conn.cursor()
    try:
        cursor.execute('DELETE FROM return_history WHERE issued_item_id IN (SELECT id FROM issued_items WHERE customer_id = ?)', (customer_id,))
        cursor.execute('DELETE FROM issued_items WHERE customer_id = ?', (customer_id,))
        cursor.execute('DELETE FROM customers WHERE id = ?', (customer_id,))
        conn.commit()
        return jsonify({"status": "success", "message": "Account permanently closed!"})
    except Exception as e:
        conn.rollback()
        return jsonify({"status": "error", "message": str(e)}), 500
    finally:
        conn.close()

@app.route('/api/update_customer_phone', methods=['POST'])
def update_customer_phone():
    if 'admin_logged_in' not in session: return jsonify({"error": "Unauthorized"}), 401
    data = request.json
    customer_id = data.get('customer_id')
    new_phone = data.get('phone', '').strip()
    
    if not customer_id or not new_phone:
        return jsonify({"status": "error", "message": "Missing details"}), 400
        
    conn = get_db_connection()
    cursor = conn.cursor()
    try:
        cursor.execute('UPDATE customers SET phone = ? WHERE id = ?', (new_phone, customer_id))
        conn.commit()
        return jsonify({"status": "success", "message": "Phone number updated successfully in profile!"})
    except Exception as e:
        conn.rollback()
        return jsonify({"status": "error", "message": str(e)}), 500
    finally:
        conn.close()

# NAYA ROUTE: Pure ReportLab based PDF Generator for Invoice Downloading
@app.route('/api/download_bill_pdf/<int:customer_id>', methods=['GET'])
def download_bill_pdf(customer_id):
    if 'admin_logged_in' not in session: return redirect(url_for('login'))
    
    bill_date_str = request.args.get('bill_date')
    if not bill_date_str:
        bill_date_str = datetime.today().strftime('%Y-%m-%d')
    bill_date_obj = datetime.strptime(bill_date_str, '%Y-%m-%d')

    conn = get_db_connection()
    cursor = conn.cursor()
    
    # Fetch Customer Details
    cursor.execute('SELECT * FROM customers WHERE id = ?', (customer_id,))
    customer = cursor.fetchone()
    if not customer:
        conn.close()
        return "Customer not found", 404
        
    # Fetch Master Rates
    cursor.execute('SELECT item_name, daily_rate FROM rates')
    rates = {row['item_name']: row['daily_rate'] for row in cursor.fetchall()}
    
    # Fetch Issued Items
    cursor.execute('''SELECT id, item_name, size, quantity, returned_qty, issue_date FROM issued_items WHERE customer_id = ?''', (customer_id,))
    items_rows = cursor.fetchall()
    
    # Compile Data Matrix
    bill_entries = []
    grand_total = 0
    
    for item in items_rows:
        item_rate = rates.get(item['item_name'], 0)
        issue_date_obj = datetime.strptime(item['issue_date'], '%Y-%m-%d')
        
        # 1. Returned Line Entries calculation
        cursor.execute('SELECT return_date, returned_qty FROM return_history WHERE issued_item_id = ?', (item['id'],))
        history_rows = cursor.fetchall()
        for h in history_rows:
            ret_date_obj = datetime.strptime(h['return_date'], '%Y-%m-%d')
            days = max(1, (ret_date_obj - issue_date_obj).days)
            
            if item['item_name'] == "Fantti":
                amt = (h['returned_qty'] / 100.0) * days * item_rate
                rate_lbl = f"Rs.{item_rate}/100pcs"
            else:
                amt = h['returned_qty'] * days * item_rate
                rate_lbl = f"Rs.{item_rate}"
                
            grand_total += amt
            size_str = f" ({item['size']}ft)" if item['size'] and item['size'] != '-' else ""
            bill_entries.append([
                f"{item['item_name']}{size_str} [Returned]\n(Iss: {item['issue_date']} | Ret: {h['return_date']})",
                str(h['returned_qty']), f"{days} Days", rate_lbl, f"Rs.{amt:.2f}"
            ])
            
        # 2. Pending Line Entries calculation
        pending_qty = item['quantity'] - item['returned_qty']
        if pending_qty > 0:
            days = max(1, (bill_date_obj - issue_date_obj).days)
            if item['item_name'] == "Fantti":
                amt = (pending_qty / 100.0) * days * item_rate
                rate_lbl = f"Rs.{item_rate}/100pcs"
            else:
                amt = pending_qty * days * item_rate
                rate_lbl = f"Rs.{item_rate}"
                
            grand_total += amt
            size_str = f" ({item['size']}ft)" if item['size'] and item['size'] != '-' else ""
            bill_entries.append([
                f"{item['item_name']}{size_str} [Pending]\n(Iss: {item['issue_date']} | Till: {bill_date_str})",
                str(pending_qty), f"{days} Days", rate_lbl, f"Rs.{amt:.2f}"
            ])
            
    conn.close()

    # Generate PDF in memory buffer using ReportLab
    pdf_buffer = io.BytesIO()
    doc = SimpleDocTemplate(pdf_buffer, pagesize=A4, rightMargin=30, leftMargin=30, topMargin=30, bottomMargin=30)
    story = []
    
    styles = getSampleStyleSheet()
    title_style = ParagraphStyle('TitleStyle', parent=styles['Heading1'], alignment=1, fontSize=24, spaceAfter=5, textColor=colors.HexColor('#0f172a'))
    subtitle_style = ParagraphStyle('SubTitleStyle', parent=styles['Normal'], alignment=1, fontSize=11, spaceAfter=20, textColor=colors.HexColor('#475569'))
    meta_style = ParagraphStyle('MetaStyle', parent=styles['Normal'], fontSize=11, leading=16, textColor=colors.HexColor('#1e293b'))
    meta_right = ParagraphStyle('MetaRight', parent=meta_style, alignment=2)
    table_header_style = ParagraphStyle('TableHeader', parent=styles['Normal'], fontSize=11, fontName='Helvetica-Bold', textColor=colors.white)
    table_cell_style = ParagraphStyle('TableCell', parent=styles['Normal'], fontSize=10, leading=14, textColor=colors.HexColor('#334155'))
    total_style = ParagraphStyle('TotalStyle', parent=styles['Normal'], fontSize=14, fontName='Helvetica-Bold', alignment=2, textColor=colors.HexColor('#1e3a8a'))

    # Header section
    story.append(Paragraph("<b>ANSARI SHUTTERING HOUSE</b>", title_style))
    story.append(Paragraph("Construction Equipment Rentals | Mobile: 8394019830", subtitle_style))
    story.append(Spacer(1, 10))
    
    # Metadata blocks
    cust_formatted_name = " ".join([w.capitalize() for w in customer['name'].split(' ')])
    meta_data = [
        [Paragraph(f"<b>Customer Name:</b> {cust_formatted_name}<br/><b>Phone:</b> {customer['phone'] if customer['phone'] else 'N/A'}<br/><b>Village:</b> {customer['village'] if customer['village'] else 'N/A'}", meta_style),
         Paragraph(f"<b>Invoice Date:</b> {bill_date_str}<br/><b>Status:</b> Final Rent Invoice", meta_right)]
    ]
    meta_table = Table(meta_data, colWidths=[270, 270])
    meta_table.setStyle(TableStyle([('VALIGN', (0,0), (-1,-1), 'TOP'), ('PADDING', (0,0), (-1,-1), 0)]))
    story.append(meta_table)
    story.append(Spacer(1, 20))
    
    # Items Data Grid Table
    invoice_table_data = [[
        Paragraph("<b>Item Details</b>", table_header_style),
        Paragraph("<b>Qty</b>", table_header_style),
        Paragraph("<b>Days</b>", table_header_style),
        Paragraph("<b>Rate/Day</b>", table_header_style),
        Paragraph("<b>Amount</b>", table_header_style)
    ]]
    
    for row in bill_entries:
        invoice_table_data.append([
            Paragraph(row[0].replace('\n', '<br/>'), table_cell_style),
            Paragraph(row[1], table_cell_style),
            Paragraph(row[2], table_cell_style),
            Paragraph(row[3], table_cell_style),
            Paragraph(row[4], table_cell_style)
        ])
        
    item_table = Table(invoice_table_data, colWidths=[240, 50, 70, 90, 90])
    item_table.setStyle(TableStyle([
        ('BACKGROUND', (0,0), (-1,0), colors.HexColor('#1e3a8a')),
        ('ALIGN', (1,0), (-1,-1), 'CENTER'),
        ('VALIGN', (0,0), (-1,-1), 'MIDDLE'),
        ('BOTTOMPADDING', (0,0), (-1,0), 8),
        ('TOPPADDING', (0,0), (-1,0), 8),
        ('GRID', (0,0), (-1,-1), 0.5, colors.HexColor('#cbd5e1')),
        ('ROWBACKGROUNDS', (0,1), (-1,-1), [colors.white, colors.HexColor('#f8fafc')]),
        ('TOPPADDING', (0,1), (-1,-1), 8),
        ('BOTTOMPADDING', (0,1), (-1,-1), 8),
    ]))
    story.append(item_table)
    story.append(Spacer(1, 25))
    
    # Final Total Payable Block
    story.append(Paragraph(f"<b>Total Net Payable: Rs.{round(grand_total):,}.00</b>", total_style))
    story.append(Spacer(1, 30))
    
    # Thank you footer note
    footer_style = ParagraphStyle('Footer', parent=styles['Normal'], alignment=1, fontSize=10, fontName='Helvetica-Oblique', textColor=colors.HexColor('#64748b'))
    story.append(Paragraph("Thank you for doing business with Ansari Shuttering House!", footer_style))
    
    doc.build(story)
    pdf_buffer.seek(0)
    
    filename = f"Bill_{cust_formatted_name.replace(' ', '_')}_{bill_date_str}.pdf"
    return send_file(pdf_buffer, as_attachment=True, download_name=filename, mimetype='application/pdf')

if __name__ == '__main__':
    app.run(debug=True, port=5000)
