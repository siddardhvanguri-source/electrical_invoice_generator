import http.server
import json
import os
import sys

PORT = 8000

def load_settings():
    config_path = os.path.join(os.path.dirname(__file__), 'tariff_settings.json')
    if os.path.exists(config_path):
        with open(config_path, 'r', encoding='utf-8') as f:
            return json.load(f)
    else:
        # Fallback to default KSERC tariff values
        return {
            "energySlabs": [
                {"upto": 50,  "pre": 3.15, "rev": 3.25},
                {"upto": 100, "pre": 3.95, "rev": 4.05},
                {"upto": 150, "pre": 5.00, "rev": 5.10},
                {"upto": 200, "pre": 6.80, "rev": 6.95},
                {"upto": 250, "pre": 8.00, "rev": 8.20}
            ],
            "fcSlabs": [
                {"upto": 50,  "singlePre": 70,  "singleRev": 80,  "threePre": 180, "threeRev": 200},
                {"upto": 100, "singlePre": 110, "singleRev": 130, "threePre": 240, "threeRev": 280},
                {"upto": 150, "singlePre": 140, "singleRev": 170, "threePre": 300, "threeRev": 340},
                {"upto": 200, "singlePre": 200, "singleRev": 240, "threePre": 320, "threeRev": 360},
                {"upto": 250, "singlePre": 220, "singleRev": 260, "threePre": 350, "threeRev": 400},
                {"upto": 300, "singlePre": 300, "singleRev": 300, "threePre": 410, "threeRev": 410},
                {"upto": 350, "singlePre": 350, "singleRev": 350, "threePre": 420, "threeRev": 420},
                {"upto": 400, "singlePre": 400, "singleRev": 400, "threePre": 420, "threeRev": 420},
                {"upto": 500, "singlePre": 460, "singleRev": 460, "threePre": 470, "threeRev": 470},
                {"upto": 999999, "singlePre": 520, "singleRev": 520, "threePre": 520, "threeRev": 520}
            ],
            "tod": {"pre": 8.5, "rev": 8.8, "peakMult": 1.2, "offPeakMult": 0.9},
            "dutyPct": 10,
            "meterRentSingleMonthly": 6,
            "meterRentThreeMonthly": 15,
            "subsidyFixedSingle": 40,
            "subsidyFixedThree": 0
        }

def telescopic_calc(units, slabs, key):
    remaining = units
    prev_upto = 0
    total = 0.0
    for s in slabs:
        if remaining <= 0:
            break
        slab_size = s["upto"] - prev_upto
        units_in_slab = min(remaining, slab_size)
        total += units_in_slab * s[key]
        remaining -= units_in_slab
        prev_upto = s["upto"]
    if remaining > 0 and len(slabs) > 0:
        total += remaining * slabs[-1][key]
    return total

def fc_lookup(units, slabs):
    for s in slabs:
        if units <= s["upto"]:
            return s
    return slabs[-1]

