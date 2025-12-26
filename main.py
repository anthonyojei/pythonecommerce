from flask import Flask, render_template, request, redirect, url_for,session , flash,make_response,jsonify
from models import db, User, Product,Order, Rider, SiteSettings,Category
from werkzeug.utils import secure_filename
from werkzeug.security import generate_password_hash, check_password_hash
from sqlalchemy import func
import os
import csv
import io
from collections import defaultdict
from models import Order, Rider, db
from io import BytesIO
from xhtml2pdf import pisa
from flask import make_response
from models import Order
from flask_login import LoginManager, login_user, login_required, logout_user,current_user
from datetime import datetime, timedelta



app = Flask(__name__)

app.secret_key = 'your_secret_key_here' # Required for sessions

# Current exchange rate (example: 1 USD = 1500 NGN)
EXCHANGE_RATE = 1500

app.config['SQLALCHEMY_DATABASE_URI'] = 'sqlite:///store.db'
app.config['SECRET_KEY'] = 'your_secret_key'
db.init_app(app)

# Initialize database
with app.app_context():
    db.create_all()


login_manager = LoginManager()
login_manager.init_app(app)
login_manager.login_view = 'login' # Redirects here if not logged in


# Define the path
UPLOAD_FOLDER = os.path.join('static', 'uploads', 'products')
app.config['UPLOAD_FOLDER'] = UPLOAD_FOLDER


# Create the folder if it doesn't exist
if not os.path.exists(UPLOAD_FOLDER):
    os.makedirs(UPLOAD_FOLDER)
    print(f"Created directory: {UPLOAD_FOLDER}")

@login_manager.user_loader
def load_user(user_id):
    return User.query.get(int(user_id))

@app.route('/')
def index():
    # 1. CURRENCY LOGIC: Get from URL or Session
    selected_currency = request.args.get('currency')
    if selected_currency:
        session['currency'] = selected_currency
    
    currency = session.get('currency', 'NGN')
    EXCHANGE_RATE = 1500  # Ensure this is defined
    
    # 2. FILTERING LOGIC
    cat_filter = request.args.get('category')
    search_query = request.args.get('search')
    
    products_query = Product.query
    if cat_filter:
        products_query = products_query.filter_by(category=cat_filter)
    if search_query:
        products_query = products_query.filter(Product.name.contains(search_query))

    products = products_query.all()

    # 3. RELATED PRODUCTS LOGIC
    related_raw = []
    if cat_filter:
        related_raw = Product.query.filter_by(category=cat_filter).limit(3).all()

    # 4. CONVERSION HELPER FUNCTION
    def process_prices(products_list):
        processed = []
        for p in products_list:
            # Initialize the dictionary with base data
            item_data = { 
                'id': p.id,
                'name': p.name,
                'image_url': p.image_url if p.image_url else 'default.jpg',
                'stock': p.stock,
                'rating': p.rating or 5,
                'category': p.category
            }
            
            # Perform Currency Conversion
            if currency == 'USD':
                item_data['price'] = p.price / EXCHANGE_RATE
                item_data['promo_price'] = (p.promo_price / EXCHANGE_RATE) if p.promo_price else None
            else:
                item_data['price'] = p.price
                item_data['promo_price'] = p.promo_price
                
            processed.append(item_data)
        return processed

    # Apply the conversion
    final_products = process_prices(products)
    final_related = process_prices(related_raw)

    return render_template('index.html', 
                           products=final_products, 
                           related_items=final_related, 
                           currency=currency,
                           current_cat=cat_filter)


@app.route('/admin')
@login_required
def admin_dashboard():
    # --- 1. Security Barrier: If not an admin, kick them out ---
    if current_user.role != 'admin':
        flash('Access Denied: Administrators only.', category='danger')
        return redirect(url_for('index'))

    # --- 2. Setup and Time Tracking ---
    date_filter = request.args.get('filter', 'all')
    now = datetime.utcnow()
    
    # --- 3. Base query for delivered orders (Summary Analytics) ---
    query = Order.query.filter_by(status='Delivered')

    # Apply Time Filters to the analytics query (for top cards)
    if date_filter == 'today':
        start_date = now.replace(hour=0, minute=0, second=0, microsecond=0)
        query = query.filter(Order.delivered_at >= start_date)
    elif date_filter == 'week':
        start_date = now - timedelta(days=7)
        query = query.filter(Order.delivered_at >= start_date)
    elif date_filter == 'month':
        start_date = now - timedelta(days=30)
        query = query.filter(Order.delivered_at >= start_date)

    # Calculate filtered stats for Top Cards
    filtered_orders = query.all()
    total_revenue = sum(order.total_price for order in filtered_orders)
    completed_count = len(filtered_orders)

    # --- 4. Generate Data for the Dual Charts (Last 7 Days) ---
    chart_labels = []
    chart_revenue_data = []
    chart_order_count_data = []

    for i in range(6, -1, -1):
        day = (now - timedelta(days=i)).date()
        chart_labels.append(day.strftime('%b %d'))
        
        # Get Revenue for this specific day
        rev = db.session.query(func.sum(Order.total_price))\
            .filter(Order.status == 'Delivered')\
            .filter(func.date(Order.delivered_at) == day).scalar() or 0
        chart_revenue_data.append(float(rev))

        # Get Order Count for this specific day
        count = Order.query.filter(
            Order.status == 'Delivered', 
            func.date(Order.delivered_at) == day
        ).count()
        chart_order_count_data.append(count)

    # --- 5. Activity, Alerts, and Live Dispatch Logic ---
    recent_activity = Order.query.filter_by(status='Delivered')\
        .order_by(Order.delivered_at.desc())\
        .limit(5).all()

    low_stock_products = Product.query.filter(Product.stock <= 5).all()

    dispatched_orders = Order.query.filter_by(status='Shipped')\
        .order_by(Order.id.desc()).all()

    # --- 6. Inventory and Logistics Data ---
    user_count = User.query.count()
    vendors = User.query.filter_by(role='vendor').all()
    
    # These two power your Category sidebar and Inventory table
    products = Product.query.all() 
    categories = Category.query.all() 
    
    riders = Rider.query.all()
    pending_orders = Order.query.filter_by(status='Pending').all()

    # --- 7. Return all data to the template ---
    return render_template(
        'admin.html', 
        user_count=user_count, 
        vendors=vendors, 
        products=products,      # For Inventory Table
        categories=categories,  # For Category Sidebar
        total_revenue=total_revenue,
        completed_count=completed_count,
        riders=riders,
        pending_orders=pending_orders,
        dispatched_orders=dispatched_orders, 
        active_filter=date_filter,
        chart_labels=chart_labels,
        chart_revenue_data=chart_revenue_data,
        chart_order_count_data=chart_order_count_data,
        recent_activity=recent_activity,
        low_stock_products=low_stock_products,
        now=now 
    )

