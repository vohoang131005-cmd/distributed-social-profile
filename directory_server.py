from flask import Flask, request, jsonify
from db import get_connection, VALID_REGIONS

app = Flask(__name__)
PORT = 5000


def close_db(conn=None, cursor=None):
    try:
        if cursor is not None:
            cursor.close()
    finally:
        if conn is not None:
            conn.close()


@app.errorhandler(Exception)
def handle_unexpected_error(exc):
    # Trả lỗi dạng JSON để dễ debug, không hiện trang HTML Internal Server Error.
    print("UNEXPECTED ERROR:", repr(exc))
    return jsonify({
        "error": str(exc),
        "type": type(exc).__name__
    }), 500


@app.route("/", methods=["GET"])
def index():
    return jsonify({
        "service": "Directory Server",
        "status": "alive",
        "storage": "mysql",
        "port": PORT,
        "available_apis": [
            "GET /health",
            "GET /test-db",
            "GET /lookup/<oid>",
            "GET /all",
            "POST /register",
            "PUT /update"
        ]
    })


@app.route("/health", methods=["GET"])
def health():
    return jsonify({
        "status": "alive",
        "service": "directory",
        "storage": "mysql",
        "port": PORT
    })


@app.route("/test-db", methods=["GET"])
def test_db():
    conn = None
    cursor = None
    try:
        conn = get_connection()
        cursor = conn.cursor()
        cursor.execute("SELECT DATABASE()")
        database_name = cursor.fetchone()[0]
        cursor.execute("SELECT COUNT(*) FROM directory")
        total_directory = cursor.fetchone()[0]

        return jsonify({
            "status": "ok",
            "database": database_name,
            "directory_count": int(total_directory)
        })
    except Exception as exc:
        return jsonify({
            "status": "error",
            "error": str(exc),
            "type": type(exc).__name__
        }), 500
    finally:
        close_db(conn, cursor)


@app.route("/all", methods=["GET"])
def get_all_directory():
    conn = None
    cursor = None
    try:
        conn = get_connection()
        cursor = conn.cursor()
        cursor.execute("SELECT oid, region FROM directory ORDER BY oid")
        rows = cursor.fetchall()

        directory = {}
        for oid, region in rows:
            directory[str(oid)] = str(region)

        return jsonify({
            "count": len(directory),
            "directory": directory
        })
    except Exception as exc:
        print("ERROR in /all:", repr(exc))
        return jsonify({
            "error": str(exc),
            "type": type(exc).__name__
        }), 500
    finally:
        close_db(conn, cursor)


@app.route("/lookup/<oid>", methods=["GET"])
def lookup(oid):
    conn = None
    cursor = None
    try:
        conn = get_connection()
        cursor = conn.cursor()
        cursor.execute("SELECT region FROM directory WHERE oid = %s", (oid,))
        row = cursor.fetchone()

        if not row:
            return jsonify({
                "error": f"OID {oid} not found"
            }), 404

        return jsonify({
            "oid": oid,
            "location": str(row[0])
        })
    except Exception as exc:
        print("ERROR in /lookup:", repr(exc))
        return jsonify({
            "error": str(exc),
            "type": type(exc).__name__
        }), 500
    finally:
        close_db(conn, cursor)


@app.route("/register", methods=["POST"])
def register():
    data = request.get_json(silent=True) or {}

    oid = data.get("oid")
    region = data.get("region")

    if not oid or not region:
        return jsonify({"error": "oid and region are required"}), 400

    region = region.upper()

    if region not in VALID_REGIONS:
        return jsonify({
            "error": f"Invalid region: {region}. Must be one of {sorted(VALID_REGIONS)}"
        }), 400

    conn = None
    cursor = None
    try:
        conn = get_connection()
        cursor = conn.cursor()
        cursor.execute(
            """
            INSERT INTO directory (oid, region)
            VALUES (%s, %s)
            ON DUPLICATE KEY UPDATE region = VALUES(region)
            """,
            (oid, region)
        )
        conn.commit()

        return jsonify({
            "status": "registered",
            "oid": oid,
            "location": region
        }), 201
    except Exception as exc:
        if conn is not None:
            conn.rollback()
        print("ERROR in /register:", repr(exc))
        return jsonify({
            "error": str(exc),
            "type": type(exc).__name__
        }), 500
    finally:
        close_db(conn, cursor)


@app.route("/update", methods=["PUT"])
def update():
    data = request.get_json(silent=True) or {}

    oid = data.get("oid")
    new_region = data.get("new_region")
    expected_old_region = data.get("expected_old_region")

    if not oid or not new_region:
        return jsonify({"error": "oid and new_region are required"}), 400

    new_region = new_region.upper()

    if new_region not in VALID_REGIONS:
        return jsonify({
            "error": f"Invalid region: {new_region}. Must be one of {sorted(VALID_REGIONS)}"
        }), 400

    conn = None
    cursor = None
    try:
        conn = get_connection()
        cursor = conn.cursor()
        cursor.execute("SELECT region FROM directory WHERE oid = %s", (oid,))
        row = cursor.fetchone()

        if not row:
            return jsonify({"error": "OID not found"}), 404

        old_region = str(row[0])

        if expected_old_region and old_region != expected_old_region:
            return jsonify({
                "error": "Directory changed before update",
                "oid": oid,
                "actual_old_region": old_region,
                "expected_old_region": expected_old_region
            }), 409

        cursor.execute(
            "UPDATE directory SET region = %s WHERE oid = %s",
            (new_region, oid)
        )
        conn.commit()

        return jsonify({
            "status": "updated",
            "oid": oid,
            "old_location": old_region,
            "new_location": new_region
        })
    except Exception as exc:
        if conn is not None:
            conn.rollback()
        print("ERROR in /update:", repr(exc))
        return jsonify({
            "error": str(exc),
            "type": type(exc).__name__
        }), 500
    finally:
        close_db(conn, cursor)


if __name__ == "__main__":
    print(f"Directory Server running at http://localhost:{PORT}")
    print("Storage: MySQL")
    print("RUNNING FILE:", __file__)

    app.run(
        host="0.0.0.0",
        port=PORT,
        debug=False,
        use_reloader=False
    )
