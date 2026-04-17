from flask import Flask, render_template, request, jsonify, send_file, redirect, url_for, flash, Response
from flask_sqlalchemy import SQLAlchemy
from flask_login import LoginManager, UserMixin, login_user, login_required, logout_user, current_user
from flask_caching import Cache
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address
from werkzeug.security import generate_password_hash, check_password_hash
import ee
import datetime
import os
import requests
import csv
from io import StringIO, BytesIO
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Image as RLImage, PageBreak
from reportlab.lib.units import inch
from PIL import Image
from models import db, User
import pandas as pd
from sklearn.linear_model import LinearRegression

app = Flask(__name__)
app.config['SECRET_KEY'] = 'your_secret_key_here'
app.config['SQLALCHEMY_DATABASE_URI'] = 'sqlite:///site.db'
app.config['CACHE_TYPE'] = 'simple'
db.init_app(app)

cache = Cache(app)
limiter = Limiter(app, storage_uri="sqlite:///rate_limits.db")
login_manager = LoginManager()
login_manager.login_view = 'login'
login_manager.init_app(app)

@login_manager.user_loader
def load_user(user_id):
    return db.session.get(User, int(user_id))

# Load and train AI model for NDVI prediction
if os.path.exists('historical_ndvi.csv'):
    try:
        df = pd.read_csv('historical_ndvi.csv')
        df['date'] = pd.to_datetime(df['date'], format='%Y-%m-%d', errors='coerce')
        if df['date'].isna().any():
            print("Warning: Some dates in historical_ndvi.csv are invalid. Skipping AI model.")
            model = None
        else:
            df['days'] = (df['date'] - df['date'].min()).dt.days
            X = df[['days']]
            y = df['ndvi']
            model = LinearRegression()
            model.fit(X, y)
    except Exception as e:
        print(f"Error loading historical data: {e}")
        model = None
else:
    model = None

# Initialize Earth Engine
try:
    ee.Initialize(project='wide-plating-487108-r0')
except Exception as e:
    print(f"Initialization failed: {e}")
    ee.Authenticate()
    ee.Initialize(project='wide-plating-487108-r0')

@app.route('/')
def index():
    return render_template('index.html')

@app.route('/register', methods=['GET', 'POST'])
def register():
    if request.method == 'POST':
        email = request.form.get('email')
        password = request.form.get('password')
        if User.query.filter_by(email=email).first():
            flash('Email already exists.', 'error')
            return redirect(url_for('register'))
        hashed_password = generate_password_hash(password, method='pbkdf2:sha256')
        new_user = User(email=email, password=hashed_password)
        db.session.add(new_user)
        db.session.commit()
        flash('Account created successfully! Please login.', 'success')
        return redirect(url_for('login'))
    return render_template('index.html')

@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        email = request.form.get('email')
        password = request.form.get('password')
        user = User.query.filter_by(email=email).first()
        if user and check_password_hash(user.password, password):
            login_user(user)
            return redirect(url_for('index'))
        flash('Invalid credentials. Please register first if you haven\'t.', 'error')
    return render_template('index.html')

@app.route('/logout')
@login_required
def logout():
    logout_user()
    return redirect(url_for('index'))

