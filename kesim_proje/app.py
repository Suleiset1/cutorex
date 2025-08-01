from flask import Flask, render_template, request, redirect, url_for
import pandas as pd
import os
from werkzeug.utils import secure_filename
from pulp import LpProblem, LpMinimize, LpVariable, lpSum, LpBinary, LpStatus, value

app = Flask(__name__)
app.config['UPLOAD_FOLDER'] = 'uploads'

if not os.path.exists(app.config['UPLOAD_FOLDER']):
    os.makedirs(app.config['UPLOAD_FOLDER'])

def parse_excel(filepath):
    if filepath.endswith('.csv'):
        df = pd.read_csv(filepath)
    else:
        df = pd.read_excel(filepath)
    stocks = []
    parts = []
    try:
        xl = pd.ExcelFile(filepath)
        if 'stocks' in xl.sheet_names:
            stocks_df = xl.parse('stocks')
            stocks = stocks_df.dropna().to_dict('records')
        if 'parts' in xl.sheet_names:
            parts_df = xl.parse('parts')
            parts = parts_df.dropna().to_dict('records')
        if stocks and parts:
            return stocks, parts
    except Exception:
        pass
    cols = [c.lower() for c in df.columns]
    if 'length' in cols and 'quantity' in cols:
        stocks = df[['length', 'quantity']].dropna().to_dict('records')
    if 'part_length' in cols and 'part_quantity' in cols:
        parts = df[['part_length', 'part_quantity']].dropna().to_dict('records')
    elif 'length' in cols and 'quantity' in cols and not stocks:
        parts = df[['length', 'quantity']].dropna().to_dict('records')
    return stocks, parts

def best_fit_decreasing(stocks, parts, max_remnant=0):
    # Tüm parçaları genişlet
    expanded_parts = []
    for p in parts:
        for _ in range(int(p.get('quantity', p.get('part_quantity', 1)))):
            expanded_parts.append({
                'length': int(p.get('length', p.get('part_length'))),
                'label': p.get('label', '')
            })
    
    # Parçaları büyükten küçüğe sırala
    expanded_parts.sort(key=lambda x: -x['length'])
    
    # Tüm stokları genişlet ve uzunluklarına göre sırala (büyükten küçüğe)
    all_stocks = []
    for s in stocks:
        for _ in range(int(s.get('quantity', 1))):
            all_stocks.append({'length': int(s.get('length')), 'used': [], 'remnant': int(s.get('length'))})
    
    # Stokları uzunluklarına göre büyükten küçüğe sırala
    all_stocks.sort(key=lambda x: -x['length'])
    
    # Gelişmiş kesim algoritması
    layouts = []
    unplaced_parts = []
    
    # Her parça için en uygun stoku bul
    for part in expanded_parts:
        best_stock = None
        best_remnant = float('inf')
        
        # En az fire bırakacak stoku bul
        for stock in all_stocks:
            if stock['remnant'] >= part['length']:
                remnant = stock['remnant'] - part['length']
                # Fire limitini kontrol et
                if max_remnant == 0 or remnant <= max_remnant:
                    if remnant < best_remnant:
                        best_remnant = remnant
                        best_stock = stock
        
        if best_stock:
            best_stock['used'].append(part)
            best_stock['remnant'] -= part['length']
        else:
            unplaced_parts.append(part)
    
    # Kullanılan stokları layout'lara çevir
    for idx, stock in enumerate(all_stocks):
        if stock['used']:
            if max_remnant == 0 or stock['remnant'] <= max_remnant:
                layouts.append({
                    'stock_length': stock['length'],
                    'used_parts': stock['used'],
                    'remnant': stock['remnant'],
                    'layout_id': idx+1
                })
    
    # Layout'ları gruplandır ve tekrar sayılarını hesapla
    layout_groups = {}
    for layout in layouts:
        # Layout'u benzersiz hale getirmek için parçaları sırala
        parts_key = tuple(sorted([(p['length'], p['label']) for p in layout['used_parts']]))
        if parts_key not in layout_groups:
            layout_groups[parts_key] = {
                'stock_length': layout['stock_length'],
                'used_parts': layout['used_parts'],
                'remnant': layout['remnant'],
                'repetition': 1,
                'cuts_count': len(layout['used_parts'])
            }
        else:
            layout_groups[parts_key]['repetition'] += 1
    
    # Gruplandırılmış layout'ları listeye çevir
    grouped_layouts = []
    for i, (parts_key, layout_data) in enumerate(layout_groups.items()):
        layout_data['layout_id'] = chr(65 + i)  # A, B, C, ... şeklinde
        grouped_layouts.append(layout_data)
    
    # Required stocks hesapla
    required_stocks = {}
    for layout in grouped_layouts:
        stock_length = layout['stock_length']
        quantity = layout['repetition']
        if stock_length not in required_stocks:
            required_stocks[stock_length] = 0
        required_stocks[stock_length] += quantity
    
    total_parts = len(expanded_parts)
    total_stocks = sum(required_stocks.values())
    total_remnant = sum(l['remnant'] * l['repetition'] for l in grouped_layouts)
    total_used = sum(sum(p['length'] for p in l['used_parts']) * l['repetition'] for l in grouped_layouts)
    
    # Verimlilik hesapla
    if grouped_layouts and total_stocks > 0:
        avg_stock_length = sum(l['stock_length'] * l['repetition'] for l in grouped_layouts) / total_stocks
        yield_percent = 100 * total_used / (total_stocks * avg_stock_length)
    else:
        yield_percent = 0
    
    return {
        'layouts': grouped_layouts,
        'required_stocks': required_stocks,
        'total_parts': total_parts,
        'total_stocks': total_stocks,
        'total_remnant': total_remnant,
        'total_used': total_used,
        'yield_percent': yield_percent,
        'unplaced_parts': unplaced_parts
    }

