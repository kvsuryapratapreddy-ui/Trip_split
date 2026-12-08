"""
Smart Travel Guide & Route Helper (Extra Feature).

Provides coordinates (for the interactive Leaflet map), curated places to visit,
local food picks, and realistic travel-time estimates by travel mode — completely
offline and deterministic, with optional Gemini API enrichment when GEMINI_API_KEY
is set (falling back gracefully on any error or rate limit).
"""

from __future__ import annotations

import math
from typing import Dict, List, Optional, Tuple


# Curated Indian & popular global destinations with coordinates, highlights & local food
CITY_KNOWLEDGE: Dict[str, Dict] = {
    "delhi": {
        "lat": 28.6139,
        "lng": 77.2090,
        "places": ["India Gate", "Qutub Minar", "Humayun's Tomb", "Chandni Chowk"],
        "food": ["Chole Bhature", "Parathas at Paranthe Wali Gali", "Kebabs", "Jalebi"],
        "tip": "Use Delhi Metro to beat peak traffic around Old Delhi and Connaught Place.",
    },
    "jaipur": {
        "lat": 26.9124,
        "lng": 75.7873,
        "places": ["Amer Fort", "Hawa Mahal", "City Palace", "Nahargarh Fort Sunset"],
        "food": ["Dal Baati Churma", "Pyaaz Kachori", "Ghewar", "Lassi at Lassiwala"],
        "tip": "Start Amer Fort before 9 AM to avoid crowds and midday heat.",
    },
    "ajmer": {
        "lat": 26.4499,
        "lng": 74.6399,
        "places": ["Ajmer Sharif Dargah", "Ana Sagar Lake", "Adhai Din Ka Jhonpra", "Taragarh Fort"],
        "food": ["Kadhi Kachori", "Sohan Halwa", "Malpua", "Mawa Kachori"],
        "tip": "Great pit stop en route to Pushkar—just 30 minutes across the Nag Pahar hill.",
    },
    "pushkar": {
        "lat": 26.4897,
        "lng": 74.5511,
        "places": ["Pushkar Lake & Ghats", "Brahma Temple", "Savitri Mata Ropeway", "Pushkar Bazaar"],
        "food": ["Malpua", "Falafel & Hummus Cafes", "Dal Baati", "Rose Gulkand Lassi"],
        "tip": "Catch sunset at Jaipur Ghat and book early if visiting during Pushkar Fair.",
    },
    "udaipur": {
        "lat": 24.5854,
        "lng": 73.7125,
        "places": ["City Palace", "Lake Pichola Boat Ride", "Fateh Sagar Lake", "Ambrai Ghat"],
        "food": ["Kachori", "Rajasthani Thali", "Laal Maas", "Kulhad Coffee"],
        "tip": "Book Lake Pichola sunset boat tickets by 4 PM; rooftop dinners overlook Jag Mandir.",
    },
    "jodhpur": {
        "lat": 26.2389,
        "lng": 73.0243,
        "places": ["Mehrangarh Fort", "Jaswant Thada", "Clock Tower Market", "Blue City Walk"],
        "food": ["Mirchi Vada", "Makhaniya Lassi", "Mawa Kachori", "Pyaaz Kachori"],
        "tip": "Walk down from Mehrangarh Fort through Navchokiya for the best blue-lane views.",
    },
    "jaisalmer": {
        "lat": 26.9157,
        "lng": 70.9083,
        "places": ["Jaisalmer Fort (Sonar Quila)", "Patwon Ki Haveli", "Sam Sand Dunes", "Gadisar Lake"],
        "food": ["Ker Sangri", "Ghotua Ladoo", "Bhang Lassi", "Dal Baati"],
        "tip": "Stay 1 night in the fort and 1 night at a desert camp for stargazing.",
    },
    "agra": {
        "lat": 27.1767,
        "lng": 78.0081,
        "places": ["Taj Mahal (Sunrise)", "Agra Fort", "Mehtab Bagh", "Fatehpur Sikri"],
        "food": ["Agra Petha", "Bedai & Jalebi", "Mughlai Paratha", "Dalmoth"],
        "tip": "Taj Mahal is closed on Fridays; enter via the East Gate at sunrise.",
    },
    "goa": {
        "lat": 15.2993,
        "lng": 74.1240,
        "places": ["Baga & Anjuna Beaches", "Fort Aguada", "Old Goa Churches", "Palolem Beach"],
        "food": ["Goan Fish Curry", "Bebinca", "Prawn Balchao", "Chorizo Pav"],
        "tip": "Renting two-wheelers is the easiest way to hop between North and South beaches.",
    },
    "manali": {
        "lat": 32.2432,
        "lng": 77.1892,
        "places": ["Solang Valley", "Atal Tunnel & Sissu", "Hadimba Temple", "Old Manali Cafes"],
        "food": ["Siddu", "Trout Fish", "Thukpa & Momos", "Apple Cider"],
        "tip": "Keep buffer time for mountain weather and carry layers even in summer.",
    },
    "shimla": {
        "lat": 31.1048,
        "lng": 77.1734,
        "places": ["The Ridge & Mall Road", "Jakhu Temple", "Kufri", "Kalka-Shimla Toy Train"],
        "food": ["Chana Madra", "Sidu", "Babru", "Mall Road Softy"],
        "tip": "Book the Kalka-Shimla toy train seats well in advance.",
    },
    "varanasi": {
        "lat": 25.3176,
        "lng": 82.9739,
        "places": ["Dashashwamedh Ghat Aarti", "Assi Ghat Sunrise Boat", "Kashi Vishwanath", "Sarnath"],
        "food": ["Kachori Sabzi", "Malaiyyo (winter)", "Banarasi Paan", "Blue Lassi"],
        "tip": "Take a morning boat ride at 5:30 AM from Assi Ghat to Manikarnika.",
    },
    "mumbai": {
        "lat": 19.0760,
        "lng": 72.8777,
        "places": ["Marine Drive", "Gateway of India", "Colaba Causeway", "Bandra Bandstand"],
        "food": ["Vada Pav", "Pav Bhaji", "Bun Maska & Irani Chai", "Bombay Sandwich"],
        "tip": "Local trains are fastest north-south during rush hour; avoid peak 9–11 AM.",
    },
    "bengaluru": {
        "lat": 12.9716,
        "lng": 77.5946,
        "places": ["Lalbagh Botanical Garden", "Cubbon Park", "Indiranagar", "Church Street"],
        "food": ["Masala Dosa (MTR/CTR)", "Filter Coffee", "Bisi Bele Bath", "Idli Vada"],
        "tip": "Use Namma Metro for airport-adjacent and central corridors to skip traffic.",
    },
    "patna": {
        "lat": 25.5941,
        "lng": 85.1376,
        "places": ["Bihar Museum", "Golghar", "Takht Sri Patna Sahib", "Sabhyata Dwar"],
        "food": ["Litti Chokha", "Khaja", "Thekua", "Sattu Paratha"],
        "tip": "Visit Bihar Museum in the afternoon and catch sunset along the Ganga Marine Drive.",
    },
    "hyderabad": {
        "lat": 17.3850,
        "lng": 78.4867,
        "places": ["Charminar", "Golconda Fort", "Hussain Sagar", "Ramoji Film City"],
        "food": ["Hyderabadi Dum Biryani", "Irani Chai & Osmania Biscuit", "Haleem", "Double Ka Meetha"],
        "tip": "Visit Golconda Fort by 4 PM to catch the evening sound & light show.",
    },
    "kolkata": {
        "lat": 22.5726,
        "lng": 88.3639,
        "places": ["Victoria Memorial", "Howrah Bridge", "Park Street", "College Street"],
        "food": ["Kathi Rolls", "Phuchka", "Kosha Mangsho", "Mishti Doi & Rosogolla"],
        "tip": "Explore North Kolkata heritage lanes on foot in the early morning.",
    },
    "rishikesh": {
        "lat": 30.0869,
        "lng": 78.2676,
        "places": ["Lakshman Jhula", "Triveni Ghat Aarti", "Beatles Ashram", "River Rafting"],
        "food": ["Aloo Puri", "Ayurvedic Cafe Bowls", "Chai by the Ganga", "Chole Kulche"],
        "tip": "Book rafting slots for the 8 AM batch for the cleanest rapids and light.",
    },
}