# Function to remove vendor
@app.route('/remove_vendor/<int:id>')
def remove_vendor(id):
    vendor = User.query.get(id)
    db.session.delete(vendor)
    db.session.commit()
    return redirect(url_for('admin_dashboard'))


# Configuration for file uploads
UPLOAD_FOLDER = 'static/uploads/products'
app.config['UPLOAD_FOLDER'] = UPLOAD_FOLDER
# Ensure the folder exists
os.makedirs(UPLOAD_FOLDER, exist_ok=True)




@app.route('/admin/add_product', methods=['GET', 'POST'])
def add_product():
    if request.method == 'POST':
        try:
            # 1. Get Data from Form
            name = request.form.get('name')
            price_raw = request.form.get('price')
            stock_raw = request.form.get('stock', 0)
            rating_value = int(request.form.get('rating', 5))
            
            # Get category_id (priority) or fallback to 'category'
            category_id = request.form.get('category_id') or request.form.get('category')

            # Basic Validation
            if not name or not price_raw:
                flash('Name and Price are required!', 'danger')
                return redirect(url_for('add_product'))

            price = float(price_raw)
            stock = int(stock_raw)

            # 2. Handle the Image File Upload
            file = request.files.get('image')
            filename = None
            
            if file and file.filename != '':
                filename = secure_filename(file.filename)
                upload_path = app.config.get('UPLOAD_FOLDER', 'static/uploads/products')
                
                if not os.path.exists(upload_path):
                    os.makedirs(upload_path)
                
                file_path = os.path.join(upload_path, filename)
                file.save(file_path)

            # 3. Save Everything to Database
            # We use the integer ID for the ForeignKey 'category_id'
            new_product = Product(
                name=name,
                price=price,
                stock=stock,
                category_id=int(category_id) if category_id and str(category_id).isdigit() else None, 
                rating=rating_value,
                image_url=filename # Note: ensure this matches your model field name
            )
            
            db.session.add(new_product)
            db.session.commit()
            
            flash(f'Success! Product "{name}" has been added.', 'success')
            return redirect(url_for('admin_dashboard'))
            
        except Exception as e:
            db.session.rollback() 
            flash(f'Error: Could not add product. {str(e)}', 'danger')
            return redirect(url_for('admin_dashboard'))

    # GET request: Show the form with categories for the dropdown
    categories = Category.query.all() 
    return render_template('add_product.html', categories=categories)

@app.route('/admin/edit_product/<int:product_id>', methods=['GET', 'POST'])
def edit_product(product_id):
    # Use product_id to fetch the existing product
    product = Product.query.get_or_404(product_id)
    
    if request.method == 'POST':
        try:
            # 1. Update Text and Numeric Fields
            product.name = request.form.get('name')
            product.price = float(request.form.get('price'))
            product.stock = int(request.form.get('stock', 0))
            
            # Updating Category and Rating
            product.category = request.form.get('category', 'General')
            product.rating = int(request.form.get('rating', 5))
            
            # 2. Handle Image Update
            file = request.files.get('image')
            if file and file.filename != '':
                # Delete old file logic could go here if you want to save space
                filename = secure_filename(file.filename)
                file_path = os.path.join(app.config['UPLOAD_FOLDER'], filename)
                file.save(file_path)
                product.image_file = filename
            
            # 3. Commit Changes to Database
            db.session.commit()
            flash(f'Product "{product.name}" updated successfully!', 'success')
            return redirect(url_for('admin_dashboard'))
            
        except Exception as e:
            # Rollback in case of database or file system errors
            db.session.rollback()
            flash(f'Error updating product: {str(e)}', 'danger')
            return redirect(url_for('admin_dashboard'))

    # If GET request, show the edit form with current data
    return render_template('edit_product.html', product=product)



@app.route('/buy/<int:id>')
def buy_now(id):
    # 1. Look up the product in the database
    product = Product.query.get_or_404(id)
    
    # 2. ADD THIS LINE HERE:
    # This grabs 'method' from the URL (e.g., /buy/1?method=cod)
    payment_method = request.args.get('method', 'paid') 
    
    # 3. Pass the payment_method into the template
    rendered_html = render_template(
        'invoice.html', 
        product=product, 
        payment_method=payment_method  # This sends the info to your HTML
    )
    
    # ... rest of your PDF generation code ...
    pdf_out = BytesIO()
    pisa.CreatePDF(BytesIO(rendered_html.encode("utf-8")), dest=pdf_out)
    
    response = make_response(pdf_out.getvalue())
    response.headers['Content-Type'] = 'application/pdf'
    response.headers['Content-Disposition'] = f'attachment; filename=invoice_{product.id}.pdf'
    
    return response