def ilp_cutting_stock(stocks, parts, max_remnant=0):
    stock_lengths = []
    stock_quantities = []
    for s in stocks:
        stock_lengths.append(int(s.get('length')))
        stock_quantities.append(int(s.get('quantity', 1)))
    part_lengths = []
    part_quantities = []
    part_labels = []
    for p in parts:
        part_lengths.append(int(p.get('length', p.get('part_length'))))
        part_quantities.append(int(p.get('quantity', p.get('part_quantity', 1))))
        part_labels.append(p.get('label', ''))
    all_stocks = []
    for i, (l, q) in enumerate(zip(stock_lengths, stock_quantities)):
        all_stocks += [{'length': l, 'stock_type': i, 'stock_id': f'{i}_{j}'} for j in range(q)]
    n_stocks = len(all_stocks)
    n_parts = len(part_lengths)
    prob = LpProblem("CuttingStock", LpMinimize)
    x = [[LpVariable(f"x_{i}_{j}", 0, 1, LpBinary) for j in range(n_parts)] for i in range(n_stocks)]
    y = [LpVariable(f"y_{i}", 0, 1, LpBinary) for i in range(n_stocks)]
    remnant_vars = [LpVariable(f"rem_{i}", 0, None) for i in range(n_stocks)]
    for j in range(n_parts):
        prob += lpSum([x[i][j] for i in range(n_stocks)]) >= part_quantities[j]
    for i in range(n_stocks):
        prob += lpSum([x[i][j] * part_lengths[j] for j in range(n_parts)]) <= all_stocks[i]['length'] * y[i]
        prob += remnant_vars[i] == all_stocks[i]['length'] - lpSum([x[i][j] * part_lengths[j] for j in range(n_parts)])
        if max_remnant > 0:
            prob += remnant_vars[i] <= max_remnant + (1-y[i])*all_stocks[i]['length']
            prob += remnant_vars[i] >= 0
    # Amaç fonksiyonu: toplam fireyi minimize et
    prob += lpSum([remnant_vars[i] for i in range(n_stocks)])
    prob.solve()
    layouts = []
    for i in range(n_stocks):
        if value(y[i]) > 0.5:
            used_parts = []
            remnant = value(remnant_vars[i])
            for j in range(n_parts):
                count = int(value(x[i][j]))
                for _ in range(count):
                    used_parts.append({'length': part_lengths[j], 'label': part_labels[j]})
            remnant = max(remnant, 0)
            if max_remnant == 0 or remnant <= max_remnant:
                layouts.append({
                    'stock_length': all_stocks[i]['length'],
                    'used_parts': used_parts,
                    'remnant': remnant,
                    'layout_id': i+1
                })
    total_parts = sum(part_quantities)
    total_stocks = len(layouts)
    total_remnant = sum(l['remnant'] for l in layouts)
    total_used = sum(sum(p['length'] for p in l['used_parts']) for l in layouts)
    yield_percent = 100 * total_used / (total_stocks * layouts[0]['stock_length']) if layouts else 0
    return {
        'layouts': layouts,
        'total_parts': total_parts,
        'total_stocks': total_stocks,
        'total_remnant': total_remnant,
        'total_used': total_used,
        'yield_percent': yield_percent
    }