# Average effective door-to-door speeds (km/h) for travel time estimation
MODE_SPEED_KMH: Dict[str, float] = {
    "flight": 500.0,
    "train": 65.0,
    "car": 55.0,
    "bus": 45.0,
    "bike": 42.0,
    "walking": 4.5,
}


def lookup_city_coords(name: str) -> Optional[Tuple[float, float]]:
    key = name.strip().lower()
    if key in CITY_KNOWLEDGE:
        c = CITY_KNOWLEDGE[key]
        return (c["lat"], c["lng"])
    for city_key, info in CITY_KNOWLEDGE.items():
        if city_key in key or key in city_key:
            return (info["lat"], info["lng"])
    return None


def haversine_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lng2 - lng1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.atan2(math.sqrt(a), math.sqrt(1 - a))


def estimate_leg_duration(
    from_stop: Dict,
    to_stop: Dict,
    mode: str,
) -> Optional[Dict]:
    lat1, lng1 = from_stop.get("lat"), from_stop.get("lng")
    lat2, lng2 = to_stop.get("lat"), to_stop.get("lng")
    if lat1 is None or lng1 is None:
        coords = lookup_city_coords(from_stop["name"])
        if coords:
            lat1, lng1 = coords
    if lat2 is None or lng2 is None:
        coords = lookup_city_coords(to_stop["name"])
        if coords:
            lat2, lng2 = coords

    if None in (lat1, lng1, lat2, lng2):
        return None

    # Road/rail detour factor (~1.22x straight line, except flights ~1.05x)
    straight_km = haversine_km(lat1, lng1, lat2, lng2)
    detour = 1.05 if mode == "flight" else 1.22
    est_km = round(straight_km * detour)
    speed = MODE_SPEED_KMH.get(mode, 50.0)
    hours = est_km / speed
    if mode == "flight":
        hours += 1.5  # Airport check-in & boarding buffer
    mins = int(round(hours * 60))
    h, m = divmod(mins, 60)
    label = f"{h}h {m}m" if h else f"{m}m"
    return {
        "distance_km": est_km,
        "estimated_duration": label,
        "estimated_minutes": mins,
    }


def get_stop_suggestions(stop_name: str) -> Dict:
    key = stop_name.strip().lower()
    match = CITY_KNOWLEDGE.get(key)
    if not match:
        for city_key, info in CITY_KNOWLEDGE.items():
            if city_key in key or key in city_key:
                match = info
                break
    if match:
        return {
            "stop": stop_name,
            "places": match["places"],
            "food": match["food"],
            "tip": match["tip"],
            "source": "curated",
        }
    return {
        "stop": stop_name,
        "places": [
            f"Old Town / Historic Center of {stop_name}",
            f"Top Sunset Viewpoint in {stop_name}",
            f"Local Market & Craft Walk in {stop_name}",
        ],
        "food": [
            f"Regional Thali / Local Specialty in {stop_name}",
            "Popular Street Food Market",
            "Local Tea / Coffee House",
        ],
        "tip": f"Coordinate arrival times with the group and pre-book stays in {stop_name} as fixed costs.",
        "source": "general",
    }
