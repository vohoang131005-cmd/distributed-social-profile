from flask import Flask, request, jsonify
import json
import os
import tempfile

app = Flask(__name__)

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(BASE_DIR, "data")
DIRECTORY_FILE = os.path.join(DATA_DIR, "directory.json")

PORT = 5000
VALID_REGIONS = {"NA", "EU", "ASIA"}


def ensure_data_dir():
    """Đảm bảo thư mục data tồn tại."""
    os.makedirs(DATA_DIR, exist_ok=True)


def load_directory():
    """Đọc file directory.json."""
    ensure_data_dir()

    if not os.path.exists(DIRECTORY_FILE):
        return {}

    try:
        with open(DIRECTORY_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    except json.JSONDecodeError:
        return {}


def save_directory(data):
    """Ghi directory.json an toàn bằng file tạm."""
    ensure_data_dir()

    fd, tmp_path = tempfile.mkstemp(
        prefix="directory_",
        suffix=".json",
        dir=DATA_DIR
    )

    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)

    os.replace(tmp_path, DIRECTORY_FILE)


@app.route("/", methods=["GET"])
def index():
    """Trang kiểm tra nhanh Directory Server."""
    return jsonify({
        "service": "Directory Server",
        "status": "alive",
        "port": PORT,
        "available_apis": [
            "GET /health",
            "GET /lookup/<oid>",
            "GET /all",
            "POST /register",
            "PUT /update"
        ]
    })


@app.route("/health", methods=["GET"])
def health():
    """Kiểm tra Directory Server còn sống."""
    return jsonify({
        "status": "alive",
        "service": "directory",
        "port": PORT
    })


@app.route("/all", methods=["GET"])
def get_all_directory():
    """Xem toàn bộ mapping OID -> Region."""
    directory = load_directory()
    return jsonify({
        "count": len(directory),
        "directory": directory
    })


@app.route("/lookup/<oid>", methods=["GET"])
def lookup(oid):
    """Tra cứu OID hiện đang nằm ở region nào."""
    directory = load_directory()
    region = directory.get(oid)

    if not region:
        return jsonify({
            "error": f"OID {oid} not found"
        }), 404

    return jsonify({
        "oid": oid,
        "location": region
    })


@app.route("/register", methods=["POST"])
def register():
    """Đăng ký OID mới vào Directory."""
    data = request.get_json(silent=True) or {}

    oid = data.get("oid")
    region = data.get("region")

    if not oid or not region:
        return jsonify({
            "error": "oid and region are required"
        }), 400

    if region not in VALID_REGIONS:
        return jsonify({
            "error": f"Invalid region: {region}. Must be one of {sorted(VALID_REGIONS)}"
        }), 400

    directory = load_directory()
    directory[oid] = region
    save_directory(directory)

    return jsonify({
        "status": "registered",
        "oid": oid,
        "location": region
    }), 201


@app.route("/update", methods=["PUT"])
def update():
    """
    Cập nhật vị trí mới cho OID.

    expected_old_region dùng để tránh lỗi update nhầm nếu Directory
    đã bị thay đổi trước đó.
    """
    data = request.get_json(silent=True) or {}

    oid = data.get("oid")
    new_region = data.get("new_region")
    expected_old_region = data.get("expected_old_region")

    if not oid or not new_region:
        return jsonify({
            "error": "oid and new_region are required"
        }), 400

    if new_region not in VALID_REGIONS:
        return jsonify({
            "error": f"Invalid region: {new_region}. Must be one of {sorted(VALID_REGIONS)}"
        }), 400

    directory = load_directory()

    if oid not in directory:
        return jsonify({
            "error": "OID not found"
        }), 404

    old_region = directory[oid]

    if expected_old_region and old_region != expected_old_region:
        return jsonify({
            "error": "Directory changed before update",
            "oid": oid,
            "actual_old_region": old_region,
            "expected_old_region": expected_old_region
        }), 409

    directory[oid] = new_region
    save_directory(directory)

    return jsonify({
        "status": "updated",
        "oid": oid,
        "old_location": old_region,
        "new_location": new_region
    })


if __name__ == "__main__":
    ensure_data_dir()

    print(f"Directory Server running at http://localhost:{PORT}")
    print(f"Directory file: {DIRECTORY_FILE}")
    print("Available APIs:")
    print("  GET  /health")
    print("  GET  /lookup/<oid>")
    print("  GET  /all")
    print("  POST /register")
    print("  PUT  /update")

    app.run(
        host="0.0.0.0",
        port=PORT,
        debug=False,
        use_reloader=False
    )