@cache.cached(timeout=3600)
@app.route('/analyze', methods=['POST'])
@login_required
@limiter.limit("10 per hour")
def analyze():
    try:
        data = request.json
        lat = float(data['lat'])
        lon = float(data['lon'])

        point = ee.Geometry.Point([lon, lat])

        today = datetime.date.today()
        past = today - datetime.timedelta(days=30)

        collection = ee.ImageCollection("COPERNICUS/S2_SR_HARMONIZED") \
            .filterBounds(point) \
            .filterDate(str(past), str(today)) \
            .sort("CLOUDY_PIXEL_PERCENTAGE")

        image = collection.first()

        ndvi = image.normalizedDifference(['B8', 'B4']).rename('NDVI')

        stats = ndvi.reduceRegion(
            reducer=ee.Reducer.mean(),
            geometry=point.buffer(500),
            scale=10
        )

        ndvi_value = stats.get('NDVI').getInfo()

        if ndvi_value > 0.6:
            interpretation = "High vegetation health: Dense, healthy vegetation such as forests or crops. \nIndicates good water availability and soil conditions."
        elif ndvi_value > 0.3:
            interpretation = "Moderate vegetation health: Moderate vegetation cover, possibly grasslands or sparse forests. \nMay indicate average conditions."
        elif ndvi_value > 0.1:
            interpretation = "Low vegetation health: Sparse vegetation, possibly shrubs or stressed plants. \nCould be due to drought, poor soil, or urban areas."
        else:
            interpretation = "Very low or no vegetation: Bare soil, water bodies, or urban areas. \nIndicates minimal plant life."

        return jsonify({
            "ndvi": ndvi_value,
            "lat": lat,
            "lon": lon,
            "interpretation": interpretation
        })
    except Exception as e:
        return jsonify({"error": "Analysis failed. Please try again."}), 500

@cache.cached(timeout=3600)
@app.route('/get_historical_ndvi/<float:lat>/<float:lon>')
@login_required
def get_historical_ndvi(lat, lon):
    try:
        point = ee.Geometry.Point([lon, lat])
        today = datetime.date.today()
        dates = []
        ndvi_values = []

        for i in range(6):
            start_date = today - datetime.timedelta(days=(i+1)*30)
            end_date = today - datetime.timedelta(days=i*30)

            collection = ee.ImageCollection("COPERNICUS/S2_SR_HARMONIZED") \
                .filterBounds(point) \
                .filterDate(str(start_date), str(end_date)) \
                .sort("CLOUDY_PIXEL_PERCENTAGE")

            image = collection.first()
            if image:
                ndvi = image.normalizedDifference(['B8', 'B4']).rename('NDVI')
                stats = ndvi.reduceRegion(
                    reducer=ee.Reducer.mean(),
                    geometry=point.buffer(500),
                    scale=10
                )
                ndvi_val = stats.get('NDVI').getInfo()
                dates.append(start_date.strftime('%Y-%m'))
                ndvi_values.append(round(ndvi_val, 4) if ndvi_val else 0)

        return jsonify({"dates": dates, "ndvi_values": ndvi_values})
    except Exception as e:
        return jsonify({"error": "Failed to fetch historical data."}), 500