def calculate_bill(data, settings):
    # Step-1: Obtain bi-monthly consumption X
    type_ = data.get("type", "telescopic")
    phase = data.get("phase", "single")
    f1 = float(data.get("f1", 1.0))
    f2 = 1.0 - f1

    # Subsidy & surcharges
    subC = float(data.get("subC", 0.0))
    fs = float(data.get("fs", 0.0))
    oc = float(data.get("oc", 0.0))

    if type_ == "telescopic":
        units = float(data.get("units", 0.0))
        monthly_units = units / 2.0
        # Step-2 & Step-3: Pre-revised & Revised telescopic energy charges
        A = telescopic_calc(monthly_units, settings["energySlabs"], "pre") * 2.0
        B = telescopic_calc(monthly_units, settings["energySlabs"], "rev") * 2.0
    else:
        normal = float(data.get("normal", 0.0))
        peak = float(data.get("peak", 0.0))
        offpeak = float(data.get("offpeak", 0.0))
        units = normal + peak + offpeak
        t = settings["tod"]
        # ToD energy charges (A & B at pre/rev rates)
        A = normal * t["pre"] + peak * t["pre"] * t["peakMult"] + offpeak * t["pre"] * t["offPeakMult"]
        B = normal * t["rev"] + peak * t["rev"] * t["peakMult"] + offpeak * t["rev"] * t["offPeakMult"]

    # Step-4: Energy charges E
    E = A * f1 + B * f2

    # Step-5: Bi-monthly fixed charge (lookup uses bi-monthly units directly to match the handwriting)
    fc = fc_lookup(units, settings["fcSlabs"])
    Fs = fc["singlePre"] * f1 + fc["singleRev"] * f2
    Ft = fc["threePre"] * f1 + fc["threeRev"] * f2
    selected_fc_val = Fs if phase == "single" else Ft

    # Step-6: Meter rent
    monthly_mr = settings["meterRentSingleMonthly"] if phase == "single" else settings["meterRentThreeMonthly"]
    MR = monthly_mr * 2.0

    # Step-7: Subsidy
    SF = settings["subsidyFixedSingle"] if phase == "single" else settings["subsidyFixedThree"]
    S = subC + SF

    # Step-8: Duty (10% of E)
    Duty = E * (settings["dutyPct"] / 100.0)

    # Step-9: Net payable
    Net = E + selected_fc_val + Duty + MR + fs + oc - S

    return {
        "units": units,
        "E": E,
        "Fs": Fs,
        "Ft": Ft,
        "selectedFC": selected_fc_val,
        "C": subC,
        "SF": SF,
        "S": S,
        "Duty": Duty,
        "MR": MR,
        "FSUR": fs,
        "OC": oc,
        "Net": Net,
        "breakdown": {
            "A": A,
            "B": B,
            "f1": f1,
            "f2": f2
        },
        "fc": {
            "upto": fc["upto"],
            "singlePre": fc["singlePre"],
            "singleRev": fc["singleRev"],
            "threePre": fc["threePre"],
            "threeRev": fc["threeRev"]
        }
    }

class RequestHandler(http.server.SimpleHTTPRequestHandler):
    def do_GET(self):
        if self.path == '/' or self.path == '/kserc-invoice-generator.html':
            self.path = '/kserc-invoice-generator.html'
            return super().do_GET()
        elif self.path == '/api/settings':
            self.send_response(200)
            self.send_header('Content-Type', 'application/json')
            self.end_headers()
            settings = load_settings()
            self.wfile.write(json.dumps(settings).encode('utf-8'))
            return
        else:
            return super().do_GET()

    def do_POST(self):
        if self.path == '/api/calculate':
            content_length = int(self.headers['Content-Length'])
            post_data = self.rfile.read(content_length)
            data = json.loads(post_data.decode('utf-8'))

            settings = load_settings()
            result = calculate_bill(data, settings)

            self.send_response(200)
            self.send_header('Content-Type', 'application/json')
            self.end_headers()
            self.wfile.write(json.dumps(result).encode('utf-8'))
            return

        elif self.path == '/api/settings':
            content_length = int(self.headers['Content-Length'])
            post_data = self.rfile.read(content_length)
            settings = json.loads(post_data.decode('utf-8'))

            config_path = os.path.join(os.path.dirname(__file__), 'tariff_settings.json')
            with open(config_path, 'w', encoding='utf-8') as f:
                json.dump(settings, f, indent=2)

            self.send_response(200)
            self.send_header('Content-Type', 'application/json')
            self.end_headers()
            self.wfile.write(json.dumps({"status": "success"}).encode('utf-8'))
            return

        else:
            self.send_error(404, "Endpoint not found")

if __name__ == '__main__':
    # Change working dir to location of this server script to serve html file correctly
    os.chdir(os.path.dirname(os.path.abspath(__file__)))
    server_address = ('', PORT)
    httpd = http.server.HTTPServer(server_address, RequestHandler)
    print(f"Starting KSERC Tariff calculations backend server on port {PORT}...")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down server.")
        sys.exit(0)
