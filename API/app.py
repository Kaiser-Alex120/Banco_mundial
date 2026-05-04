"""
FRED API Backend Server
Servidor Flask para manejar las peticiones a FRED API de forma segura
"""

from flask import Flask, render_template, request, jsonify, send_file
from flask_cors import CORS
import requests
import json
import os
from datetime import datetime, timedelta
import io
import csv
import sys
import pandas as pd

# Importar módulo BCRP
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)) + '/..')
try:
    from bcrp_fetch import bcrp_fetch, bcrp_available_series, bcrp_search, bcrp_metadata_url, BCRP_CATALOG
    BCRP_AVAILABLE = True
except ImportError:
    BCRP_AVAILABLE = False
    print("⚠️  Módulo bcrp_fetch no disponible")

app = Flask(__name__, static_folder='..', template_folder='..')
CORS(app, resources={
    r"/api/*": {"origins": "*", "methods": ["GET", "POST", "OPTIONS"]},
    r"/bcrp/*": {"origins": "*", "methods": ["GET", "POST", "OPTIONS"]},
    r"/bcrp.html": {"origins": "*", "methods": ["GET", "POST", "OPTIONS"]}
})

# ════════════════════════════════════════════════════════════════════════════
# CONFIGURACIÓN
# ════════════════════════════════════════════════════════════════════════════

FRED_API_BASE = "https://api.stlouisfed.org/fred"
API_KEY = os.environ.get('FRED_API_KEY', 'e40152590bdff2043e93f5733232c777')  # Tu key


# ════════════════════════════════════════════════════════════════════════════
# RUTAS PRINCIPALES
# ════════════════════════════════════════════════════════════════════════════

@app.route('/')
def index():
    """Sirve el HTML principal"""
    return send_file('../main.html')


@app.route('/bcrp.html')
def bcrp():
    """Sirve la interfaz BCRP"""
    return send_file('../bcrp.html')


@app.route('/api/bcrp/<series_id>', methods=['POST'])
def get_bcrp_data(series_id):
    """
    Obtiene datos de una serie del BCRP
    
    POST body:
    {
        "start_date": "YYYY-MM",
        "end_date": "YYYY-MM"
    }
    """
    try:
        data = request.json or {}
        start_date = data.get('start_date', '2025-01')
        end_date = data.get('end_date', '2026-05')
        
        # Validar formato YYYY-MM
        if not all(len(d) == 7 and d[4] == '-' for d in [start_date, end_date]):
            return jsonify({'error': 'Formato de fecha debe ser YYYY-MM'}), 400
        
        # Construir URL de BCRP
        url = f"https://estadisticas.bcrp.gob.pe/estadisticas/series/api/{series_id}/json/{start_date}/{end_date}/ing"
        
        # Hacer petición a BCRP
        r = requests.get(url, timeout=30)
        
        if r.status_code != 200:
            return jsonify({'error': f'Error en BCRP API: {r.status_code}'}), r.status_code
        
        result = r.json()
        return jsonify(result)
        
    except requests.Timeout:
        return jsonify({'error': 'Timeout conectando a BCRP'}), 504
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@app.route('/api/bcrp/fetch-multiple', methods=['POST'])
def fetch_bcrp_multiple():
    """
    Endpoint para extraer múltiples series del BCRP usando el módulo bcrp_fetch
    
    POST body:
    {
        "series": ["PN01273PM", "PN01277PM"],
        "fecha_inicio": "2023-01",
        "fecha_fin": "2025-12",
        "nombres": ["IPC", "IPC_Core"]
    }
    """
    if not BCRP_AVAILABLE:
        return jsonify({'error': 'Módulo BCRP no disponible en el servidor'}), 500
    
    try:
        data = request.json or {}
        series = data.get('series', [])
        fecha_inicio = data.get('fecha_inicio', '2020-01')
        fecha_fin = data.get('fecha_fin', '2025-12')
        nombres = data.get('nombres', None)
        
        if not series:
            return jsonify({'error': 'Parámetro "series" requerido'}), 400
        
        # Extraer datos usando el módulo
        df = bcrp_fetch(
            series=series,
            fecha_inicio=fecha_inicio,
            fecha_fin=fecha_fin,
            nombres=nombres,
            verbose=False
        )
        
        # Convertir DataFrame a JSON
        result = {
            'success': True,
            'data': df.to_dict('index'),
            'columns': list(df.columns),
            'index': [str(idx) for idx in df.index],
            'shape': df.shape,
            'info': f'{df.shape[0]} observaciones × {df.shape[1]} series'
        }
        
        return jsonify(result)
        
    except Exception as e:
        return jsonify({'error': str(e), 'type': type(e).__name__}), 400


