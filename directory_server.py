import os
import sys#Đọc tham số dòng lệnh, ví dụ python directory_server.py 5010.
from flask import Flask, request, jsonify#Tạo web API server.
from db import get_directory_connection, get_directory_db_config, VALID_REGIONS

# ============================================================
# DIRECTORY SERVER - MULTI MYSQL SERVER VERSION
# WITH DIRECTORY REPLICA SUPPORT
#
# Vai trò:
#   - Directory Server không lưu User object đầy đủ.
#   - Nó chỉ lưu metadata/mapping: OID -> Region.
#   - Ví dụ: OID abc-123 đang nằm ở region EU.
#
# Database server dùng riêng:
#   - MySQL Server: 127.0.0.1:3310
#   - Database: directory_db
#   - Table: directory
#
# Chạy nhiều Directory Server process:
#   python directory_server.py 5000
#   python directory_server.py 5010
#   python directory_server.py 5020
#
# Tất cả Directory Server process cùng kết nối tới Directory DB Server.
# Nếu một process chết, Demo UI/client có thể fallback sang process khác.
#
# Lưu ý:
#   - Cách này khắc phục lỗi Directory Server process chết.
#   - Nếu MySQL Directory DB Server port 3310 chết thì cả 3 Directory Server
#     đều không đọc được bảng directory.
# ============================================================

app = Flask(__name__)#app là server API Directory.Tất cả route như /health, /lookup, /update đều gắn vào app này.

# PORT lấy theo thứ tự ưu tiên:
#   1. Biến môi trường DIRECTORY_PORT
#   2. Tham số dòng lệnh, ví dụ: python directory_server.py 5010
#   3. Mặc định là 5000
PORT = int(os.getenv("DIRECTORY_PORT", sys.argv[1] if len(sys.argv) > 1 else 5000))#Dòng này quyết định Directory Server chạy ở port nào.

# INSTANCE_NAME dùng để phân biệt các Directory Server replica.
INSTANCE_NAME = os.getenv("DIRECTORY_NAME", f"directory-{PORT}")


def close_db(conn=None, cursor=None):
    """
    Đóng cursor và connection MySQL an toàn.
    Tránh rò rỉ connection.
    Tránh treo kết nối MySQL.
    Giúp server chạy ổn định hơn.

    Hàm này được gọi trong finally để đảm bảo:
        - thành công cũng đóng DB,
        - lỗi cũng đóng DB.
    """
    try:
        if cursor is not None:
            cursor.close()
    finally:
        if conn is not None:
            conn.close()