@app.route('/add_to_cart/<int:id>')
def add_to_cart(id):
    if 'cart' not in session:
        session['cart'] = {} # Changed from [] to {}
    
    cart = session['cart']
    id_str = str(id) # Dictionary keys must be strings in sessions
    
    if id_str in cart:
        cart[id_str] += 1
    else:
        cart[id_str] = 1
        
    session['cart'] = cart
    session.modified = True
    flash('Item added to cart!', 'success')
    return redirect(url_for('index'))



@app.route('/cart')
def view_cart():
    # 1. Check if cart exists
    if 'cart' not in session or not session['cart']:
        return render_template('cart.html', products=[], total=0)

    cart = session['cart']
    
    # 2. Fetch products from Database
    product_ids = [int(i) for i in cart.keys()]
    db_products = Product.query.filter(Product.id.in_(product_ids)).all()
    
    products_with_qty = []
    total = 0
    
    # 3. Calculate subtotal for each item and sum them up
    for p in db_products:
        qty = cart[str(p.id)]
        price = p.promo_price if p.promo_price else p.price
        subtotal = price * qty
        total += subtotal
        
        # Attach temporary attributes for the template
        p.quantity = qty
        p.subtotal = subtotal
        products_with_qty.append(p)

    # --- START VOUCHER LOGIC ---
    initial_total = total
    discount_amount = 0
    
    # 4. Apply discount if it exists in the session
    if 'discount' in session:
        discount_amount = initial_total * session['discount']
        total = initial_total - discount_amount
    # --- END VOUCHER LOGIC ---

    # 5. Send everything to the template
    return render_template('cart.html', 
                           products=products_with_qty, 
                           total=total, 
                           discount_amount=discount_amount,
                           initial_total=initial_total)



@app.route('/remove_from_cart/<int:id>')
def remove_from_cart(id):
    if 'cart' in session:
        cart = session['cart']
        if id in cart:
            cart.remove(id) # Removes the first occurrence of this ID
            session['cart'] = cart
            session.modified = True # Tells Flask the session has changed
    return redirect(url_for('view_cart'))


@app.route('/checkout', methods=['GET', 'POST'])
def checkout():
    # 1. Validation: Redirect if cart is empty
    if 'cart' not in session or not session['cart']:
        return redirect(url_for('index'))

    # 2. Calculation Setup
    cart = session['cart']
    product_ids = [int(i) for i in cart.keys()]
    db_products = Product.query.filter(Product.id.in_(product_ids)).all()
    
    products_with_qty = [] 
    total = 0
    
    for p in db_products:
        qty = cart[str(p.id)]
        # Get the correct price (promo or regular)
        price = p.promo_price if p.promo_price else p.price
        total += price * qty
        
        # We attach these so the HTML can see them easily
        p.quantity = qty
        p.current_price = price  # Use this in HTML for the item price
        products_with_qty.append(p)

    # 3. Apply Voucher Discount
    discount_amount = 0
    if 'discount' in session:
        discount_amount = total * session['discount']
        total = total - discount_amount

    # 4. Handle Form Submission (POST)
    if request.method == 'POST':
        name = request.form.get('name')
        phone = request.form.get('phone')
        address = request.form.get('address')
        
        items_list = ", ".join([f"{p.quantity}x {p.name}" for p in products_with_qty])

        new_order = Order(
            full_name=name,
            phone=phone,
            address=address,
            total_price=total,
            items=items_list
        )

        try:
            db.session.add(new_order)
            db.session.commit()
            session.pop('cart', None)
            session.pop('discount', None)
            
            flash('Order placed successfully!', 'success')
            return redirect(url_for('index'))
        except Exception as e:
            db.session.rollback()
            print(f"Error: {e}")
            return "There was an issue saving your order."

    # 5. Handle Page Load (GET)
    # NOTICE: We pass 'products_with_qty' instead of 'cart'
    return render_template('checkout.html', 
                           total=total, 
                           discount_amount=discount_amount, 
                           cart_items=products_with_qty, 
                           currency="$")

@app.route('/clear_cart')
def clear_cart():
    # Remove the 'cart' key from the session if it exists
    session.pop('cart', None)
    
    # Add a flash message to confirm the action
    flash('Your cart has been cleared.', 'warning')
    
    return redirect(url_for('view_cart'))


@app.route('/update_quantity/<int:id>/<string:action>')
def update_quantity(id, action):
    if 'cart' in session:
        cart = session['cart']
        id_str = str(id)
        
        if id_str in cart:
            if action == 'increment':
                cart[id_str] += 1
            elif action == 'decrement':
                cart[id_str] -= 1
                # If quantity reaches 0, remove the item
                if cart[id_str] <= 0:
                    cart.pop(id_str)
            
            session['cart'] = cart
            session.modified = True
            
    return redirect(url_for('view_cart'))


@app.context_processor
def inject_cart_count():
    total_qty = 0
    if 'cart' in session:
        # Sum up all the values (quantities) in the dictionary
        total_qty = sum(session['cart'].values())
    return dict(cart_count=total_qty)