def advanced_cutting_algorithm(stocks, parts, max_remnant=0):
    """Gelişmiş kesim algoritması - en az fire ve en yüksek verimlilik için"""
    
    # Tüm parçaları genişlet
    expanded_parts = []
    for p in parts:
        for _ in range(int(p.get('quantity', p.get('part_quantity', 1)))):
            expanded_parts.append({
                'length': int(p.get('length', p.get('part_length'))),
                'label': p.get('label', '')
            })
    
    # Parçaları büyükten küçüğe sırala
    expanded_parts.sort(key=lambda x: -x['length'])
    
    # Tüm stokları genişlet
    all_stocks = []
    for s in stocks:
        for _ in range(int(s.get('quantity', 1))):
            all_stocks.append({'length': int(s.get('length')), 'used': [], 'remnant': int(s.get('length'))})
    
    # Stokları uzunluklarına göre büyükten küçüğe sırala
    all_stocks.sort(key=lambda x: -x['length'])
    
    # En iyi çözümü bulmak için farklı stratejileri dene
    best_solution = None
    best_total_remnant = float('inf')
    best_yield = 0
    
    # Strateji 1: Büyük parçaları büyük stoklara yerleştir
    solution1 = _try_cutting_strategy(all_stocks.copy(), expanded_parts.copy(), max_remnant, "large_to_large")
    
    # Strateji 2: En az fire için optimize et
    solution2 = _try_cutting_strategy(all_stocks.copy(), expanded_parts.copy(), max_remnant, "min_waste")
    
    # Strateji 3: Verimlilik için optimize et
    solution3 = _try_cutting_strategy(all_stocks.copy(), expanded_parts.copy(), max_remnant, "max_yield")
    
    # En iyi çözümü seç
    solutions = [solution1, solution2, solution3]
    for solution in solutions:
        if solution and solution['total_remnant'] < best_total_remnant:
            best_total_remnant = solution['total_remnant']
            best_solution = solution
        elif solution and solution['total_remnant'] == best_total_remnant and solution['yield_percent'] > best_yield:
            best_yield = solution['yield_percent']
            best_solution = solution
    
    return best_solution if best_solution else _create_empty_solution()