# Future NDVI Prediction Route - Location Specific
@app.route('/predict_future_ndvi', methods=['POST'])
@login_required
def predict_future_ndvi():
    data = request.json
    lat, lon = data.get('lat'), data.get('lon')
    
    if not lat or not lon:
        return jsonify({'error': 'Latitude and longitude required.'})
    
    try:
        # Get historical NDVI data for this specific location (last 6 months)
        point = ee.Geometry.Point([lon, lat])
        today = datetime.date.today()
        historical_ndvi = []
        
        for i in range(6):
            start_date = today - datetime.timedelta(days=(i+1)*30)
            end_date = today - datetime.timedelta(days=i*30)
            
            collection = ee.ImageCollection("COPERNICUS/S2_SR_HARMONIZED") \
                .filterBounds(point) \
                .filterDate(str(start_date), str(end_date)) \
                .sort("CLOUDY_PIXEL_PERCENTAGE")
            
            image = collection.first()
            if image:
                ndvi = image.normalizedDifference(['B8', 'B4']).rename('NDVI')
                stats = ndvi.reduceRegion(
                    reducer=ee.Reducer.mean(),
                    geometry=point.buffer(500),
                    scale=10
                )
                ndvi_val = stats.get('NDVI').getInfo()
                if ndvi_val is not None:
                    historical_ndvi.append(ndvi_val)
        
        # If not enough historical data, use current NDVI as base
        if len(historical_ndvi) < 2:
            # Get current NDVI
            past = today - datetime.timedelta(days=30)
            collection = ee.ImageCollection("COPERNICUS/S2_SR_HARMONIZED") \
                .filterBounds(point) \
                .filterDate(str(past), str(today)) \
                .sort("CLOUDY_PIXEL_PERCENTAGE")
            image = collection.first()
            if image:
                ndvi = image.normalizedDifference(['B8', 'B4']).rename('NDVI')
                stats = ndvi.reduceRegion(
                    reducer=ee.Reducer.mean(),
                    geometry=point.buffer(500),
                    scale=10
                )
                current_ndvi = stats.get('NDVI').getInfo()
                if current_ndvi:
                    # Use simple prediction based on current value with small variation
                    future_predictions = []
                    future_dates = []
                    for i in range(1, 7):
                        # Add small seasonal variation
                        variation = 0.02 * i  # Slight increase over time
                        prediction = max(0, min(1, current_ndvi + variation))
                        future_date = (today + datetime.timedelta(days=i*30)).strftime('%Y-%m')
                        future_dates.append(future_date)
                        future_predictions.append(round(prediction, 4))
                    
                    return jsonify({
                        'dates': future_dates, 
                        'predictions': future_predictions,
                        'confidence': 0.6,
                        'based_on': 'current_ndvi'
                    })
            
            return jsonify({'error': 'Not enough data for prediction. Try a different location.'})
        
        # Train a simple Linear Regression model for this location
        import numpy as np
        X = np.array(range(len(historical_ndvi))).reshape(-1, 1)
        y = np.array(historical_ndvi)
        
        local_model = LinearRegression()
        local_model.fit(X, y)
        
        # Predict next 6 months
        future_dates = []
        future_predictions = []
        
        for i in range(1, 7):
            next_day = len(historical_ndvi) + i
            prediction = local_model.predict([[next_day]])[0]
            prediction = max(0, min(1, prediction))  # Clamp between 0 and 1
            future_date = (today + datetime.timedelta(days=i*30)).strftime('%Y-%m')
            future_dates.append(future_date)
            future_predictions.append(round(prediction, 4))
        
        return jsonify({
            'dates': future_dates, 
            'predictions': future_predictions,
            'confidence': 0.85,
            'based_on': 'local_historical_data',
            'historical_values': historical_ndvi
        })
        
    except Exception as e:
        return jsonify({'error': f'Prediction failed: {str(e)}'}), 500

@app.route('/get_map_tiles/<mode>/<float:lat>/<float:lon>')
@login_required
def get_map_tiles(mode, lat, lon):
    try:
        point = ee.Geometry.Point([lon, lat])
        today = datetime.date.today()
        past = today - datetime.timedelta(days=30)

        collection = ee.ImageCollection("COPERNICUS/S2_SR_HARMONIZED") \
            .filterBounds(point) \
            .filterDate(str(past), str(today)) \
            .sort("CLOUDY_PIXEL_PERCENTAGE")

        image = collection.first()

        if mode == 'rgb':
            vis_params = {'bands': ['B4', 'B3', 'B2'], 'min': 0, 'max': 3000}
        elif mode == 'ndvi':
            ndvi = image.normalizedDifference(['B8', 'B4']).rename('NDVI')
            vis_params = {'bands': ['NDVI'], 'min': -1, 'max': 1, 'palette': ['blue', 'white', 'green']}
        elif mode == 'false_color':
            vis_params = {'bands': ['B8', 'B4', 'B3'], 'min': 0, 'max': 3000}
        else:
            return jsonify({"error": "Invalid mode"}), 400

        map_id = image.getMapId(vis_params)
        return jsonify({
            "tileUrl": map_id['tile_fetcher'].url_format,
            "mode": mode
        })
    except Exception as e:
        return jsonify({"error": "Failed to load map tiles."}), 500