@app.route('/apply_voucher', methods=['POST'])
def apply_voucher():
    code = request.form.get('voucher_code').strip().upper()
    if code == 'SAVE10':
        session['discount'] = 0.10  # 10% discount
        flash('Voucher applied! You saved 10%.', 'success')
    else:
        session.pop('discount', None)
        flash('Invalid voucher code.', 'danger')
    return redirect(url_for('view_cart'))

# @app.route('/admin/orders')
# def admin_orders():
#     # Fetch all orders from the database, sorted by date (newest first)
#     all_orders = Order.query.order_by(Order.date_ordered.desc()).all()
#     return render_template('admin_orders.html', orders=all_orders)

@app.route('/admin/order/update/<int:id>/<string:new_status>')
@login_required
def update_order_status(id, new_status):
    order = Order.query.get_or_404(id)
    order.status = new_status
    db.session.commit()
    
    # This triggers the green alert
    flash(f'Order #{id} status updated to {new_status}!', 'success')
    return redirect(url_for('admin_orders'))



@app.route('/admin/orders')
@login_required
def admin_orders():
    # 1. Get parameters from URL
    page = request.args.get('page', 1, type=int)
    search_query = request.args.get('q', '')
    status_filter = request.args.get('status', '') 

    # 2. Start with a base query
    query = Order.query

    # 3. Add search filter if text exists
    if search_query:
        query = query.filter(
            (Order.full_name.contains(search_query)) | 
            (Order.phone.contains(search_query)) | 
            (Order.address.contains(search_query))
        )

    # 4. Add status filter if a specific status is selected
    if status_filter:
        query = query.filter(Order.status == status_filter)

    # 5. Get ALL filtered orders for Statistics (Charts/Revenue/Top Customers)
    all_filtered_orders = query.order_by(Order.date_ordered.desc()).all()

    # 6. Create Pagination for the Table (10 items per page)
    pagination = query.order_by(Order.date_ordered.desc()).paginate(page=page, per_page=10)
    orders = pagination.items 

    # 7. Calculate stats based on ALL filtered results
    total_revenue = sum(order.total_price for order in all_filtered_orders)
    total_count = len(all_filtered_orders)
    
    status_counts = {
        'Pending': sum(1 for o in all_filtered_orders if o.status == 'Pending'),
        'Shipped': sum(1 for o in all_filtered_orders if o.status == 'Shipped'),
        'Delivered': sum(1 for o in all_filtered_orders if o.status == 'Delivered')
    }

    # 8. Calculate Top 5 Customers
    customer_stats = defaultdict(lambda: {'total': 0.0, 'count': 0})
    for o in all_filtered_orders:
        customer_stats[o.full_name]['total'] += float(o.total_price)
        customer_stats[o.full_name]['count'] += 1

    top_customers = sorted(customer_stats.items(), key=lambda x: x[1]['total'], reverse=True)[:5]

    # 9. Calculate Last 7 Days Sales Trend
    today = datetime.now().date()
    dates = [(today - timedelta(days=i)).strftime('%Y-%m-%d') for i in range(6, -1, -1)]
    daily_revenue = []

    for date_str in dates:
        day_total = sum(o.total_price for o in Order.query.all() 
                        if o.date_ordered.strftime('%Y-%m-%d') == date_str)
        daily_revenue.append(float(day_total))

    # 10. Render everything
    return render_template('admin_orders.html', 
                           pagination=pagination,
                           orders=orders, 
                           total_revenue=total_revenue, 
                           total_count=total_count,
                           chart_labels=dates, 
                           chart_data=daily_revenue,
                           status_labels=list(status_counts.keys()),
                           status_data=list(status_counts.values()),
                           top_customers=top_customers,
                           search_query=search_query,
                           status_filter=status_filter,
                           currency="$")

@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        username = request.form.get('username')
        password = request.form.get('password')
        
        # Look up the user by username
        user = User.query.filter_by(username=username).first()
        
        # Check if user exists and password matches
        # Note: If you switch to hashed passwords later, use check_password_hash(user.password, password)
        if user and  check_password_hash (user.password, password) : 
            login_user(user)
            
            # --- Role-Based Redirection ---
            if user.role == 'admin':
                flash('Logged in as Administrator', 'success')
                return redirect(url_for('admin_dashboard'))
            
            elif user.role == 'rider':
                flash('Logged in as Rider', 'success')
                return redirect(url_for('rider_dashboard'))
            
            else:
                # Default for regular customers
                return redirect(url_for('index'))
        else:
            flash('Invalid username or password', 'danger')
            
    return render_template('login.html')

@app.route('/logout')
def logout():
    logout_user()
    flash('You have been logged out.', 'info')
    return redirect(url_for('login'))

@app.route('/admin/export/csv')
@login_required
def export_orders_csv():
    # 1. Get the current search term to export the correct data
    search_query = request.args.get('q', '')
    
    if search_query:
        orders = Order.query.filter(
            (Order.full_name.contains(search_query)) | 
            (Order.phone.contains(search_query)) | 
            (Order.address.contains(search_query))
        ).all()
    else:
        orders = Order.query.all()

    # 2. Create the CSV data in memory
    output = io.StringIO()
    writer = csv.writer(output)
    
    # Add Header Row
    writer.writerow(['Order ID', 'Date', 'Customer Name', 'Phone', 'Address', 'Items', 'Total Price', 'Status'])
    
    # Add Order Rows
    for o in orders:
        writer.writerow([o.id, o.date_ordered.strftime('%Y-%m-%d'), o.full_name, o.phone, o.address, o.items, o.total_price, o.status])

    # 3. Create the response
    response = make_response(output.getvalue())
    response.headers["Content-Disposition"] = f"attachment; filename=orders_export.csv"
    response.headers["Content-type"] = "text/csv"
    
    return response

