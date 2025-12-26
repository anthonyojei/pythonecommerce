from flask_sqlalchemy import SQLAlchemy
from flask_login import UserMixin
from datetime import datetime

db = SQLAlchemy()

class Rider(db.Model):
    __tablename__ = 'rider'
    
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), nullable=False)
    phone = db.Column(db.String(20), nullable=False)
    vehicle_no = db.Column(db.String(50), nullable=False) # Plate number or Bike ID
    
    # Status can be: 'Available', 'On Delivery', or 'Offline'
    status = db.Column(db.String(20), default='Available')
    
    # Relationship: One rider can have many orders
    # 'backref' allows you to call order.rider to get rider details
    orders = db.relationship('Order', backref='rider', lazy=True)

    def __repr__(self):
        return f"<Rider {self.name} - {self.vehicle_no}>"

class User(db.Model, UserMixin):
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(80), unique=True, nullable=False)
    email = db.Column(db.String(150), unique=True, nullable=False)
    role = db.Column(db.String(20), default='customer') 
    password = db.Column(db.String(100), nullable=False)

class Product(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), nullable=False)
    price = db.Column(db.Float, nullable=False)
    promo_price = db.Column(db.Float, nullable=True)
    image_url = db.Column(db.String(200))
    currency = db.Column(db.String(10), default='USD')
    stock = db.Column(db.Integer, default=0)
    rating = db.Column(db.Integer, default=5)
    
    # Use category_id to link to the Category table instead of a plain String
    category_id = db.Column(db.Integer, db.ForeignKey('category.id'), nullable=True)

class Order(db.Model):
    __tablename__ = 'order'

    # 1. Primary Identifiers and Customer Info
    id = db.Column(db.Integer, primary_key=True)
    full_name = db.Column(db.String(100), nullable=False)
    phone = db.Column(db.String(20), nullable=False)
    address = db.Column(db.Text, nullable=False)
    
    # 2. Financial and Product Data
    total_price = db.Column(db.Float, nullable=False)
    items = db.Column(db.Text, nullable=False) 
    
    # 3. Status and Timestamps
    # date_ordered is used for the X-axis on your Revenue Chart
    date_ordered = db.Column(db.DateTime, default=datetime.utcnow)
    # status 'Delivered' triggers the revenue calculation logic
    status = db.Column(db.String(20), default='Pending') 

    # 4. Logistics and Delivery Tracking
    rider_id = db.Column(db.Integer, db.ForeignKey('rider.id'), nullable=True)
    
    dispatched_at = db.Column(db.DateTime, nullable=True)
    delivered_at = db.Column(db.DateTime, nullable=True)
    
    # 5. Helper Methods
    def delivery_time(self):
        """Calculates delivery duration in minutes."""
        if self.dispatched_at and self.delivered_at:
            delta = self.delivered_at - self.dispatched_at
            return int(delta.total_seconds() / 60)
        return None

    def __repr__(self):
        return f"<Order #{self.id} - {self.status}>"


class SiteSettings(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    logo_file = db.Column(db.String(200), nullable=True)
    site_name = db.Column(db.String(100), default="My Store")

    @staticmethod
    def get_settings():
        # Helper to always get the first row of settings
        settings = SiteSettings.query.first()
        if not settings:
            settings = SiteSettings(site_name="My Store")
            db.session.add(settings)
            db.session.commit()
        return settings

class Category(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), nullable=False, unique=True)
    
    # This "relationship" allows you to access all products in a category 
    # using category.products and access a product's category using product.category
    products = db.relationship('Product', backref='category', lazy=True)