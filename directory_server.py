import os
import sys
from flask import Flask, request, jsonify
from db import get_connection, VALID_REGIONS

# ============================================================
# DIRECTORY SERVER - MYSQL VERSION WITH REPLICA SUPPORT
#
# Vai trò:
#   - Directory Server không lưu User object đầy đủ.
#   - Nó chỉ lưu mapping: OID -> Region.
#   - Ví dụ: OID abc-123 đang nằm ở region EU.
#
# Bảng MySQL dùng:
#   - directory(oid, region, updated_at)
#
# Có thể chạy nhiều Directory Server cùng lúc:
#   python directory_server.py 5000
#   python directory_server.py 5010
#   python directory_server.py 5020
#
# Tất cả Directory Server đều dùng chung bảng MySQL directory.
# Vì vậy nếu một Directory Server process chết, client có thể dùng
# Directory Server replica khác để tiếp tục lookup OID.
# ============================================================

app = Flask(__name__)

# PORT lấy theo thứ tự ưu tiên:
#   1. Biến môi trường DIRECTORY_PORT
#   2. Tham số dòng lệnh, ví dụ: python directory_server.py 5010
#   3. Mặc định là 5000
PORT = int(os.getenv("DIRECTORY_PORT", sys.argv[1] if len(sys.argv) > 1 else 5000))

# INSTANCE_NAME dùng để phân biệt các Directory Server replica.
# Ví dụ:
#   directory-5000
#   directory-5010
#   directory-5020
INSTANCE_NAME = os.getenv("DIRECTORY_NAME", f"directory-{PORT}")


def close_db(conn=None, cursor=None):
    """
    Đóng cursor và connection MySQL an toàn.

    Vì sao cần hàm này?
    - Sau mỗi lần query MySQL, ta nên đóng cursor và connection.
    - Nếu không đóng, chương trình có thể giữ nhiều kết nối dư thừa.
    - Hàm này được gọi trong finally để đảm bảo dù thành công hay lỗi vẫn đóng DB.
    """
    try:
        if cursor is not None:
            cursor.close()
    finally:
        if conn is not None:
            conn.close()


@app.errorhandler(Exception)
def handle_unexpected_error(exc):
    """
    Bắt các lỗi chưa được xử lý trong Flask.

    Mục đích:
    - Tránh việc trình duyệt hiện trang trắng Internal Server Error dạng HTML.
    - Trả lỗi dạng JSON để dễ debug.
    - Kèm theo tên instance và port để biết lỗi xảy ra ở Directory replica nào.
    """
    print("UNEXPECTED ERROR:", repr(exc))

    return jsonify({
        "error": str(exc),
        "type": type(exc).__name__,
        "directory_instance": INSTANCE_NAME,
        "port": PORT
    }), 500


