from flask import Flask, request, jsonify
import json
import sys
from db import get_node_connection, get_node_db_config, user_table, VALID_REGIONS

# ============================================================
# REGIONAL NODE - MULTI MYSQL SERVER VERSION
#
# Vai trò:
#   - Mỗi Regional Node lưu User object của một region.
#   - Node không biết toàn bộ hệ thống, chỉ biết DB riêng của nó.
#
# Chạy:
#   python regional_node.py NA 5001
#   python regional_node.py EU 5002
#   python regional_node.py ASIA 5003
#
# Database server tương ứng:
#   NA   -> MySQL 127.0.0.1:3311, database node_na_db, table users
#   EU   -> MySQL 127.0.0.1:3312, database node_eu_db, table users
#   ASIA -> MySQL 127.0.0.1:3313, database node_asia_db, table users
#
# API chính:
#   GET    /health
#   GET    /user/<oid>
#   POST   /user
#   DELETE /user/<oid>
# ============================================================


# Lấy region và port từ tham số dòng lệnh.
# Ví dụ:
#   python regional_node.py EU 5002
region = sys.argv[1].upper() if len(sys.argv) > 1 else "NA"
port = int(sys.argv[2]) if len(sys.argv) > 2 else 5001

if region not in VALID_REGIONS:
    raise ValueError(f"Invalid region: {region}. Use NA, EU, or ASIA.")

TABLE_NAME = user_table()#Lấy tên bảng
app = Flask(__name__)


def close_db(conn=None, cursor=None):
    """
    Đóng cursor và connection MySQL an toàn.
    """
    try:
        if cursor is not None:
            cursor.close()
    finally:
        if conn is not None:
            conn.close()


