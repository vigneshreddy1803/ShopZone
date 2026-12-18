from flask import Flask, request, jsonify, session, send_from_directory, send_file, redirect
from flask_cors import CORS
from database import createTables, AuthenticationQueries, AdminQueries, UserQueries, OrderQueries
from storage import uploadImage, deleteImage, imageUrl

from utils import generateHashPassword, verifyHashPassword
from invoice import create_invoice
from functools import wraps
import os
import uuid
from werkzeug.utils import secure_filename
from werkzeug.utils import send_from_directory as send_static_file
from werkzeug.exceptions import NotFound
import razorpay

from dotenv import load_dotenv

load_dotenv()

app = Flask(__name__)


app.secret_key = os.getenv('secretekey', "klsdahfjbk;laenkbjdfshofijaeblfng")
CORS(
    app,
    resources={
        r"/*": {
            "origins": [
                "http://localhost:5173",
                "http://127.0.0.1:5173"
            ]
        }
    },
    supports_credentials=True
)

app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
app.config["SESSION_COOKIE_SECURE"] = False


# create images folder if not exist
if not os.path.exists('images'):
    os.mkdir('images')
if not os.path.exists('images/products'):
    os.mkdir('images/products')

if not os.path.exists('images/profiles'):
    os.mkdir('images/profiles')

# login required decorator
def login_required(fun):
    @wraps(fun)
    def wrapper(*args, **kwargs):
        if 'id' not in session:
            return jsonify({'status':'error',
                            'msg':"Please login"}), 401
        return fun(*args, **kwargs)
    return wrapper

# admin_required decorator
def admin_required(fun):
    @wraps(fun)
    @login_required
    def wrapper(*args, **kwargs):
        if 'role' not in session or 'admin' != session['role']:
            return jsonify({'status':'error',
                            'msg':"Access is required"}), 403
        return fun(*args, **kwargs)
    return wrapper


# razorpay client
def razorpay_client():
    try:
        id = os.getenv('razorpayid')
        key = os.getenv('razorpaykey')
        if not id or not key:
            return "Razorpay id and key not able to get from env file"
        client = razorpay.Client(auth=(id, key))
        return client
    except Exception as e:
        return f"Razorpay client is not created:{e}"


@app.route('/')
def home():
    return "Ecommerce API is running"



@app.route('/register', methods = ['POST'])
def register():
    user_data = request.get_json()
    fields = ['username', 'email', 'phone', 'password', 'confirm_password']
    for field in fields:
        if field not in user_data:
            return jsonify({'status':'error',
                            'msg':f"{field} is required"}),400

    # check password and confirm_password both same or not
    if user_data['password'] != user_data['confirm_password']:
        return jsonify({'status':'error',
                        'msg':'Password missmatch'}), 400
    # check email alredy exists or not
    data = AuthenticationQueries.getUserData(email=user_data['email'])
    if data:
        return jsonify({"status":'error', 'msg':'Email Already exists'}), 409
    
    # store user data in database
    msg = AuthenticationQueries.createAccount(name= user_data['username'],
                                              email=user_data['email'],
                                              phone=user_data['phone'],
                                              password=generateHashPassword(user_data['password']))
    return jsonify({'ststus':'success',
                    'msg':msg}), 201
    

# login api
@app.route('/login', methods=['POST'])
def login():
    login_data = request.get_json()
    fields = ['email', 'password']
    for field in fields:
        if field not in login_data:
            return jsonify({'status':'error',
                            'msg':f"{field} is required"}),400
    
    # check email exists or not
    data = AuthenticationQueries.getUserData(email=login_data['email'])
    if not data:
        return jsonify({"status":"error",
                        "msg":"Email not exists"}), 400
    # verify password
    status = verifyHashPassword(password=login_data['password'],
                                hash_password=data['hashpassword'])
    if not status:
        return jsonify({"status":"error",
                    "msg":"Password miss match"}), 400

    # store the user data in session
    session.clear()

    session['id'] = data['userid']
    session['username'] = data['username']
    session['role'] = data['role']

    return jsonify({
        'status': 'success',
        'msg': 'Login successful',
        'role': data['role'],
        'username': data['username']
    }), 200