@app.route("/", methods=["GET"])
def index():
    """
    API trang chủ của Directory Server.

    Khi mở:
        http://127.0.0.1:5000/

    Server sẽ trả thông tin tổng quan:
    - Server còn sống.
    - Đang dùng MySQL.
    - Port hiện tại.
    - Các API đang hỗ trợ.
    """
    return jsonify({
        "service": "Directory Server",
        "instance": INSTANCE_NAME,
        "status": "alive",
        "storage": "mysql",
        "port": PORT,
        "role": "directory_replica",
        "shared_table": "directory",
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
    API kiểm tra Directory Server có đang sống không.

    Demo UI dùng API này để hiển thị:
        Directory: ALIVE

    Nếu chạy nhiều Directory Server, response sẽ cho biết
    request đang đi vào instance nào và port nào.
    """
    return jsonify({
        "status": "alive",
        "service": "directory",
        "instance": INSTANCE_NAME,
        "storage": "mysql",
        "port": PORT
    })


@app.route("/test-db", methods=["GET"])
def test_db():
    """
    API kiểm tra kết nối MySQL.

    Chức năng:
    1. Kết nối tới MySQL.
    2. Kiểm tra đang dùng database nào.
    3. Đếm số dòng trong bảng directory.
    4. Trả kết quả về cho client.

    Dùng để debug khi UI không hiện OID.
    Nếu directory_count = 300 nghĩa là bảng directory đã có 300 OID.
    """
    conn = None
    cursor = None

    try:
        conn = get_connection()
        cursor = conn.cursor()

        # Kiểm tra tên database đang kết nối.
        cursor.execute("SELECT DATABASE()")
        database_name = cursor.fetchone()[0]

        # Đếm số OID trong bảng directory.
        cursor.execute("SELECT COUNT(*) FROM directory")
        total_directory = cursor.fetchone()[0]

        return jsonify({
            "status": "ok",
            "database": database_name,
            "directory_count": int(total_directory),
            "directory_instance": INSTANCE_NAME,
            "port": PORT
        })

    except Exception as exc:
        return jsonify({
            "status": "error",
            "error": str(exc),
            "type": type(exc).__name__,
            "directory_instance": INSTANCE_NAME,
            "port": PORT
        }), 500

    finally:
        close_db(conn, cursor)


@app.route("/all", methods=["GET"])
def get_all_directory():
    """
    API lấy toàn bộ mapping OID -> Region.

    Demo UI dùng API này để hiển thị phần:
        Directory Mapping Preview

    Luồng xử lý:
    1. Kết nối MySQL.
    2. SELECT oid, region FROM directory.
    3. Chuyển kết quả thành dictionary:
        {
            "oid1": "NA",
            "oid2": "EU",
            "oid3": "ASIA"
        }
    4. Trả về JSON cho Demo UI.
    """
    conn = None
    cursor = None

    try:
        conn = get_connection()
        cursor = conn.cursor()

        cursor.execute("SELECT oid, region FROM directory ORDER BY oid")
        rows = cursor.fetchall()

        directory = {}

        # rows có dạng:
        # [
        #   ("oid-1", "NA"),
        #   ("oid-2", "EU")
        # ]
        # Ta đổi thành dictionary cho Demo UI dễ dùng.
        for oid, region in rows:
            directory[str(oid)] = str(region)

        return jsonify({
            "count": len(directory),
            "directory": directory,
            "directory_instance": INSTANCE_NAME,
            "port": PORT
        })

    except Exception as exc:
        print("ERROR in /all:", repr(exc))
        return jsonify({
            "error": str(exc),
            "type": type(exc).__name__,
            "directory_instance": INSTANCE_NAME,
            "port": PORT
        }), 500

    finally:
        close_db(conn, cursor)


@app.route("/lookup/<oid>", methods=["GET"])
def lookup(oid):
    """
    API lookup OID.

    Đây là API quan trọng nhất của Directory Server.

    Input:
        OID

    Output:
        Region hiện tại của OID.

    Ví dụ:
        GET /lookup/abc-123

    Nếu bảng directory có:
        abc-123 -> EU

    Thì API trả:
        {
            "oid": "abc-123",
            "location": "EU"
        }

    Demo Query User by OID dùng API này trước,
    sau đó mới gọi đúng Regional Node.
    """
    conn = None
    cursor = None

    try:
        conn = get_connection()
        cursor = conn.cursor()

        # Tìm region hiện tại của OID trong bảng directory.
        cursor.execute(
            "SELECT region FROM directory WHERE oid = %s",
            (oid,)
        )
        row = cursor.fetchone()

        # Nếu không tìm thấy OID thì trả 404.
        if not row:
            return jsonify({
                "error": f"OID {oid} not found",
                "directory_instance": INSTANCE_NAME,
                "port": PORT
            }), 404

        return jsonify({
            "oid": oid,
            "location": str(row[0]),
            "directory_instance": INSTANCE_NAME,
            "port": PORT
        })

    except Exception as exc:
        print("ERROR in /lookup:", repr(exc))
        return jsonify({
            "error": str(exc),
            "type": type(exc).__name__,
            "directory_instance": INSTANCE_NAME,
            "port": PORT
        }), 500

    finally:
        close_db(conn, cursor)


@app.route("/register", methods=["POST"])
def register():
    """
    API đăng ký OID mới vào Directory.

    Dùng khi:
    - Tạo User object thủ công trong Demo UI.
    - User đã được insert vào Regional Node.
    - Sau đó cần đăng ký mapping OID -> Region vào Directory.

    Input JSON:
        {
            "oid": "...",
            "region": "EU"
        }

    Luồng xử lý:
    1. Kiểm tra oid và region có tồn tại không.
    2. Kiểm tra region có hợp lệ không.
    3. Kiểm tra OID có bị trùng trong Directory không.
    4. Nếu chưa trùng, INSERT vào bảng directory.
    5. Nếu trùng, trả lỗi 409 Duplicate OID.

    Lý do kiểm tra duplicate:
    - OID là định danh object.
    - Không được tạo 2 object khác nhau cùng OID.
    """
    data = request.get_json(silent=True) or {}

    oid = data.get("oid")
    region = data.get("region")

    if not oid or not region:
        return jsonify({
            "error": "oid and region are required",
            "directory_instance": INSTANCE_NAME,
            "port": PORT
        }), 400

    oid = oid.strip()
    region = region.upper().strip()

    # Chỉ cho phép region thuộc NA, EU, ASIA.
    if region not in VALID_REGIONS:
        return jsonify({
            "error": f"Invalid region: {region}. Must be one of {sorted(VALID_REGIONS)}",
            "directory_instance": INSTANCE_NAME,
            "port": PORT
        }), 400

    conn = None
    cursor = None

    try:
        conn = get_connection()
        cursor = conn.cursor()

        # Kiểm tra OID đã tồn tại chưa.
        cursor.execute(
            "SELECT region FROM directory WHERE oid = %s",
            (oid,)
        )
        row = cursor.fetchone()

        # Nếu OID đã có thì không cho register nữa.
        if row:
            return jsonify({
                "error": f"Duplicate OID: {oid} already exists in Directory at region {row[0]}",
                "oid": oid,
                "current_location": row[0],
                "directory_instance": INSTANCE_NAME,
                "port": PORT
            }), 409

        # Insert mapping mới: OID -> Region.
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
            "port": PORT
        }), 201

    except Exception as exc:
        # Nếu insert lỗi thì rollback để không ghi dữ liệu nửa vời.
        if conn is not None:
            conn.rollback()

        print("ERROR in /register:", repr(exc))
        return jsonify({
            "error": str(exc),
            "type": type(exc).__name__,
            "directory_instance": INSTANCE_NAME,
            "port": PORT
        }), 500

    finally:
        close_db(conn, cursor)


@app.route("/update", methods=["PUT"])
def update():
    """
    API cập nhật vị trí hiện tại của OID.

    Dùng khi move user từ region này sang region khác.

    Input JSON:
        {
            "oid": "...",
            "new_region": "EU",
            "expected_old_region": "NA"
        }

    Ý nghĩa:
    - oid: user cần move.
    - new_region: region mới sau khi move.
    - expected_old_region: region cũ mà client nghĩ là đúng.

    Vì sao cần expected_old_region?
    - Để tránh update nhầm nếu Directory đã bị thay đổi trước đó.
    - Ví dụ client nghĩ user ở NA, nhưng Directory hiện tại đã là EU.
    - Khi đó server trả 409 thay vì update bừa.

    Luồng xử lý:
    1. Kiểm tra input.
    2. Kiểm tra new_region hợp lệ.
    3. Tìm OID trong bảng directory.
    4. So sánh old_region hiện tại với expected_old_region.
    5. Nếu khớp thì UPDATE directory SET region = new_region.
    6. Commit và trả kết quả.
    """
    data = request.get_json(silent=True) or {}

    oid = data.get("oid")
    new_region = data.get("new_region")
    expected_old_region = data.get("expected_old_region")

    if not oid or not new_region:
        return jsonify({
            "error": "oid and new_region are required",
            "directory_instance": INSTANCE_NAME,
            "port": PORT
        }), 400

    oid = oid.strip()
    new_region = new_region.upper().strip()

    if expected_old_region:
        expected_old_region = expected_old_region.upper().strip()

    if new_region not in VALID_REGIONS:
        return jsonify({
            "error": f"Invalid region: {new_region}. Must be one of {sorted(VALID_REGIONS)}",
            "directory_instance": INSTANCE_NAME,
            "port": PORT
        }), 400

    conn = None
    cursor = None

    try:
        conn = get_connection()
        cursor = conn.cursor()

        # Lấy region hiện tại của OID.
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
                "port": PORT
            }), 404

        old_region = str(row[0])

        # Nếu client truyền expected_old_region,
        # ta kiểm tra xem Directory hiện tại có đúng như client nghĩ không.
        if expected_old_region and old_region != expected_old_region:
            return jsonify({
                "error": "Directory changed before update",
                "oid": oid,
                "actual_old_region": old_region,
                "expected_old_region": expected_old_region,
                "directory_instance": INSTANCE_NAME,
                "port": PORT
            }), 409

        # Cập nhật mapping OID -> Region mới.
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
            "port": PORT
        })

    except Exception as exc:
        if conn is not None:
            conn.rollback()

        print("ERROR in /update:", repr(exc))
        return jsonify({
            "error": str(exc),
            "type": type(exc).__name__,
            "directory_instance": INSTANCE_NAME,
            "port": PORT
        }), 500

    finally:
        close_db(conn, cursor)


if __name__ == "__main__":
    """
    Điểm bắt đầu chạy server.

    Ví dụ chạy:
        python directory_server.py 5000
        python directory_server.py 5010
        python directory_server.py 5020

    Mỗi lệnh tạo một Directory Server process riêng.
    Các process này cùng đọc/ghi bảng MySQL directory.
    """
    print(f"Directory Server running at http://localhost:{PORT}")
    print(f"Instance: {INSTANCE_NAME}")
    print("Storage: MySQL")
    print("Shared table: directory")
    print("RUNNING FILE:", __file__)

    app.run(
        host="0.0.0.0",
        port=PORT,
        debug=False,
        use_reloader=False
    )