@app.route('/admin/order/delete/<int:id>')
@login_required
def delete_order(id):
    order = Order.query.get_or_404(id)
    db.session.delete(order)
    db.session.commit()
    # This triggers the red alert (using 'danger' category)
    flash(f'Order #{id} has been permanently deleted.', 'danger')
    return redirect(url_for('admin_orders'))


@app.route('/admin/orders/bulk-update', methods=['POST'])
def bulk_update_orders():
    # 1. Capture the list of IDs and the specific button clicked ('action')
    order_ids = request.form.getlist('order_ids')
    action = request.form.get('action') # Values: 'update' or 'delete'
    
    # 2. Guard Clause: Ensure at least one order was selected
    if not order_ids:
        flash("No orders selected! Please check the boxes for the orders you want to manage.", "warning")
        return redirect(url_for('admin_orders'))

    try:
        if action == 'delete':
            # Perform Bulk Delete (High performance)
            Order.query.filter(Order.id.in_(order_ids)).delete(synchronize_session=False)
            db.session.commit()
            flash(f"Successfully deleted {len(order_ids)} orders.", "success")
            
        elif action == 'update':
            new_status = request.form.get('bulk_status')
            
            # Ensure a status was actually chosen from the dropdown
            if not new_status:
                flash("Please select a new status from the dropdown before applying.", "warning")
                return redirect(url_for('admin_orders'))
                
            # Perform Bulk Update (High performance)
            Order.query.filter(Order.id.in_(order_ids)).update(
                {Order.status: new_status}, 
                synchronize_session=False
            )
            db.session.commit()
            flash(f"Successfully updated {len(order_ids)} orders to '{new_status}'.", "success")

    except Exception as e:
        # If any DB error occurs, undo changes to prevent data corruption
        db.session.rollback()
        flash(f"Database Error: {str(e)}", "danger")

    return redirect(url_for('admin_orders'))



@app.route('/admin/assign-rider/<int:order_id>', methods=['POST'])
def assign_rider(order_id):
    # 1. Get the Order (or 404 if it doesn't exist)
    order = Order.query.get_or_404(order_id)
    rider_id = request.form.get('rider_id')
    
    # 2. Safety Check: Ensure a rider was actually selected in the dropdown
    if not rider_id:
        flash("Please select a rider first!", "warning")
        return redirect(url_for('admin_orders'))

    # 3. Link Rider and Update Order Status
    order.rider_id = rider_id
    order.status = 'Shipped' # Or 'Dispatched' based on your preference
    order.dispatched_at = datetime.now() # Record exact time of departure
    
    # 4. Update Rider Status to prevent double-assignment
    rider = Rider.query.get(rider_id)
    if rider:
        rider.status = 'On Delivery'
        db.session.commit()
        flash(f"Order #{order_id} assigned to {rider.name}!", "success")
    else:
        db.session.rollback()
        flash("Rider not found!", "danger")

    return redirect(url_for('admin_orders'))


@app.route('/admin/mark-delivered/<int:order_id>')
def mark_delivered(order_id):
    # Fetch the order or return 404 if not found
    order = Order.query.get_or_404(order_id)
    
    # 1. Update Order Status and Timestamp
    order.status = 'Delivered'
    order.delivered_at = datetime.now()
    
    # 2. Set rider back to Available so they can take new orders
    if order.rider:
        order.rider.status = 'Available'
        
    # 3. Save changes and notify the admin
    db.session.commit()
    flash(f"Order #{order_id} marked as successfully delivered!", "success")
    
    return redirect(url_for('admin_orders'))


@app.route('/admin/riders')
def rider_management():
    # Fetch all riders from the database
    all_riders = Rider.query.all()
    
    # We can calculate performance metrics here or in the template
    # For a more advanced setup, you could calculate average delivery time too
    return render_template('admin_riders.html', riders=all_riders)


@app.route('/admin/add-rider', methods=['POST'])
def add_rider():
    # 1. Capture data from the HTML Modal form fields
    name = request.form.get('name')
    phone = request.form.get('phone')
    vehicle_no = request.form.get('vehicle_no')

    # 2. Validate that no fields are empty
    if name and phone and vehicle_no:
        # Create the new Rider object
        new_rider = Rider(
            name=name,
            phone=phone,
            vehicle_no=vehicle_no,
            status='Available'  # New riders start as Available by default
        )
        
        # 3. Save to database
        db.session.add(new_rider)
        db.session.commit()
        
        flash(f"Rider {name} added successfully!", "success")
    else:
        # Error handling if form is incomplete
        flash("All fields (Name, Phone, and Vehicle No) are required!", "danger")
        
    # 4. Redirect back to the admin orders/dashboard page
    return redirect(url_for('admin_orders'))


@app.route('/admin/delete-rider/<int:rider_id>')
def delete_rider(rider_id):
    rider = Rider.query.get_or_404(rider_id)
    
    # Safety Check: Prevent deleting riders with active deliveries
    if rider.status != 'Available':
        flash(f"Cannot delete {rider.name} while they are {rider.status}!", "danger")
    else:
        db.session.delete(rider)
        db.session.commit()
        flash(f"Rider {rider.name} has been removed.", "success")
        
    return redirect(url_for('admin_orders'))