# ###############################################################
#                               Admin routes
# ###############################################################
# admin dashboard api
@app.route('/admin/dashboard')
@admin_required
def admin_dashboard():
    data = {'Total_product':150,
            'Total_users':100,
            'Total_orders':56,
            'Total_amount':102535}
    return jsonify({'status':'success',
                    "data":data}), 200
## Admin products api
# Products api
@app.route('/admin/products')
@admin_required
def admin_products():
    # get filtering parameter
    # get all product info from database
    products_data = AdminQueries.getProducts()
    return jsonify({'status':'success',
                    'data':products_data}), 200

# add new product api
@app.route('/admin/products/add-product', methods =['POST'])
@admin_required
def admin_add_product():
    productname = request.form.get('productname')
    category = request.form.get('category')
    description = request.form.get('description')
    stock = request.form.get('stock')
    price = request.form.get('price')
    image = request.files.get('image')
    
    fields = [productname, category, description, stock, price, image]
    for field in fields:
        if not field:
            return jsonify({'status':'error',
                            'msg':f"{field} is required"}),400

    # create unique image name
    img_name = image.filename
    file_type = img_name.split('.')[-1]
    if file_type not in {'png', 'jpeg', 'jpg','webp'}:
        return jsonify({'status':'error',
                        'msg':'File type not allowed'}), 400
    
    unique_name = str(uuid.uuid1()) +"_"+ secure_filename(img_name)
    # store image in supabase storage, filepath is its public link
    try:
        filepath = uploadImage(image, unique_name)
    except Exception as e:
        return jsonify({'status':'error', 'msg':str(e)}), 500

    data = (productname, category,description, stock,
                             price, unique_name, filepath)
    msg = AdminQueries.addProduct(product_data=data)
    if msg != "Product added successfully":
        # product was not saved, so do not keep its image
        deleteImage(unique_name)
        return jsonify({'status':'error', 'msg':msg}), 500

    return jsonify({'status':'success',
                    'msg':msg}), 201



# get product info by product id
@app.route('/admin/products/<int:product_id>')
@admin_required
def admin_product_view(product_id):
    data = AdminQueries.getProducts(product_id=product_id)
    if not data:
        return jsonify({'status':'error',
                        'msg':"Product id not found"}), 404
    return jsonify({'status':'success',
                    'data':data}), 200

# update product data api
@app.route('/admin/products/<int:product_id>/update', methods=['PATCH'])
@admin_required
def admin_update_product(product_id:int):
    # get product info 
    data = AdminQueries.getProducts(product_id=product_id)
    if not data or isinstance(data, str):
        return jsonify({'status':'error',
                        'msg':"Product id not found"}), 404

    productname = request.form.get('productname', data['productname'])
    category = request.form.get('category', data['category'])
    description = request.form.get('description', data['description'])
    stock = request.form.get('stock', data['stock'])
    price = request.form.get('price', data['price'])
    image = request.files.get('image')
    

    # create unique image name
    unique_name = data['filename']
    filepath = data['filepath']
    if image:
        img_name = image.filename
        file_type = img_name.split('.')[-1]
        if file_type not in {'png', 'jpeg', 'jpg','webp'}:
            return jsonify({'status':'error',
                            'msg':'File type not allowed'}), 400
        
        unique_name = str(uuid.uuid1()) +"_"+ secure_filename(img_name)
        # store the new image in supabase storage
        try:
            filepath = uploadImage(image, unique_name)
        except Exception as e:
            return jsonify({'status':'error', 'msg':str(e)}), 500

    old_name = data['filename']
    data = (productname, category,description, stock,
                             price, unique_name, filepath, product_id)
    msg = AdminQueries.updateProduct(product_data=data)
    if msg != "Product updated successfully":
        # product was not updated, so do not keep the new image
        if image:
            deleteImage(unique_name)
        return jsonify({'status':'error', 'msg':msg}), 500

    # remove the old image only after the product points to the new one
    if image and old_name:
        deleteImage(old_name)

    return jsonify({'status':'success',
                    'msg':msg}), 200




