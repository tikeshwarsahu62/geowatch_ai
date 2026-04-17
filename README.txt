
GeoWatch AI - Satellite Area NDVI Monitoring System

SETUP STEPS:

1. Install requirements:
   pip install -r requirements.txt

2. Authenticate Google Earth Engine:
   earthengine authenticate

3. Run the project:
   python app.py

4. Open browser:
   http://127.0.0.1:5000

Enter Latitude & Longitude to analyze vegetation (NDVI).

1️⃣ RGB (Natural Color) Image kya hoti hai?
📷 RGB = Red + Green + Blue

Isme satellite image ko waise hi dikhaya jaata hai jaise human eyes dekhti hain.

Kaun se bands use hote hain?

Red (B4)

Green (B3)

Blue (B2)

Ye teen colors milkar natural photo banate hain.

Isme kya dikhta hai?

Ped paudhe → Hara

Mitti → Bhura

Pani → Neela

Shehar → Grey

👉 Matlab ye normal photo jaisa hota hai.

🎓 Viva line:
"RGB image natural color representation hoti hai jo human eye ke vision ke similar hoti hai."

2️⃣ NDVI Map kya hota hai?
🌿 NDVI = Vegetation Health Map

NDVI vegetation ki sehat batata hai.

Formula:

NDVI = (NIR - RED) / (NIR + RED)

Healthy plants NIR ko zyada reflect karte hain

Red light ko absorb karte hain

Color Interpretation:

Dark Green → Healthy vegetation

Light Green → Moderate vegetation

Yellow/Brown → Dry land

Blue → Water

👉 NDVI sirf plants ki health check karta hai.

🎓 Viva line:
"NDVI vegetation health measure karta hai aur healthy plants ko high value deta hai."

3️⃣ False Color Composite (NIR-R-G) kya hota hai?
🌈 False Color Image

Isme natural color use nahi hote.

Bands use hote hain:

NIR → Red channel me

Red → Green channel me

Green → Blue channel me

Isliye image ka color natural nahi hota.

Isme kya dikhta hai?

Healthy vegetation → Bright Red 🔴

Water → Dark Blue/Black

Urban area → Light color

👉 Vegetation clearly highlight ho jaati hai.

🎓 Viva line:
"False color composite me NIR band ko red channel me assign kiya jaata hai jisse vegetation bright red dikhti hai."

🔥 Simple Difference
Type	Kya Dikhata Hai	Purpose
RGB	Normal photo	Real world view
NDVI	Vegetation health	Analysis
False Color	Vegetation highlight	Clear detection