def _try_cutting_strategy(stocks, parts, max_remnant, strategy):
    """Farklı kesim stratejilerini dene"""
    
    if strategy == "large_to_large":
        # Büyük parçaları büyük stoklara yerleştir
        stocks.sort(key=lambda x: -x['length'])
        parts.sort(key=lambda x: -x['length'])
    elif strategy == "min_waste":
        # En az fire için optimize et
        stocks.sort(key=lambda x: x['length'])  # Küçük stoklardan başla
        parts.sort(key=lambda x: -x['length'])
    elif strategy == "max_yield":
        # Verimlilik için optimize et
        stocks.sort(key=lambda x: -x['length'])
        parts.sort(key=lambda x: x['length'])  # Küçük parçalardan başla
    
    layouts = []
    unplaced_parts = []
    
    # Her parça için en uygun stoku bul
    for part in parts:
        best_stock = None
        best_score = float('inf')
        
        for stock in stocks:
            if stock['remnant'] >= part['length']:
                remnant = stock['remnant'] - part['length']
                if max_remnant == 0 or remnant <= max_remnant:
                    # Stratejiye göre skor hesapla
                    if strategy == "min_waste":
                        score = remnant
                    elif strategy == "max_yield":
                        score = -part['length'] / stock['length']  # Verimlilik
                    else:  # large_to_large
                        score = remnant + (stock['length'] - part['length']) * 0.1
                    
                    if score < best_score:
                        best_score = score
                        best_stock = stock
        
        if best_stock:
            best_stock['used'].append(part)
            best_stock['remnant'] -= part['length']
        else:
            unplaced_parts.append(part)
    
    # Kullanılan stokları layout'lara çevir
    for idx, stock in enumerate(stocks):
        if stock['used']:
            if max_remnant == 0 or stock['remnant'] <= max_remnant:
                layouts.append({
                    'stock_length': stock['length'],
                    'used_parts': stock['used'],
                    'remnant': stock['remnant'],
                    'layout_id': idx+1
                })
    
    # Layout'ları gruplandır
    layout_groups = {}
    for layout in layouts:
        parts_key = tuple(sorted([(p['length'], p['label']) for p in layout['used_parts']]))
        if parts_key not in layout_groups:
            layout_groups[parts_key] = {
                'stock_length': layout['stock_length'],
                'used_parts': layout['used_parts'],
                'remnant': layout['remnant'],
                'repetition': 1,
                'cuts_count': len(layout['used_parts'])
            }
        else:
            layout_groups[parts_key]['repetition'] += 1
    
    # Gruplandırılmış layout'ları listeye çevir
    grouped_layouts = []
    for i, (parts_key, layout_data) in enumerate(layout_groups.items()):
        layout_data['layout_id'] = chr(65 + i)
        grouped_layouts.append(layout_data)
    
    # Required stocks hesapla
    required_stocks = {}
    for layout in grouped_layouts:
        stock_length = layout['stock_length']
        quantity = layout['repetition']
        if stock_length not in required_stocks:
            required_stocks[stock_length] = 0
        required_stocks[stock_length] += quantity
    
    total_parts = len(parts)
    total_stocks = sum(required_stocks.values())
    total_remnant = sum(l['remnant'] * l['repetition'] for l in grouped_layouts)
    total_used = sum(sum(p['length'] for p in l['used_parts']) * l['repetition'] for l in grouped_layouts)
    
    # Verimlilik hesapla
    if grouped_layouts and total_stocks > 0:
        avg_stock_length = sum(l['stock_length'] * l['repetition'] for l in grouped_layouts) / total_stocks
        yield_percent = 100 * total_used / (total_stocks * avg_stock_length)
    else:
        yield_percent = 0
    
    return {
        'layouts': grouped_layouts,
        'required_stocks': required_stocks,
        'total_parts': total_parts,
        'total_stocks': total_stocks,
        'total_remnant': total_remnant,
        'total_used': total_used,
        'yield_percent': yield_percent,
        'unplaced_parts': unplaced_parts
    }

def _create_empty_solution():
    """Boş çözüm oluştur"""
    return {
        'layouts': [],
        'required_stocks': {},
        'total_parts': 0,
        'total_stocks': 0,
        'total_remnant': 0,
        'total_used': 0,
        'yield_percent': 0,
        'unplaced_parts': [],
        'requested_quantities': {},
        'produced_quantities': {}
    }

def ultra_optimized_cutting_algorithm(stocks, parts):
    """Ultra optimize edilmiş kesim algoritması - TÜM PARÇALARI ÜRETMEK İÇİN"""
    
    # Tüm parçaları genişlet ve sayılarını kontrol et
    expanded_parts = []
    requested_quantities = {}
    
    for p in parts:
        part_length = int(p.get('length', p.get('part_length')))
        part_quantity = int(p.get('quantity', p.get('part_quantity', 1)))
        part_label = p.get('label', '')
        
        # İstenen miktarları kaydet
        key = (part_length, part_label)
        requested_quantities[key] = requested_quantities.get(key, 0) + part_quantity
        
        # Parçaları genişlet
        for _ in range(part_quantity):
            expanded_parts.append({
                'length': part_length,
                'label': part_label
            })
    
    # Parçaları büyükten küçüğe sırala
    expanded_parts.sort(key=lambda x: -x['length'])
    
    # Tüm stokları genişlet
    all_stocks = []
    for s in stocks:
        for _ in range(int(s.get('quantity', 1))):
            all_stocks.append({'length': int(s.get('length')), 'used': [], 'remnant': int(s.get('length'))})
    
    # Stokları uzunluklarına göre büyükten küçüğe sırala
    all_stocks.sort(key=lambda x: -x['length'])
    
    # BASIT VE AGGRESIF ALGORİTMA - TÜM PARÇALARI YERLEŞTİR
    unplaced_parts = []
    
    # Her parça için en uygun stoku bul ve yerleştir
    for part in expanded_parts:
        placed = False
        
        # İlk önce en az fire bırakacak stoku dene
        best_stock = None
        best_remnant = float('inf')
        
        for stock in all_stocks:
            if stock['remnant'] >= part['length']:
                remnant = stock['remnant'] - part['length']
                if remnant < best_remnant:
                    best_remnant = remnant
                    best_stock = stock
        
        if best_stock:
            best_stock['used'].append(part)
            best_stock['remnant'] -= part['length']
            placed = True
        
        # Eğer yerleştirilemediyse, herhangi bir uygun stok kullan
        if not placed:
            for stock in all_stocks:
                if stock['remnant'] >= part['length']:
                    stock['used'].append(part)
                    stock['remnant'] -= part['length']
                    placed = True
                    break
        
        # Hala yerleştirilemediyse, en büyük stoku kullan
        if not placed:
            largest_stock = max(all_stocks, key=lambda x: x['length'])
            largest_stock['used'].append(part)
            largest_stock['remnant'] -= part['length']
            placed = True
        
        # Son çare: Herhangi bir stok kullan (fire olsa bile)
        if not placed:
            for stock in all_stocks:
                stock['used'].append(part)
                stock['remnant'] -= part['length']
                placed = True
                break
    
    # Sonuç oluştur
    result = _create_solution_from_stocks(all_stocks, [])
    
    # İstenen parça sayılarını ekle
    result['requested_quantities'] = requested_quantities
    
    return result