def ensure_users_table():
    """
    Tạo bảng users nếu chưa tồn tại trong database của node hiện tại.

    Bảng users nằm trong database riêng của từng node:
        node_na_db.users
        node_eu_db.users
        node_asia_db.users
    """
    conn = None
    cursor = None

    try:
        conn = get_node_connection(region)
        cursor = conn.cursor()
        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS users (
                oid VARCHAR(36) PRIMARY KEY,
                username VARCHAR(100) NOT NULL,
                bio TEXT,
                region ENUM('NA', 'EU', 'ASIA') NOT NULL,
                interests JSON,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                    ON UPDATE CURRENT_TIMESTAMP
            )
            """
        )
        conn.commit()
    finally:
        close_db(conn, cursor)


def row_to_user(row):
    """
    Chuyển một dòng MySQL thành User object dạng JSON/Python dict.

    Input:
        row từ cursor(dictionary=True)

    Output:
        {
            "oid": "...",
            "username": "...",
            "bio": "...",
            "region": "EU",
            "interests": [...]
        }

    Vì cột interests lưu dạng JSON nên khi đọc lên có thể là chuỗi JSON.
    Hàm này parse chuỗi JSON thành list Python.
    """
    if not row:
        return None

    interests = row.get("interests")

    if isinstance(interests, str):
        try:
            interests = json.loads(interests)
        except json.JSONDecodeError:
            interests = []

    return {
        "oid": row["oid"],
        "username": row["username"],
        "bio": row["bio"],
        "region": row["region"],
        "interests": interests or []
    }


@app.errorhandler(Exception)
def handle_unexpected_error(exc):
    """
    Bắt lỗi chưa xử lý và trả về JSON.
    Demo UI/client dễ đọc lỗi.
    Biết lỗi xảy ra ở node nào.
    Biết node đang kết nối database nào.
    Giúp Demo UI/client không nhận trang HTML lỗi khó đọc.
    """
    print("UNEXPECTED ERROR:", repr(exc))
    return jsonify({
        "error": str(exc),
        "type": type(exc).__name__,
        "region": region,
        "port": port,
        "database_server": get_node_db_config(region),
    }), 500


@app.route("/user/<oid>", methods=["GET"])
def get_user(oid):
    """
    API lấy User object theo OID từ node hiện tại.

    Ví dụ Node EU:
        GET http://127.0.0.1:5002/user/<oid>

    SQL:
        SELECT ... FROM users WHERE oid = %s

    Nếu không tìm thấy:
        trả 404.
    """
    conn = None
    cursor = None

    try:
        ensure_users_table()

        conn = get_node_connection(region)
        cursor = conn.cursor(dictionary=True)

        cursor.execute(
            f"SELECT oid, username, bio, region, interests FROM {TABLE_NAME} WHERE oid = %s",
            (oid,)
        )

        row = cursor.fetchone()
        user = row_to_user(row)

        if not user:
            return jsonify({
                "error": f"User {oid} not found in {region}"
            }), 404

        return jsonify(user)

    finally:
        close_db(conn, cursor)


@app.route("/user", methods=["POST"])
def create_user():
    """
    API tạo/copy User object vào node hiện tại.

    Dùng trong:
        - move user sang region mới.
        - create user thủ công từ Demo UI.

    Input JSON:
        {
            "oid": "...",
            "username": "...",
            "bio": "...",
            "region": "EU",
            "interests": [...]
        }

    Lưu ý:
        - Node hiện tại quyết định region lưu.
        - Nếu chạy Node EU thì object được lưu với region = EU.
    """
    user = request.get_json(silent=True) or {}

    oid = user.get("oid")
    username = user.get("username")
    bio = user.get("bio", "")
    interests = user.get("interests", [])

    if not oid:
        return jsonify({"error": "OID is required"}), 400

    if not username:
        return jsonify({"error": "username is required"}), 400

    conn = None
    cursor = None

    try:
        ensure_users_table()

        conn = get_node_connection(region)
        cursor = conn.cursor()

        cursor.execute(
            f"""
            INSERT INTO {TABLE_NAME} (oid, username, bio, region, interests)
            VALUES (%s, %s, %s, %s, CAST(%s AS JSON))
            ON DUPLICATE KEY UPDATE
                username = VALUES(username),
                bio = VALUES(bio),
                region = VALUES(region),
                interests = VALUES(interests)
            """,
            (
                oid,
                username,
                bio,
                region,
                json.dumps(interests, ensure_ascii=False),
            )
        )

        conn.commit()

        return jsonify({
            "status": "created",
            "oid": oid,
            "region": region,
            "database_server": get_node_db_config(region),#Kết nối database của node hiện tại
        }), 201

    except Exception:
        if conn is not None:
            conn.rollback()
        raise

    finally:
        close_db(conn, cursor)


@app.route("/user/<oid>", methods=["DELETE"])
def delete_user(oid):
    """
    API xóa User object khỏi node hiện tại.

    Dùng trong:
        - move thành công: xóa old copy.
        - rollback: xóa copy mới nếu Directory update/register lỗi.
    """
    conn = None
    cursor = None

    try:
        ensure_users_table()

        conn = get_node_connection(region)
        cursor = conn.cursor()

        cursor.execute(
            f"DELETE FROM {TABLE_NAME} WHERE oid = %s",
            (oid,)
        )

        affected = cursor.rowcount
        conn.commit()

        if affected > 0:
            return jsonify({
                "status": "deleted",
                "oid": oid,
                "region": region
            })

        return jsonify({
            "status": "not_found",
            "oid": oid,
            "region": region
        }), 404

    except Exception:
        if conn is not None:
            conn.rollback()
        raise

    finally:
        close_db(conn, cursor)


@app.route("/health", methods=["GET"])
def health():
    """
    Kiểm tra node hiện tại có alive không và DB có kết nối được không.
    API health check của Regional Node.

    Trả về:
        - process Flask có alive không.
        - region hiện tại.
        - port hiện tại.
        - database server riêng của node.
        - database_status: ok/error.
    """
    db_status = "unknown"
    db_error = None
    total_users = None
    conn = None
    cursor = None

    try:
        ensure_users_table()

        conn = get_node_connection(region)
        cursor = conn.cursor()
        cursor.execute("SELECT COUNT(*) FROM users")
        total_users = int(cursor.fetchone()[0])
        db_status = "ok"
    except Exception as exc:
        db_status = "error"
        db_error = str(exc)
    finally:
        close_db(conn, cursor)

    return jsonify({
        "status": "alive",
        "region": region,
        "port": port,
        "storage": "distributed_mysql_server",
        "table": TABLE_NAME,
        "database_status": db_status,
        "database_error": db_error,
        "total_users": total_users,
        "database_server": get_node_db_config(region),
    })


if __name__ == "__main__":
    print(f"Regional Node {region} running at http://localhost:{port}")
    print("Storage: distributed MySQL server")
    print("Database:", get_node_db_config(region))
    print("Table:", TABLE_NAME)

    app.run(
        host="0.0.0.0",
        port=port,
        debug=False,
        use_reloader=False
    )