def ensure_directory_table():
    """
    Tạo bảng directory nếu chưa tồn tại.

    Hàm này giúp Directory Server chạy được ngay cả khi database mới tạo
    nhưng chưa chạy generate_data.py.
    """
    conn = None
    cursor = None

    try:
        conn = get_directory_connection()
        cursor = conn.cursor()
        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS directory (
                oid VARCHAR(36) PRIMARY KEY,
                region ENUM('NA', 'EU', 'ASIA') NOT NULL,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                    ON UPDATE CURRENT_TIMESTAMP
            )
            """
        )
        conn.commit()
    finally:
        close_db(conn, cursor)


@app.errorhandler(Exception)
def handle_unexpected_error(exc):
    """
    Bắt lỗi chưa được xử lý trong Flask.

    Mục đích:
        - Không hiện trang HTML Internal Server Error.
        - Trả JSON để dễ debug.
        - Cho biết lỗi xảy ra ở Directory instance nào.
    """
    print("UNEXPECTED ERROR:", repr(exc))

    return jsonify({
        "error": str(exc),
        "type": type(exc).__name__,
        "directory_instance": INSTANCE_NAME,
        "port": PORT,
        "database_server": get_directory_db_config(),
    }), 500


@app.route("/", methods=["GET"])
def index():
    """
    API trang chủ của Directory Server.
    API này chủ yếu dùng để kiểm tra nhanh server đang chạy đúng chưa.

    Dùng để xem nhanh server đang chạy port nào,
    instance nào, dùng database server nào.
    """
    return jsonify({
        "service": "Directory Server",
        "instance": INSTANCE_NAME,
        "status": "alive",
        "role": "directory_replica",
        "port": PORT,
        "storage": "distributed_mysql_server",
        "database_server": get_directory_db_config(),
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
    """
    API kiểm tra Directory Server process còn sống không.
    Directory Server vẫn alive
    nhưng database_status = error

    Lưu ý:
        - API này kiểm tra process Flask alive.
        - database_status cho biết có kết nối được Directory DB không.
    """
    db_status = "unknown"
    db_error = None
    conn = None
    cursor = None

    try:
        conn = get_directory_connection()
        cursor = conn.cursor()
        cursor.execute("SELECT 1")
        cursor.fetchone()
        db_status = "ok"
    except Exception as exc:
        db_status = "error"
        db_error = str(exc)
    finally:
        close_db(conn, cursor)

    return jsonify({
        "status": "alive",
        "service": "directory",
        "instance": INSTANCE_NAME,
        "port": PORT,
        "storage": "distributed_mysql_server",
        "database_status": db_status,
        "database_error": db_error,
        "database_server": get_directory_db_config(),
    })


@app.route("/test-db", methods=["GET"])
def test_db():
    """
    API kiểm tra kết nối Directory DB.
    Directory có kết nối đúng database không?
    Bảng directory có bao nhiêu OID?
    Chức năng:
        1. Kết nối tới MySQL Server port 3310.
        2. Kiểm tra database hiện tại.
        3. Đếm số dòng trong bảng directory.
    """
    conn = None
    cursor = None

    try:
        ensure_directory_table()

        conn = get_directory_connection()
        cursor = conn.cursor()

        cursor.execute("SELECT DATABASE()")
        database_name = cursor.fetchone()[0]

        cursor.execute("SELECT COUNT(*) FROM directory")
        total_directory = cursor.fetchone()[0]

        return jsonify({
            "status": "ok",
            "database": database_name,
            "directory_count": int(total_directory),
            "directory_instance": INSTANCE_NAME,
            "port": PORT,
            "database_server": get_directory_db_config(),
        })

    except Exception as exc:
        return jsonify({
            "status": "error",
            "error": str(exc),
            "type": type(exc).__name__,
            "directory_instance": INSTANCE_NAME,
            "port": PORT,
            "database_server": get_directory_db_config(),
        }), 500

    finally:
        close_db(conn, cursor)


@app.route("/all", methods=["GET"])
def get_all_directory():
    """
    API lấy toàn bộ mapping OID -> Region.

    Demo UI dùng API này để hiển thị Directory Mapping Preview.Total OIDs

    SQL:
        SELECT oid, region FROM directory ORDER BY oid
    """
    conn = None
    cursor = None

    try:
        ensure_directory_table()

        conn = get_directory_connection()
        cursor = conn.cursor()

        cursor.execute("SELECT oid, region FROM directory ORDER BY oid")
        rows = cursor.fetchall()

        directory = {}
        for oid, region in rows:
            directory[str(oid)] = str(region)

        return jsonify({
            "count": len(directory),
            "directory": directory,
            "directory_instance": INSTANCE_NAME,
            "port": PORT,
        })

    except Exception as exc:
        print("ERROR in /all:", repr(exc))
        return jsonify({
            "error": str(exc),
            "type": type(exc).__name__,
            "directory_instance": INSTANCE_NAME,
            "port": PORT,
        }), 500

    finally:
        close_db(conn, cursor)


@app.route("/lookup/<oid>", methods=["GET"])
def lookup(oid):
    """
    API lookup OID.
    Nó nhận một OID, sau đó trả về region hiện tại của OID đó.
    Input:
        OID

    Output:
        Region hiện tại của OID.

    Đây là API quan trọng nhất để đạt location transparency.
    Client chỉ cần OID, không cần biết object đang ở NA/EU/ASIA.
    """
    conn = None
    cursor = None

    try:
        ensure_directory_table()

        conn = get_directory_connection()
        cursor = conn.cursor()

        cursor.execute(
            "SELECT region FROM directory WHERE oid = %s",
            (oid,)
        )
        row = cursor.fetchone()

        if not row:
            return jsonify({
                "error": f"OID {oid} not found",
                "directory_instance": INSTANCE_NAME,
                "port": PORT,
            }), 404

        return jsonify({
            "oid": oid,
            "location": str(row[0]),
            "directory_instance": INSTANCE_NAME,
            "port": PORT,
        })

    except Exception as exc:
        print("ERROR in /lookup:", repr(exc))
        return jsonify({
            "error": str(exc),
            "type": type(exc).__name__,
            "directory_instance": INSTANCE_NAME,
            "port": PORT,
        }), 500

    finally:
        close_db(conn, cursor)


@app.route("/register", methods=["POST"])
def register():
    """
    API đăng ký OID mới vào Directory.

    Dùng khi tạo User object thủ công:
        1. User được insert vào Regional Node.
        2. Sau đó Demo UI gọi /register để ghi OID -> Region vào Directory.

    Nếu OID đã tồn tại:
        trả 409 Duplicate OID.
    """
    data = request.get_json(silent=True) or {}

    oid = data.get("oid")
    region = data.get("region")

    if not oid or not region:
        return jsonify({
            "error": "oid and region are required",
            "directory_instance": INSTANCE_NAME,
            "port": PORT,
        }), 400

    oid = oid.strip()
    region = region.upper().strip()

    if region not in VALID_REGIONS:
        return jsonify({
            "error": f"Invalid region: {region}. Must be one of {sorted(VALID_REGIONS)}",
            "directory_instance": INSTANCE_NAME,
            "port": PORT,
        }), 400

    conn = None
    cursor = None

    try:
        ensure_directory_table()

        conn = get_directory_connection()
        cursor = conn.cursor()

        cursor.execute(
            "SELECT region FROM directory WHERE oid = %s",
            (oid,)
        )
        row = cursor.fetchone()

        if row:
            return jsonify({
                "error": f"Duplicate OID: {oid} already exists in Directory at region {row[0]}",
                "oid": oid,
                "current_location": row[0],
                "directory_instance": INSTANCE_NAME,
                "port": PORT,
            }), 409

        cursor.execute(
            """
            INSERT INTO directory (oid, region)
            VALUES (%s, %s)
            """,
            (oid, region)
        )

        conn.commit()

        return jsonify({
            "status": "registered",
            "oid": oid,
            "location": region,
            "directory_instance": INSTANCE_NAME,
            "port": PORT,
        }), 201

    except Exception as exc:
        if conn is not None:
            conn.rollback()

        print("ERROR in /register:", repr(exc))
        return jsonify({
            "error": str(exc),
            "type": type(exc).__name__,
            "directory_instance": INSTANCE_NAME,
            "port": PORT,
        }), 500

    finally:
        close_db(conn, cursor)


@app.route("/update", methods=["PUT"])
def update():
    """
    API cập nhật vị trí hiện tại của OID khi move user.

    Input JSON:
        {
            "oid": "...",
            "new_region": "EU",
            "expected_old_region": "NA"
        }

    expected_old_region dùng để chống update nhầm:
        - Nếu client nghĩ object ở NA nhưng Directory hiện đã là EU,
          server trả 409 thay vì update bừa.
    """
    data = request.get_json(silent=True) or {}

    oid = data.get("oid")
    new_region = data.get("new_region")
    expected_old_region = data.get("expected_old_region")

    if not oid or not new_region:
        return jsonify({
            "error": "oid and new_region are required",
            "directory_instance": INSTANCE_NAME,
            "port": PORT,
        }), 400

    oid = oid.strip()
    new_region = new_region.upper().strip()

    if expected_old_region:
        expected_old_region = expected_old_region.upper().strip()

    if new_region not in VALID_REGIONS:
        return jsonify({
            "error": f"Invalid region: {new_region}. Must be one of {sorted(VALID_REGIONS)}",
            "directory_instance": INSTANCE_NAME,
            "port": PORT,
        }), 400

    conn = None
    cursor = None

    try:
        ensure_directory_table()

        conn = get_directory_connection()
        cursor = conn.cursor()

        cursor.execute(
            "SELECT region FROM directory WHERE oid = %s",
            (oid,)
        )
        row = cursor.fetchone()

        if not row:
            return jsonify({
                "error": "OID not found",
                "oid": oid,
                "directory_instance": INSTANCE_NAME,
                "port": PORT,
            }), 404

        old_region = str(row[0])

        if expected_old_region and old_region != expected_old_region:
            return jsonify({
                "error": "Directory changed before update",
                "oid": oid,
                "actual_old_region": old_region,
                "expected_old_region": expected_old_region,
                "directory_instance": INSTANCE_NAME,
                "port": PORT,
            }), 409

        cursor.execute(
            """
            UPDATE directory
            SET region = %s
            WHERE oid = %s
            """,
            (new_region, oid)
        )

        conn.commit()

        return jsonify({
            "status": "updated",
            "oid": oid,
            "old_location": old_region,
            "new_location": new_region,
            "directory_instance": INSTANCE_NAME,
            "port": PORT,
        })

    except Exception as exc:
        if conn is not None:
            conn.rollback()

        print("ERROR in /update:", repr(exc))
        return jsonify({
            "error": str(exc),
            "type": type(exc).__name__,
            "directory_instance": INSTANCE_NAME,
            "port": PORT,
        }), 500

    finally:
        close_db(conn, cursor)


if __name__ == "__main__":
    """
    Điểm chạy server.

    Ví dụ:
        python directory_server.py 5000
        python directory_server.py 5010
        python directory_server.py 5020
    """
    print(f"Directory Server running at http://localhost:{PORT}")
    print(f"Instance: {INSTANCE_NAME}")
    print("Storage: distributed MySQL server")
    print("Directory DB:", get_directory_db_config())
    print("RUNNING FILE:", __file__)

    app.run(
        host="0.0.0.0",
        port=PORT,
        debug=False,
        use_reloader=False
    )
