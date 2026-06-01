from flask import Flask, request, jsonify
import json
import os
import sys
import tempfile

region = sys.argv[1].upper() if len(sys.argv) > 1 else "NA"
port = int(sys.argv[2]) if len(sys.argv) > 2 else 5001
VALID_REGIONS = {"NA", "EU", "ASIA"}

if region not in VALID_REGIONS:
    raise ValueError(f"Invalid region: {region}. Use NA, EU, or ASIA.")

app = Flask(__name__)

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(BASE_DIR, "data")
DATA_FILE = os.path.join(DATA_DIR, f"node_{region}.json")


def ensure_data_dir():
    os.makedirs(os.path.dirname(DATA_FILE), exist_ok=True)


def load_data():
    ensure_data_dir()
    if not os.path.exists(DATA_FILE):
        return {}
    try:
        with open(DATA_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    except json.JSONDecodeError:
        # For demo purposes, return empty data instead of crashing.
        return {}


def save_data(data):
    ensure_data_dir()
    fd, tmp_path = tempfile.mkstemp(prefix=f"node_{region}_", suffix=".json", dir=os.path.dirname(DATA_FILE))
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
    os.replace(tmp_path, DATA_FILE)


@app.route('/user/<oid>', methods=['GET'])
def get_user(oid):
    data = load_data()
    user = data.get(oid)
    if not user:
        return jsonify({"error": f"User {oid} not found in {region}"}), 404
    return jsonify(user)


@app.route('/user', methods=['POST'])
def create_user():
    user = request.get_json(silent=True) or {}
    oid = user.get('oid')
    if not oid:
        return jsonify({"error": "OID is required"}), 400

    # The receiving node becomes the object's current region.
    user = dict(user)
    user['region'] = region

    data = load_data()
    data[oid] = user
    save_data(data)
    return jsonify({"status": "created", "oid": oid, "region": region}), 201


@app.route('/user/<oid>', methods=['DELETE'])
def delete_user(oid):
    data = load_data()
    if oid in data:
        del data[oid]
        save_data(data)
        return jsonify({"status": "deleted", "oid": oid, "region": region})
    return jsonify({"status": "not_found", "oid": oid, "region": region}), 404


@app.route('/health', methods=['GET'])
def health():
    return jsonify({"status": "alive", "region": region, "port": port})


if __name__ == '__main__':
    ensure_data_dir()
    print(f"Regional Node {region} running at http://localhost:{port}")
    app.run(host="0.0.0.0", port=port, debug=False, use_reloader=False)