@app.route('/api/bcrp/available', methods=['GET'])
def get_available_series():
    """Retorna la lista de series disponibles del BCRP"""
    if not BCRP_AVAILABLE:
        return jsonify({'error': 'Módulo BCRP no disponible'}), 500
    
    try:
        series_df = bcrp_available_series()
        return jsonify({
            'success': True,
            'total': len(series_df),
            'series': series_df.to_dict('records')
        })
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@app.route('/api/bcrp/search', methods=['POST'])
def search_bcrp_series():
    """
    Busca series del BCRP por palabra clave
    
    POST body:
    {
        "keyword": "IPC"
    }
    """
    if not BCRP_AVAILABLE:
        return jsonify({'error': 'Módulo BCRP no disponible'}), 500
    
    try:
        data = request.json or {}
        keyword = data.get('keyword', '')
        
        if not keyword:
            return jsonify({'error': 'Parámetro "keyword" requerido'}), 400
        
        results_df = bcrp_search(keyword)
        return jsonify({
            'success': True,
            'keyword': keyword,
            'results': len(results_df),
            'series': results_df.to_dict('records')
        })
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@app.route('/api/bcrp/metadata', methods=['GET'])
def get_bcrp_metadata():
    """Retorna las URLs de metadata del BCRP"""
    try:
        return jsonify({
            'catalog_url': bcrp_metadata_url(),
            'info': 'Catálogo completo de series económicas del BCRP'
        })
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@app.route('/api/bcrp/catalog', methods=['GET'])
def get_bcrp_catalog():
    """Retorna el catálogo completo del BCRP"""
    try:
        catalog_data = []
        for code, info in BCRP_CATALOG.items():
            catalog_data.append({
                'code': code,
                'name': info.get('name'),
                'description': info.get('description'),
                'frequency': info.get('freq'),
                'metadata_url': bcrp_metadata_url(code)
            })
        
        return jsonify({
            'success': True,
            'total': len(catalog_data),
            'catalog': catalog_data
        })
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@app.route('/api/validate-key', methods=['POST'])
def validate_key():
    """Valida la API key proporcionada"""
    data = request.json
    key = data.get('api_key', '').strip()
    
    if not key:
        return jsonify({'valid': False, 'error': 'API key requerida'}), 400
    
    try:
        # Prueba de conexión con una serie simple
        url = f"{FRED_API_BASE}/series/observations?series_id=FEDFUNDS&api_key={key}&file_type=json&limit=1"
        r = requests.get(url, timeout=10)
        data_resp = r.json()
        
        if 'observations' in data_resp:
            return jsonify({'valid': True, 'message': 'API key válida'})
        else:
            return jsonify({'valid': False, 'error': 'API key inválida'}), 401
    except Exception as e:
        return jsonify({'valid': False, 'error': str(e)}), 500