# ======================================================================
#                           User Router
# ======================================================================

# User side products
@app.route('/products')
def products():
    # filtering

    products = AdminQueries.getProducts()
    return jsonify({'status':'success', 'data':products}),200

# view product
@app.route('/products/<int:product_id>')
def view_product(product_id):
    product = AdminQueries.getProducts(product_id=product_id)
    return jsonify({'status':'success', 
                    'data':product}), 200

# add to cart
@app.route('/products/<int:product_id>/add-to-cart', methods=['POST'])
@login_required
def add_to_cart(product_id):
    data = request.get_json()
    
    userid = session['id']
    quantity = data.get('quantity',1)
    msg = UserQueries.addToCart(productid=product_id, 
                                userid=userid,
                                quantity=quantity)
    return jsonify({'status':'success', 
                    'msg':msg})

# view cart
@app.route('/cart')
@login_required
def cart():
    # get current user cart items
    cart_items = UserQueries.cart(userid=session['id'])
    total = sum(item['subtotal'] for item in cart_items)
    return jsonify({'status':'success',
                    'data':cart_items,
                    "total":total}), 200


# remove cart item api
@app.route('/cart/<int:cartid>', methods = ['DELETE'])
@login_required
def remove_cart_item(cartid:int):
    msg, status = UserQueries.removeCartItem(cartid=cartid, userid=session['id'])
    return jsonify({'status':'success',
                    'msg':msg}), status

# update cart item quantity

@app.route('/cart/<int:cartid>', methods = ['PATCH'])
@login_required
def update_cart_item_quantity(cartid:int):

    # get quantity 
    data = request.get_json()
    quantity = data.get('quantity', 1)
    msg, status = UserQueries.updateCartItemQuantity(cartid=cartid,
                                                      quantity=quantity, 
                                                      userid=session['id'])
    return jsonify({'status':'success',
                    'msg':msg}), status



# chcekout api
@app.route('/checkout')
@login_required
def checkout():
    cart_items = UserQueries.cart(userid=session['id'])
    total = sum(item['subtotal'] for item in cart_items)
    return jsonify({'status':'success',
                    'data':cart_items,
                    "total":total,
                    "total_items":len(cart_items)}), 200

# place order api
@app.route('/checkout/place-order', methods= ['POST'])
@login_required
def place_order():
    # get address info
    data = request.get_json()

    fields = ['customername','hno', 'landmark','city', 'mandal',
                    'district', 'state', 'pincode', 'phone', 'payment_method']
    for field in fields:
        if field not in data:
            return jsonify({'status':'error',
                            'msg':f"{field} is required"}),400
    payment_method = data.pop('payment_method')
    full_address = ", ".join(list(data.values()))
    # create order database function
    if payment_method == 'cod':
        # palce order with COD
        msg, status = UserQueries.createOrder(userid=session['id'],
                                              address=full_address,
                                              payment_method='cod')
        return jsonify({'status':'success',
                        'msg':"Order placed successfully",
                       'data':msg}), status
    
    elif payment_method == 'online':
        # place order with razorpay id
        client = razorpay_client()
        if not client:
            return jsonify({"status":'error',
                            'msg':"Something wrong in razorpay connection"}), 500


        
    else:
        return jsonify({'status':'error',
                        'msg':'select valid payment method'}), 400


        


# ======================================================================
#              APIs added for the React frontend
# ======================================================================

# convert (data or message, status code) from OrderQueries into a response
def send_result(result, status):
    if status >= 400:
        return jsonify({'status':'error', 'msg':result}), status
    return jsonify({'status':'success', 'data':result}), status