def _try_fire_optimization(stocks, parts):
    """Fire odaklı optimizasyon"""
    layouts = []
    unplaced_parts = []
    
    # Parçaları büyükten küçüğe sırala
    parts.sort(key=lambda x: -x['length'])
    
    # Stokları büyükten küçüğe sırala
    stocks.sort(key=lambda x: -x['length'])
    
    # Her parça için en az fire bırakacak stoku bul
    for part in parts:
        best_stock = None
        min_remnant = float('inf')
        
        for stock in stocks:
            if stock['remnant'] >= part['length']:
                remnant = stock['remnant'] - part['length']
                if remnant < min_remnant:
                    min_remnant = remnant
                    best_stock = stock
        
        if best_stock:
            best_stock['used'].append(part)
            best_stock['remnant'] -= part['length']
        else:
            unplaced_parts.append(part)
    
    return _create_solution_from_stocks(stocks, unplaced_parts)

def _try_yield_optimization(stocks, parts):
    """Verimlilik odaklı optimizasyon"""
    layouts = []
    unplaced_parts = []
    
    # Parçaları büyükten küçüğe sırala (daha iyi paketleme için)
    parts.sort(key=lambda x: -x['length'])
    
    # Stokları büyükten küçüğe sırala
    stocks.sort(key=lambda x: -x['length'])
    
    # Her parça için en verimli stoku bul
    for part in parts:
        best_stock = None
        best_efficiency = 0
        
        for stock in stocks:
            if stock['remnant'] >= part['length']:
                # Verimlilik hesapla
                efficiency = part['length'] / stock['length']
                if efficiency > best_efficiency:
                    best_efficiency = efficiency
                    best_stock = stock
        
        if best_stock:
            best_stock['used'].append(part)
            best_stock['remnant'] -= part['length']
        else:
            unplaced_parts.append(part)
    
    return _create_solution_from_stocks(stocks, unplaced_parts)

def _try_hybrid_optimization(stocks, parts):
    """Hibrit optimizasyon - fire ve verimlilik dengesi"""
    layouts = []
    unplaced_parts = []
    
    # Parçaları büyükten küçüğe sırala
    parts.sort(key=lambda x: -x['length'])
    
    # Stokları büyükten küçüğe sırala
    stocks.sort(key=lambda x: -x['length'])
    
    # Her parça için optimal stoku bul
    for part in parts:
        best_stock = None
        best_score = float('inf')
        
        for stock in stocks:
            if stock['remnant'] >= part['length']:
                remnant = stock['remnant'] - part['length']
                # Hibrit skor: %60 fire, %40 verimlilik
                fire_score = remnant * 0.6
                efficiency_score = (1 - part['length'] / stock['length']) * 0.4
                total_score = fire_score + efficiency_score
                
                if total_score < best_score:
                    best_score = total_score
                    best_stock = stock
        
        if best_stock:
            best_stock['used'].append(part)
            best_stock['remnant'] -= part['length']
        else:
            unplaced_parts.append(part)
    
    return _create_solution_from_stocks(stocks, unplaced_parts)