@app.route('/generate_pdf', methods=['POST'])
@login_required
def generate_pdf():
    try:
        data = request.json
        lat = float(data['lat'])
        lon = float(data['lon'])
        ndvi_value = float(data['ndvi'])
        interpretation = data['interpretation']

        headers = {'User-Agent': 'GeoWatchAI/1.0 (tikeshwar626810@gmail.com)'}
        try:
            response = requests.get(f'https://nominatim.openstreetmap.org/reverse?format=json&lat={lat}&lon={lon}', 
                                  headers=headers, timeout=10)
            response.raise_for_status()
            location_data = response.json()
            location = location_data.get('display_name', f'Lat {lat}°, Lon {lon}°')
            print(f"✅ Location geocoded: {location}")
        except Exception as e:
            print(f"❌ Geocoding failed for {lat},{lon}: {e}")
            location = f'Lat {lat}°, Lon {lon}°'

        point = ee.Geometry.Point([lon, lat])
        today = datetime.date.today()
        past = today - datetime.timedelta(days=30)
        collection = ee.ImageCollection("COPERNICUS/S2_SR_HARMONIZED") \
            .filterBounds(point) \
            .filterDate(str(past), str(today)) \
            .sort("CLOUDY_PIXEL_PERCENTAGE")
        image = collection.first()
        ndvi = image.normalizedDifference(['B8', 'B4']).rename('NDVI')
        image_url = ndvi.getThumbURL({
            'dimensions': 400,
            'region': point.buffer(1000).bounds().getInfo()['coordinates'],
            'min': -1,
            'max': 1,
            'palette': ['blue', 'white', 'green']
        })

        try:
            img_response = requests.get(image_url)
            img_response.raise_for_status()
            img_buffer = BytesIO(img_response.content)
            img = Image.open(img_buffer)
            img_width, img_height = img.size
            max_width = 4 * inch
            max_height = 3 * inch
            aspect = img_width / img_height
            if img_width > max_width:
                img_width = max_width
                img_height = img_width / aspect
            if img_height > max_height:
                img_height = max_height
                img_width = img_height * aspect
            img_buffer.seek(0)
        except Exception as e:
            print(f"Error fetching image: {e}")
            img_buffer = None

        buffer = BytesIO()
        doc = SimpleDocTemplate(buffer, pagesize=letter)
        styles = getSampleStyleSheet()
        title_style = ParagraphStyle('Title', parent=styles['Heading1'], fontSize=18, spaceAfter=20)
        normal_style = styles['Normal']
        heading_style = styles['Heading2']

        story = []
        story.append(Paragraph("NDVI Analysis Report", title_style))
        story.append(Spacer(1, 12))
        story.append(Paragraph(f"Generated on: {datetime.date.today()}", normal_style))
        story.append(Paragraph(f"User: {current_user.email}", normal_style))
        story.append(Spacer(1, 12))
        story.append(Paragraph("Location Details", heading_style))
        story.append(Paragraph(f"Location: {location}", normal_style))
        story.append(Paragraph(f"Latitude: {lat}, Longitude: {lon}", normal_style))
        story.append(Spacer(1, 12))
        story.append(Paragraph("NDVI Analysis", heading_style))
        story.append(Paragraph(f"NDVI Value: {ndvi_value:.4f}", normal_style))
        interp_lines = interpretation.split('\n')
        for line in interp_lines:
            story.append(Paragraph(line, normal_style))
            story.append(Spacer(1, 6))
        story.append(Spacer(1, 12))
        story.append(Paragraph("Detailed Analysis", heading_style))
        story.append(Paragraph("NDVI (Normalized Difference Vegetation Index) measures vegetation health by comparing near-infrared and red light reflectance. Values range from -1 to 1:", normal_style))
        story.append(Paragraph("- >0.6: High vegetation density, healthy ecosystems.", normal_style))
        story.append(Paragraph("- 0.3-0.6: Moderate vegetation, balanced conditions.", normal_style))
        story.append(Paragraph("- 0.1-0.3: Low vegetation, possible stress or sparse cover.", normal_style))
        story.append(Paragraph("- <0.1: Minimal vegetation, urban, water, or barren land.", normal_style))
        story.append(Spacer(1, 12))

        # New Recommendations Section
        story.append(Paragraph("Best Recommendations", heading_style))
        story.append(Spacer(1, 12))

        if ndvi_value > 0.6:
            recs = [
                "✅ Excellent vegetation health!",
                "💡 Maintain current irrigation schedule.",
                "💡 Monitor for pests and diseases regularly.",
                "💡 Suitable for: All crops including rice, wheat, sugarcane.",
                "💡 Consider crop rotation for sustainability."
            ]
        elif ndvi_value > 0.3:
            recs = [
                "✅ Good vegetation condition.",
                "💡 Apply balanced NPK fertilizers.",
                "💡 Implement weed control measures.",
                "💡 Suitable for: Most field crops like maize, soybean.",
                "💡 Test soil pH and nutrients."
            ]
        elif ndvi_value > 0.1:
            recs = [
                "⚠️ Vegetation under stress.",
                "💧 Increase irrigation frequency.",
                "💡 Conduct soil testing for nutrients.",
                "💡 Plant drought-resistant varieties.",
                "💡 Apply organic matter/compost."
            ]
        else:
            recs = [
                "🚨 Critical low vegetation!",
                "🚨 Emergency irrigation required.",
                "💡 Soil amendment with lime/gypsum.",
                "🌱 Re-vegetation with fast-growing cover crops.",
                "📞 Consult local agriculture expert immediately."
            ]

        for rec in recs:
            story.append(Paragraph(rec, normal_style))
            story.append(Spacer(1, 8))

        story.append(Spacer(1, 12))
        if img_buffer:
            story.append(RLImage(img_buffer, width=img_width, height=img_height))
        else:
            story.append(Paragraph("Image could not be loaded.", normal_style))
        story.append(PageBreak())

        doc.build(story)
        buffer.seek(0)

        pdf_path = os.path.join('reports', f'ndvi_report_{lat}_{lon}.pdf')
        with open(pdf_path, 'wb') as f:
            f.write(buffer.getvalue())

        return send_file(pdf_path, as_attachment=True, download_name='ndvi_report.pdf')
    except Exception as e:
        return jsonify({"error": "PDF generation failed."}), 500