@app.route('/admin/edit-rider/<int:rider_id>', methods=['POST'])
def edit_rider(rider_id):
    rider = Rider.query.get_or_404(rider_id)
    
    # Update the attributes with the new form data
    rider.name = request.form.get('name')
    rider.phone = request.form.get('phone')
    rider.vehicle_no = request.form.get('vehicle_no')

    try:
        db.session.commit()
        flash(f"Updated details for {rider.name} successfully!", "success")
    except:
        db.session.rollback()
        flash("An error occurred while updating.", "danger")
        
    return redirect(url_for('admin_orders'))


@app.route('/admin/complete-order/<int:order_id>', methods=['POST'])
def complete_order(order_id):
    # Fetch the order or return 404 if not found
    order = Order.query.get_or_404(order_id)
    
    # 1. Logic for the Rider
    if order.rider:
        # Make the rider available to take new orders immediately
        order.rider.status = 'Available'
    
    # 2. Logic for the Order
    if order.status == 'Shipped':
        order.status = 'Delivered'
        # Record the exact moment of delivery for your revenue charts
        order.delivered_at = datetime.utcnow()
        
        db.session.commit()
        flash(f"Order #{order_id} marked as delivered! Rider is now available.", "success")
    else:
        flash(f"Order #{order_id} is not in a shippable state.", "warning")
    
    # Redirect back to the dashboard to see the updated stats
    return redirect(url_for('admin_dashboard'))



# Define where images will be stored
UPLOAD_FOLDER = 'static/uploads/products'
ALLOWED_EXTENSIONS = {'png', 'jpg', 'jpeg', 'gif'}

# Ensure the directory exists
os.makedirs(UPLOAD_FOLDER, exist_ok=True)

def allowed_file(filename):
    return '.' in filename and filename.rsplit('.', 1)[1].lower() in ALLOWED_EXTENSIONS






# 1. THE BULK DELETE ROUTE (Optimized for performance)
@app.route('/bulk_delete_products', methods=['POST'])
def bulk_delete_products():
    # 1. Get the list of IDs from the JavaScript fetch request
    data = request.get_json()
    product_ids = data.get('ids', [])

    # 2. Safety check: make sure the list isn't empty
    if not product_ids:
        return jsonify({"success": False, "message": "No products selected"}), 400

    try:
        # 3. Optimized: Delete all matching IDs in one single SQL command
        # This is much faster than a loop for large inventories
        Product.query.filter(Product.id.in_(product_ids)).delete(synchronize_session=False)
        
        # 4. Save changes to the database
        db.session.commit()
        
        return jsonify({
            "success": True, 
            "message": f"Successfully deleted {len(product_ids)} products."
        })

    except Exception as e:
        # 5. If something goes wrong, undo the attempt to prevent database corruption
        db.session.rollback()
        return jsonify({"success": False, "message": str(e)}), 500
        



@app.route('/bulk_update_stock', methods=['POST'])
def bulk_update_stock():
    data = request.get_json()
    product_ids = data.get('ids', [])
    new_stock = data.get('new_stock')

    # 1. Validation: Ensure products are selected
    if not product_ids:
        return jsonify({"success": False, "message": "No products selected"}), 400
    
    # 2. Validation: Ensure stock value is provided and not just whitespace
    if new_stock is None or str(new_stock).strip() == "":
        return jsonify({"success": False, "message": "Stock value is required"}), 400

    try:
        # 3. Convert to integer
        stock_value = int(new_stock)
        
        # 4. Batch update for high performance
        # This updates all selected IDs in one single SQL command
        Product.query.filter(Product.id.in_(product_ids)).update(
            {Product.stock: stock_value}, 
            synchronize_session=False
        )
        
        db.session.commit()
        return jsonify({
            "success": True, 
            "message": f"Stock updated to {stock_value} for {len(product_ids)} items."
        })

    except ValueError:
        return jsonify({"success": False, "message": "Invalid stock number. Please enter a digit."}), 400
    except Exception as e:
        db.session.rollback()
        return jsonify({"success": False, "message": str(e)}), 500


@app.route('/admin/settings', methods=['GET', 'POST'])
def update_settings():
    settings = SiteSettings.get_settings()
    
    if request.method == 'POST':
        file = request.files.get('logo')
        site_name = request.form.get('site_name')
        
        if site_name:
            settings.site_name = site_name

        if file and file.filename != '':
            # 1. Save the new file
            filename = secure_filename(file.filename)
            file.save(os.path.join(app.config['UPLOAD_FOLDER'], filename))
            
            # 2. Update database
            settings.logo_file = filename
            
        db.session.commit()
        flash('Site settings updated!', 'success')
        return redirect(url_for('admin_dashboard'))

    return render_template('admin_settings.html', settings=settings)


@app.context_processor
def inject_settings():
    # This makes 'site_settings' available in every HTML file automatically
    return dict(site_settings=SiteSettings.get_settings())



@app.context_processor
def inject_global_data():
    # 1. Get Site Settings (Logo, Site Name, etc.)
    settings = SiteSettings.query.first()
    
    # 2. Calculate Cart Count from Session
    cart = session.get('cart', {})
    # Sum up the quantities of all items in the cart
    total_items = sum(cart.values()) if isinstance(cart, dict) else 0
    
    # These keys will now be available in EVERY .html file automatically
    return dict(
        site_settings=settings,
        cart_count=total_items
    )