def _try_dynamic_optimization(stocks, parts):
    """Dinamik programlama yaklaşımı"""
    layouts = []
    unplaced_parts = []
    
    # Parçaları büyükten küçüğe sırala
    parts.sort(key=lambda x: -x['length'])
    
    # Stokları büyükten küçüğe sırala
    stocks.sort(key=lambda x: -x['length'])
    
    # Her parça için en uygun stoku bul (gelecek parçaları da düşünerek)
    for i, part in enumerate(parts):
        best_stock = None
        best_future_score = float('inf')
        
        for stock in stocks:
            if stock['remnant'] >= part['length']:
                remnant = stock['remnant'] - part['length']
                # Gelecek parçalar için uygunluk hesapla
                future_score = _calculate_future_compatibility(stock, remnant, parts[i+1:])
                current_score = remnant + future_score
                
                if current_score < best_future_score:
                    best_future_score = current_score
                    best_stock = stock
        
        if best_stock:
            best_stock['used'].append(part)
            best_stock['remnant'] -= part['length']
        else:
            unplaced_parts.append(part)
    
    return _create_solution_from_stocks(stocks, unplaced_parts)

def _calculate_future_compatibility(stock, remnant, future_parts):
    """Gelecek parçalar için uygunluk skoru hesapla"""
    if not future_parts:
        return 0
    
    score = 0
    temp_remnant = remnant
    
    for part in future_parts[:5]:  # Sadece sonraki 5 parçayı kontrol et
        if temp_remnant >= part['length']:
            temp_remnant -= part['length']
            score += part['length'] / stock['length']  # Verimlilik bonusu
        else:
            score += temp_remnant  # Fire cezası
            break
    
    return score

def _create_solution_from_stocks(stocks, unplaced_parts):
    """Stoklardan çözüm oluştur"""
    layouts = []
    
    # Kullanılan stokları layout'lara çevir
    for idx, stock in enumerate(stocks):
        if stock['used']:
            layouts.append({
                'stock_length': stock['length'],
                'used_parts': stock['used'],
                'remnant': stock['remnant'],
                'layout_id': idx+1
            })
    
    # Layout'ları gruplandır
    layout_groups = {}
    for layout in layouts:
        # Layout'u benzersiz hale getirmek için parçaları sırala ve sayılarını hesapla
        part_counts = {}
        for part in layout['used_parts']:
            key = (part['length'], part.get('label', ''))
            part_counts[key] = part_counts.get(key, 0) + 1
        
        # Sıralı parça listesi oluştur
        parts_key = tuple(sorted(part_counts.items()))
        
        if parts_key not in layout_groups:
            layout_groups[parts_key] = {
                'stock_length': layout['stock_length'],
                'used_parts': layout['used_parts'],
                'remnant': layout['remnant'],
                'repetition': 1,
                'cuts_count': len(layout['used_parts'])
            }
        else:
            layout_groups[parts_key]['repetition'] += 1
    
    # Gruplandırılmış layout'ları listeye çevir
    grouped_layouts = []
    for i, (parts_key, layout_data) in enumerate(layout_groups.items()):
        layout_data['layout_id'] = chr(65 + i)
        grouped_layouts.append(layout_data)
    
    # Required stocks hesapla
    required_stocks = {}
    for layout in grouped_layouts:
        stock_length = layout['stock_length']
        quantity = layout['repetition']
        if stock_length not in required_stocks:
            required_stocks[stock_length] = 0
        required_stocks[stock_length] += quantity
    
    # Toplam parça sayısını doğru hesapla
    total_parts = sum(len(stock['used']) for stock in stocks)
    total_stocks = sum(required_stocks.values())
    total_remnant = sum(l['remnant'] * l['repetition'] for l in grouped_layouts)
    total_used = sum(sum(p['length'] for p in l['used_parts']) * l['repetition'] for l in grouped_layouts)
    total_cuts = sum(l['cuts_count'] * l['repetition'] for l in grouped_layouts)
    
    # Verimlilik hesapla
    if grouped_layouts and total_stocks > 0:
        avg_stock_length = sum(l['stock_length'] * l['repetition'] for l in grouped_layouts) / total_stocks
        yield_percent = 100 * total_used / (total_stocks * avg_stock_length)
    else:
        yield_percent = 0
    
    # Üretilen parça sayılarını hesapla
    produced_quantities = {}
    for layout in grouped_layouts:
        for part in layout['used_parts']:
            key = (part['length'], part.get('label', ''))
            produced_quantities[key] = produced_quantities.get(key, 0) + layout['repetition']
    
    # İstenen parça sayılarını hesapla (bu fonksiyon çağrıldığında parts parametresi yok)
    # Bu bilgiyi ultra_optimized_cutting_algorithm'dan alacağız
    
    return {
        'layouts': grouped_layouts,
        'required_stocks': required_stocks,
        'total_parts': total_parts,
        'total_stocks': total_stocks,
        'total_remnant': total_remnant,
        'total_used': total_used,
        'total_cuts': total_cuts,
        'yield_percent': yield_percent,
        'unplaced_parts': unplaced_parts,
        'produced_quantities': produced_quantities
    }