# validate delivery address, returns (address, error message)
def read_address(data):
    fields = ['customername', 'hno', 'landmark', 'city', 'mandal',
              'district', 'state', 'pincode', 'phone']
    values = []
    for field in fields:
        value = str(data.get(field) or '').strip()
        if not value:
            return None, f"{field} is required"
        values.append(value)
    if not (values[7].isdigit() and len(values[7]) == 6):
        return None, "Pincode must be 6 digits"
    if not (values[8].isdigit() and len(values[8]) == 10):
        return None, "Phone number must be 10 digits"
    return ", ".join(values), None


# who is logged in
@app.route('/auth/me')
@login_required
def auth_me():
    return jsonify({'status':'success',
                    'id':session['id'],
                    'username':session['username'],
                    'role':session['role']}), 200

@app.route('/logout', methods=['POST'])
def logout():
    session.clear()
    return jsonify({'status':'success', 'msg':'Logged out'}), 200

# product images
@app.route('/images/products/<filename>')
def product_image(filename):
    # images are in supabase storage, so send the browser to the public link
    return redirect(imageUrl(filename))


# is online payment available
@app.route('/checkout/payment-methods')
@login_required
def payment_methods():
    key_id = os.getenv('razorpayid') or ''
    online = bool(key_id and os.getenv('razorpaykey'))
    return jsonify({'status':'success',
                    'data':{'cash':True,
                            'online':online,
                            'test_mode':online and key_id.startswith('rzp_test_')}}), 200

# place order with cash on delivery
@app.route('/checkout/cash', methods=['POST'])
@login_required
def place_cash_order():
    address, error = read_address(request.get_json())
    if error:
        return jsonify({'status':'error', 'msg':error}), 400
    return send_result(*OrderQueries.placeOrder(userid=session['id'],
                                                address=address,
                                                payment_method='cash'))

# online payment step 1: create razorpay order for the cart total
@app.route('/checkout/online/create', methods=['POST'])
@login_required
def create_online_payment():
    address, error = read_address(request.get_json())
    if error:
        return jsonify({'status':'error', 'msg':error}), 400

    cart_items = UserQueries.cart(userid=session['id'])
    if not isinstance(cart_items, list):
        return jsonify({'status':'error', 'msg':cart_items}), 500
    if not cart_items:
        return jsonify({'status':'error', 'msg':'Cart is empty'}), 400
    # check stock before taking money
    for item in cart_items:
        product = AdminQueries.getProducts(product_id=item['productid'])
        if product['stock'] < item['quantity']:
            return jsonify({'status':'error',
                            'msg':f"Only {product['stock']} left in stock for {item['productname']}"}), 400

    client = razorpay_client()
    if isinstance(client, str):
        return jsonify({'status':'error', 'msg':'Online payment is not configured'}), 503

    amount = int(sum(item['subtotal'] for item in cart_items) * 100)  # paise
    try:
        order = client.order.create({'amount':amount, 'currency':'INR', 'payment_capture':1})
    except Exception as e:
        print("Razorpay error:", e)
        return jsonify({'status':'error', 'msg':'Could not start the online payment'}), 502

    # remember it, so step 2 can not be called with a different order or amount
    session['pending_payment'] = {'order_id':order['id'],
                                  'amount':amount,
                                  'address':address}
    return jsonify({'status':'success',
                    'data':{'key':os.getenv('razorpayid'),
                            'order_id':order['id'],
                            'amount':amount}}), 200