@app.route('/export_csv', methods=['POST'])
@login_required
def export_csv():
    try:
        data = request.json
        lat = float(data['lat'])
        lon = float(data['lon'])
        ndvi_value = float(data['ndvi'])
        interpretation = data['interpretation']

        output = StringIO()
        writer = csv.writer(output)
        writer.writerow(['Latitude', 'Longitude', 'NDVI Value', 'Interpretation'])
        writer.writerow([lat, lon, ndvi_value, interpretation])

        output.seek(0)
        return Response(output.getvalue(), mimetype='text/csv', headers={"Content-Disposition": "attachment;filename=ndvi_data.csv"})
    except Exception as e:
        return jsonify({"error": "CSV export failed."}), 500

@app.route('/predict_ndvi', methods=['POST'])
@login_required
def predict_ndvi():
    if model is None:
        return jsonify({'error': 'Prediction model not available. Check historical data.'})
    data = request.json
    lat, lon = data.get('lat'), data.get('lon')
    if not lat or not lon:
        return jsonify({'error': 'Latitude and longitude required.'})
    next_day = len(df) + 1
    prediction = model.predict([[next_day]])[0]
    prediction = max(0, min(1, prediction))
    return jsonify({'prediction': round(prediction, 4), 'confidence': 0.85})

if __name__ == '__main__':
    with app.app_context():
        db.create_all()
    if not os.path.exists('reports'):
        os.makedirs('reports')
    app.run(debug=True)