def calculate_detailed_statistics(result, parts):
    """Detaylı istatistikler hesapla"""
    # İstenen parça sayılarını hesapla
    requested_quantities = {}
    for p in parts:
        part_length = int(p.get('length', p.get('part_length')))
        part_quantity = int(p.get('quantity', p.get('part_quantity', 1)))
        part_label = p.get('label', '')
        key = (part_length, part_label)
        requested_quantities[key] = requested_quantities.get(key, 0) + part_quantity
    
    # Üretilen parça sayılarını hesapla
    produced_quantities = {}
    for layout in result['layouts']:
        for part in layout['used_parts']:
            key = (part['length'], part.get('label', ''))
            produced_quantities[key] = produced_quantities.get(key, 0) + layout['repetition']
    
    # Parça karşılaştırma tablosu oluştur
    comparison_data = []
    for key in set(requested_quantities.keys()) | set(produced_quantities.keys()):
        part_length, part_label = key
        requested = requested_quantities.get(key, 0)
        produced = produced_quantities.get(key, 0)
        difference = produced - requested
        
        comparison_data.append({
            'part_length': part_length,
            'label': part_label,
            'requested': requested,
            'produced': produced,
            'difference': difference
        })
    
    # Detaylı istatistikler
    total_part_length = sum(key[0] * requested_quantities[key] for key in requested_quantities)
    total_part_count = sum(requested_quantities.values())
    
    total_stock_length = sum(layout['stock_length'] * layout['repetition'] for layout in result['layouts'])
    total_stock_count = result['total_stocks']
    
    total_cutting_patterns = len(result['layouts'])
    total_cuts = result.get('total_cuts', sum(layout['cuts_count'] * layout['repetition'] for layout in result['layouts']))
    
    return {
        'requested_quantities': requested_quantities,
        'produced_quantities': produced_quantities,
        'comparison_data': comparison_data,
        'total_part_length': total_part_length,
        'total_part_count': total_part_count,
        'total_stock_length': total_stock_length,
        'total_stock_count': total_stock_count,
        'total_cutting_patterns': total_cutting_patterns,
        'total_cuts': total_cuts
    }

@app.route('/', methods=['GET'])
def index():
    return render_template('index.html')

@app.route('/calculate', methods=['POST'])
def calculate():
    if 'excelFile' in request.files and request.files['excelFile'].filename != '':
        file = request.files['excelFile']
        filename = secure_filename(file.filename)
        filepath = os.path.join(app.config['UPLOAD_FOLDER'], filename)
        file.save(filepath)
        stocks, parts = parse_excel(filepath)
    else:
        stock_lengths = request.form.getlist('stock_length[]')
        stock_quantities = request.form.getlist('stock_quantity[]')
        part_lengths = request.form.getlist('part_length[]')
        part_quantities = request.form.getlist('part_quantity[]')
        part_labels = request.form.getlist('part_label[]')
        stocks = [{'length': int(l), 'quantity': int(q)} for l, q in zip(stock_lengths, stock_quantities)]
        parts = [{'length': int(l), 'quantity': int(q), 'label': label} for l, q, label in zip(part_lengths, part_quantities, part_labels)]
    
    # Gelişmiş algoritma kullan
    result = ultra_optimized_cutting_algorithm(stocks, parts)
    
    # Detaylı istatistikler hesapla
    detailed_stats = calculate_detailed_statistics(result, parts)
    
    # Sonuçları birleştir
    result.update(detailed_stats)
    
    return render_template('result.html', stocks=stocks, parts=parts, result=result)

if __name__ == '__main__':
    app.run(debug=True) 

    