@app.route('/api/revenue-data')
def revenue_data():
    # 1. Setup Timeframes
    today = datetime.utcnow().date()
    seven_days_ago = today - timedelta(days=6) 

    # 2. Query for the Chart (Last 7 Days Revenue Trend)
    stats = db.session.query(
        func.date(Order.date_ordered).label('day'),
        func.sum(Order.total_price).label('total')
    ).filter(
        Order.status == 'Delivered',
        Order.date_ordered >= seven_days_ago
    ).group_by(func.date(Order.date_ordered))\
     .order_by(func.date(Order.date_ordered)).all()

    # 3. Query for "Today's Deliveries" Count (The blue card)
    today_count = Order.query.filter(
        Order.status == 'Delivered',
        func.date(Order.date_ordered) == today
    ).count()

    # 4. Fetch 5 most recent delivered orders for the table
    recent_orders_query = Order.query.filter_by(status='Delivered')\
        .order_by(Order.date_ordered.desc())\
        .limit(5).all()

    recent_orders_list = []
    for o in recent_orders_query:
        recent_orders_list.append({
            "id": o.id,
            "customer": o.full_name, 
            "amount": float(o.total_price),
            "time": o.date_ordered.strftime('%H:%M')
        })

    # 5. Query for Rider Leaderboard (Top 5 Riders by delivery count)
    # We join Rider and Order tables to see who is performing best
    leaderboard_stats = db.session.query(
        Rider.name,
        func.count(Order.id).label('delivery_count'),
        func.sum(Order.total_price).label('total_value')
    ).join(Order, Rider.id == Order.rider_id)\
     .filter(Order.status == 'Delivered')\
     .group_by(Rider.id)\
     .order_by(func.count(Order.id).desc())\
     .limit(5).all()

    leaderboard = []
    for stat in leaderboard_stats:
        leaderboard.append({
            "name": stat.name,
            "count": stat.delivery_count,
            "revenue": float(stat.total_value)
        })

    # 6. Format data for Chart.js (Ensures 0s for days with no sales)
    results_dict = {s.day.strftime('%a'): float(s.total) for s in stats}
    
    labels = []
    values = []
    for i in range(7):
        day_name = (seven_days_ago + timedelta(days=i)).strftime('%a')
        labels.append(day_name)
        values.append(results_dict.get(day_name, 0.0))

    # 7. Final Response
    return {
        "labels": labels,
        "values": values,
        "today_count": today_count,
        "recent_orders": recent_orders_list,
        "leaderboard": leaderboard
    }

@app.route('/admin/delete_category/<int:id>', methods=['POST'])
def delete_category(id):
    # 1. Locate the category or return a 404
    category = Category.query.get_or_404(id)
    
    # 2. Safety Check: Check if any products are linked to this category
    # This prevents "orphaned" products that would have no category ID
    if category.products:
        flash(f'Cannot delete "{category.name}" because it contains {len(category.products)} products. Move or delete the products first.', 'warning')
    else:
        try:
            # 3. Perform the deletion
            db.session.delete(category)
            db.session.commit()
            flash(f'Category "{category.name}" deleted successfully.', 'success')
        except Exception as e:
            db.session.rollback()
            flash(f'Error deleting category: {str(e)}', 'danger')
            
    return redirect(url_for('admin_dashboard'))



# --- PRODUCT MANAGEMENT ---

@app.route('/admin/delete_product/<int:product_id>', methods=['POST'])
def delete_product(product_id):
    # 1. Locate the product or return a 404 error if not found
    # Using 'id' to match your HTML template's url_for
    product = Product.query.get_or_404(product_id)
    
    try:
        # 2. Handle Image File Cleanup
        # Supports both possible field names: 'image_file' or 'image_url'
        image_to_delete = getattr(product, 'image_file', None) or getattr(product, 'image_url', None)
        
        if image_to_delete:
            # Construct the absolute path to the file
            upload_path = app.config.get('UPLOAD_FOLDER', 'static/uploads/products')
            # Strip prefixes if they exist to avoid double-pathing
            clean_filename = image_to_delete.split('/')[-1] 
            image_path = os.path.join(upload_path, clean_filename)
            
            if os.path.exists(image_path):
                os.remove(image_path)
        
        # 3. Remove from Database
        db.session.delete(product)
        db.session.commit()
        
        flash(f'Product "{product.name}" and its associated image were deleted.', 'success')
        
    except Exception as e:
        # 4. Rollback and Error Handling
        db.session.rollback()
        # If the database blocks deletion, it's usually a Foreign Key constraint (linked orders)
        error_msg = f"Error deleting product. It may be linked to existing orders. Details: {str(e)}"
        flash(error_msg, 'danger')
        
    return redirect(url_for('admin_dashboard'))

# --- CATEGORY MANAGEMENT ---

@app.route('/admin/add_category', methods=['GET', 'POST'])
@login_required
def add_category():

    if current_user.role != 'admin': # Security check
        return redirect(url_for('index'))


    if request.method == 'POST':
        # 1. Get Name and Strip Whitespace
        # Using 'category_name' to match your Modal <input name="category_name">
        name = request.form.get('category_name', '').strip()
        
        if name:
            try:
                # 2. Duplicate Prevention
                # Checks if name exists (case-insensitive depends on DB collation)
                existing = Category.query.filter_by(name=name).first()
                
                if not existing:
                    new_category = Category(name=name)
                    db.session.add(new_category)
                    db.session.commit()
                    flash(f'Category "{name}" added successfully!', 'success')
                else:
                    flash(f'Category "{name}" already exists!', 'warning')
            
            except Exception as e:
                db.session.rollback()
                flash(f'Database error: {str(e)}', 'danger')
        else:
            flash('Category name cannot be empty!', 'danger')
            
    # If GET or after POST, always return to the Dashboard
    return redirect(url_for('admin_dashboard'))