# online payment step 2: verify razorpay signature and place the order
@app.route('/checkout/online/verify', methods=['POST'])
@login_required
def verify_online_payment():
    data = request.get_json()
    pending = session.get('pending_payment')
    if not pending or pending['order_id'] != data.get('razorpay_order_id'):
        return jsonify({'status':'error', 'msg':'No matching payment found'}), 400

    client = razorpay_client()
    if isinstance(client, str):
        return jsonify({'status':'error', 'msg':'Online payment is not configured'}), 503
    try:
        client.utility.verify_payment_signature({
            'razorpay_order_id':pending['order_id'],
            'razorpay_payment_id':data.get('razorpay_payment_id', ''),
            'razorpay_signature':data.get('razorpay_signature', '')})
    except Exception:
        return jsonify({'status':'error', 'msg':'Payment verification failed'}), 400

    result, status = OrderQueries.placeOrder(userid=session['id'],
                                             address=pending['address'],
                                             payment_method='online',
                                             razorpay_id=data['razorpay_payment_id'],
                                             paid_amount=pending['amount'])
    if status >= 400:
        # money is taken but order is not created
        return jsonify({'status':'error',
                        'msg':f"{result}. Your payment was received but the order was not placed. "
                              f"Contact support with payment id {data['razorpay_payment_id']}"}), status
    session.pop('pending_payment')
    return send_result(result, status)


# my orders
@app.route('/orders')
@login_required
def my_orders():
    return send_result(*OrderQueries.getOrders(userid=session['id']))

@app.route('/orders/<int:orderid>')
@login_required
def my_order(orderid:int):
    return send_result(*OrderQueries.getOrder(orderid=orderid, userid=session['id']))

# download invoice: a user can get only their own orders, admin can get any order
@app.route('/orders/<int:orderid>/invoice')
@login_required
def order_invoice(orderid:int):
    userid = None if session['role'] == 'admin' else session['id']
    order, status = OrderQueries.getOrder(orderid=orderid, userid=userid)
    if status >= 400:
        return jsonify({'status':'error', 'msg':order}), status
    return send_file(create_invoice(order), mimetype='application/pdf',
                     as_attachment=True, download_name=f'invoice-{orderid}.pdf')


# admin
@app.route('/admin/stats')
@admin_required
def admin_stats():
    return send_result(*OrderQueries.getStats())

@app.route('/admin/users')
@admin_required
def admin_users():
    return send_result(*OrderQueries.getUsers())

@app.route('/admin/orders')
@admin_required
def admin_orders():
    return send_result(*OrderQueries.getOrders())

@app.route('/admin/orders/<int:orderid>')
@admin_required
def admin_order(orderid:int):
    return send_result(*OrderQueries.getOrder(orderid=orderid))

@app.route('/admin/orders/<int:orderid>/status', methods=['PATCH'])
@admin_required
def admin_order_status(orderid:int):
    status = request.get_json().get('status')
    if status not in ('ordered', 'shipping', 'out for delivery', 'delivered', 'cancelled'):
        return jsonify({'status':'error', 'msg':'Invalid order status'}), 400
    return send_result(*OrderQueries.updateStatus(orderid=orderid, status=status))


# ======================================================================
#                   Serve the React website and the API together
# ======================================================================
# /api/...        -> the Flask routes above (/api/products -> /products)
# everything else -> the built React app in backend/site
# ("npm run build" in the frontend folder writes it there)
# So one link shows the website and also answers the API calls.
FRONTEND_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'site')

class ServeFrontend:
    def __init__(self, api):
        self.api = api

    def __call__(self, environ, start_response):
        path = environ.get('PATH_INFO', '')
        if path == '/api' or path.startswith('/api/'):
            environ['PATH_INFO'] = path[4:] or '/'
            return self.api(environ, start_response)

        # React app is not built: behave as a plain API
        if not os.path.isfile(os.path.join(FRONTEND_DIR, 'index.html')):
            return self.api(environ, start_response)

        try:
            response = send_static_file(FRONTEND_DIR, path.lstrip('/') or 'index.html', environ)
        except NotFound:
            # page links like /cart are handled by React itself
            response = send_static_file(FRONTEND_DIR, 'index.html', environ)
        return response(environ, start_response)

app.wsgi_app = ServeFrontend(app.wsgi_app)


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port)