@app.route('/api/series/<series_id>', methods=['POST'])
def get_series_data(series_id):
    """
    Obtiene datos de una serie FRED
    
    POST body:
    {
        "api_key": "tu_key",
        "observation_start": "YYYY-MM-DD",
        "observation_end": "YYYY-MM-DD",
        "limit": 500,
        "sort_order": "asc"
    }
    """
    data = request.json
    api_key = data.get('api_key', '').strip()
    
    if not api_key:
        return jsonify({'error': 'API key requerida'}), 400
    
    if not series_id or not series_id.isalnum():
        return jsonify({'error': 'Series ID inválida'}), 400
    
    try:
        # Construir URL con parámetros
        params = {
            'series_id': series_id,
            'api_key': api_key,
            'file_type': 'json',
            'sort_order': data.get('sort_order', 'asc'),
            'limit': min(int(data.get('limit', 500)), 100000)  # Max 100k observaciones
        }
        
        if data.get('observation_start'):
            params['observation_start'] = data['observation_start']
        if data.get('observation_end'):
            params['observation_end'] = data['observation_end']
        
        url = f"{FRED_API_BASE}/series/observations"
        r = requests.get(url, params=params, timeout=30)
        
        if r.status_code != 200:
            return jsonify({'error': 'Error en FRED API', 'details': r.text}), r.status_code
        
        result = r.json()
        
        # Si hay error en respuesta FRED
        if 'error_code' in result:
            return jsonify({'error': result.get('error_message', 'Error desconocido')}), 400
        
        return jsonify(result)
        
    except requests.Timeout:
        return jsonify({'error': 'Timeout conectando a FRED'}), 504
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@app.route('/api/series/search', methods=['POST'])
def search_series():
    """
    Busca series en FRED
    
    POST body:
    {
        "api_key": "tu_key",
        "search_text": "unemployment",
        "limit": 100
    }
    """
    data = request.json
    api_key = data.get('api_key', '').strip()
    search_text = data.get('search_text', '').strip()
    
    if not api_key or not search_text:
        return jsonify({'error': 'API key y search_text requeridos'}), 400
    
    try:
        url = f"{FRED_API_BASE}/series/search"
        params = {
            'search_text': search_text,
            'api_key': api_key,
            'file_type': 'json',
            'limit': min(int(data.get('limit', 100)), 1000)
        }
        
        r = requests.get(url, params=params, timeout=30)
        if r.status_code != 200:
            return jsonify({'error': 'Error en FRED API'}), r.status_code
        
        return jsonify(r.json())
        
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@app.route('/api/export-csv', methods=['POST'])
def export_csv():
    """
    Exporta datos a CSV
    
    POST body:
    {
        "series_id": "UNRATE",
        "series_name": "Tasa Desempleo",
        "data": [{"date": "2024-01-01", "value": "3.7"}, ...]
    }
    """
    data = request.json
    series_id = data.get('series_id', 'data')
    series_name = data.get('series_name', 'Series')
    observations = data.get('data', [])
    
    if not observations:
        return jsonify({'error': 'Sin datos para exportar'}), 400
    
    try:
        # Crear CSV en memoria
        output = io.StringIO()
        writer = csv.DictWriter(output, fieldnames=['Fecha', 'Valor'])
        writer.writeheader()
        
        for obs in observations:
            writer.writerow({
                'Fecha': obs.get('date', ''),
                'Valor': obs.get('value', '')
            })
        
        # Convertir a bytes
        csv_bytes = output.getvalue().encode('utf-8-sig')
        
        return send_file(
            io.BytesIO(csv_bytes),
            mimetype='text/csv',
            as_attachment=True,
            download_name=f"{series_id}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.csv"
        )
        
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@app.route('/health', methods=['GET'])
def health():
    """Health check"""
    return jsonify({'status': 'ok', 'timestamp': datetime.now().isoformat()})


# ════════════════════════════════════════════════════════════════════════════
# MANEJO DE ERRORES
# ════════════════════════════════════════════════════════════════════════════

@app.errorhandler(404)
def not_found(error):
    return jsonify({'error': 'Ruta no encontrada'}), 404


@app.errorhandler(500)
def server_error(error):
    return jsonify({'error': 'Error interno del servidor'}), 500


# ════════════════════════════════════════════════════════════════════════════
# EJECUCIÓN
# ════════════════════════════════════════════════════════════════════════════

if __name__ == '__main__':
    print("🚀 Servidor FRED API iniciado")
    print(f"📡 API Key: {API_KEY[:10]}...{API_KEY[-5:]}")
    print("🌐 Abierto en: http://localhost:5000")
    print("⚠️  No compartir la API key!")
    app.run(debug=True, host='0.0.0.0', port=5000)