@app.route('/admin/update_category/<int:id>', methods=['POST'])
def update_category(id):
    # 1. Fetch the category or return 404
    category = Category.query.get_or_404(id)
    
    # 2. Get and clean the new name
    new_name = request.form.get('category_name', '').strip()

    if new_name:
        try:
            # 3. Apply change and commit
            category.name = new_name
            db.session.commit()
            flash(f'Category updated to "{new_name}" successfully!', 'success')
            
        except Exception as e:
            # Handle potential database conflicts (like duplicate names)
            db.session.rollback()
            flash('Error updating category. That name might already exist.', 'danger')
    else:
        # Prevent renaming a category to an empty string
        flash('Category name cannot be empty!', 'warning')

    return redirect(url_for('admin_dashboard'))



@app.route('/rider/dashboard')
@login_required
def rider_dashboard():
    # 1. Security Check: Only let riders in
    if current_user.role != 'rider':
        flash("Access Denied: Riders only.", "danger")
        return redirect(url_for('index'))

    # 2. Orders available for anyone to pick up
    pending_orders = Order.query.filter_by(status='Ready for Pickup').all()

    # NEW: Fetch orders this rider is currently delivering
    active_orders = Order.query.filter_by(rider_id=current_user.id, status='Picked Up').all()

    # 3. Orders specifically completed by THIS rider
    completed_orders = Order.query.filter_by(rider_id=current_user.id, status='Delivered').all()

    # 4. Calculate Earnings ($5.00 per delivery)
    delivery_fee = 5.00
    total_earnings = len(completed_orders) * delivery_fee

    # 5. Send everything to the template
    return render_template('rider_dashboard.html', 
                           pending_orders=pending_orders, 
                           completed_orders=completed_orders,
                           total_earnings=total_earnings)


@app.route('/complete_delivery/<int:order_id>', methods=['POST'])
@login_required
def complete_delivery(order_id):
    order = Order.query.get_or_404(order_id)
    if order.rider_id == current_user.id:
        order.status = 'Delivered'
        db.session.commit()
        flash(f"Order #{order.id} marked as delivered! Earnings updated.", "success")
    return redirect(url_for('rider_dashboard'))









@app.route('/admin/ready-for-pickup/<int:order_id>', methods=['POST'])
@login_required
def ready_for_pickup(order_id):
    if current_user.role != 'admin':
        abort(403)
        
    order = Order.query.get_or_404(order_id)
    order.status = 'Ready for Pickup'  # This matches the filter in rider_dashboard
    db.session.commit()
    
    flash(f"Order #{order_id} is now available for riders!", "success")
    return redirect(url_for('admin_dashboard'))


@app.route('/process_order', methods=['POST'])
def process_order():
    # 1. Get form data
    name = request.form.get('name')
    address = request.form.get('address')
    
    # 2. Add your logic to save to database here...
    
    # 3. Clear the cart and redirect
    session.pop('cart', None)
    flash("Order placed successfully!", "success")
    return redirect(url_for('index'))



@app.route('/accept_orde')
@login_required
def accept_order():
    # 1. Capture User Info from form
    customer_name = request.form.get('name')
    customer_address = request.form.get('address')
    cart = session.get('cart', {})

    if not cart:
        flash("Your cart is empty!", "warning")
        return redirect(url_for('index'))

    try:
        # 2. Database Entry for the main Order
        new_order = Order(
            user_id=current_user.id,
            customer_name=customer_name,
            delivery_address=customer_address,
            status='Pending'
        )
        db.session.add(new_order)
        db.session.flush() # This creates the Order ID for the items

        # 3. Save each product from the cart
        for product_id, item in cart.items():
            product = Product.query.get(product_id)
            if product:
                order_item = OrderItem(
                    order_id=new_order.id,
                    product_id=product.id,
                    quantity=item['quantity'],
                    price_at_purchase=item['price']
                )
                db.session.add(order_item)

        db.session.commit()
        session.pop('cart', None) # Clear the cart after success
        flash("Order placed successfully!", "success")
        return redirect(url_for('index'))

    except Exception as e:
        db.session.rollback()
        flash(f"Error: {str(e)}", "danger")
        return redirect(url_for('checkout'))



@app.route('/fix-admin')
def fix_admin():
    from werkzeug.security import generate_password_hash
    # Delete any existing user named admin to start fresh
    User.query.filter_by(username='admin').delete()
    
    new_admin = User(
        username='admin',
        password=generate_password_hash('admin123'),
        role='admin',
        email='admin@test.com'
    )
    db.session.add(new_admin)
    db.session.commit()
    
    # Verify it exists now
    check = User.query.filter_by(username='admin').first()
    return f"Verified! User: {check.username}, Role: {check.role}, Hash: {check.password[:15]}..."


@app.route('/fix-rider')
def fix_rider():
    from werkzeug.security import generate_password_hash
    
    # 1. Look for your rider (change 'rider1' to your actual rider's username)
    rider_username = 'rider1' 
    rider = User.query.filter_by(username=rider_username).first()
    
    if not rider:
        # If rider doesn't exist, create a new one
        rider = User(
            username=rider_username,
            password=generate_password_hash('rider123'),
            role='rider',
            email='rider@test.com'
        )
        db.session.add(rider)
        message = f"New Rider created! User: {rider_username}, Pass: rider123"
    else:
        # If they exist, reset their password and role
        rider.role = 'rider'
        rider.password = generate_password_hash('rider123')
        message = f"Rider '{rider_username}' updated! Pass reset to: rider123"
    
    db.session.commit()
    return message



if __name__ == '__main__':
    app.run(debug=True)