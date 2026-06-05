import os
import mysql.connector

# ============================================================
# DATABASE CONNECTION HELPER - MULTI MYSQL SERVER VERSION
#
# Mục tiêu:
#   - Không dùng một database tập trung chứa tất cả bảng nữa.
#   - Mỗi thành phần chính có một MySQL Server riêng.
#
# Kiến trúc database server giả lập:
#   1. Directory MySQL Server
#      - Host: 127.0.0.1
#      - Port: 3310
#      - Database: directory_db
#      - Table: directory
#
#   2. NA MySQL Server
#      - Host: 127.0.0.1
#      - Port: 3311
#      - Database: node_na_db
#      - Table: users
#
#   3. EU MySQL Server
#      - Host: 127.0.0.1
#      - Port: 3312
#      - Database: node_eu_db
#      - Table: users
#
#   4. ASIA MySQL Server
#      - Host: 127.0.0.1
#      - Port: 3313
#      - Database: node_asia_db
#      - Table: users
#
# Ý nghĩa CSDL phân tán:
#   - Directory Server chỉ kết nối Directory DB.
#   - Node NA chỉ kết nối NA DB.
#   - Node EU chỉ kết nối EU DB.
#   - Node ASIA chỉ kết nối ASIA DB.
#   - Không còn 1 database duy nhất chứa directory/users_na/users_eu/users_asia.
#
# Cách đổi cấu hình:
#   Có thể đổi bằng biến môi trường, ví dụ:
#       $env:MYSQL_PASSWORD="123456"
#       $env:DIRECTORY_DB_PORT="3310"
#       $env:NODE_NA_DB_PORT="3311"
#
# Lưu ý:
#   - File này không tự tạo database server.
#   - Database server được tạo bằng docker-compose.yml.
# ============================================================


# Các region hợp lệ trong bài.
VALID_REGIONS = {"NA", "EU", "ASIA"}


def _env_int(name, default_value):
    """
    Đọc biến môi trường dạng số nguyên.

    Ví dụ:
        DIRECTORY_DB_PORT=3310

    Nếu biến môi trường không tồn tại:
        dùng default_value.

    Vì sao cần?
        os.getenv() luôn trả chuỗi.
        Port MySQL cần kiểu int.
    """
    return int(os.getenv(name, str(default_value)))


def _mysql_config(prefix, default_port, default_database):
    """
    Tạo dictionary cấu hình kết nối MySQL.

    Input:
        prefix:
            Tên nhóm biến môi trường.
            Ví dụ: DIRECTORY_DB, NODE_NA_DB.

        default_port:
            Port mặc định của MySQL Server.

        default_database:
            Tên database mặc định.

    Output:
        Dictionary đưa vào mysql.connector.connect(**config).

    Ví dụ với prefix DIRECTORY_DB:
        DIRECTORY_DB_HOST
        DIRECTORY_DB_PORT
        DIRECTORY_DB_USER
        DIRECTORY_DB_PASSWORD
        DIRECTORY_DB_NAME
    """
    return {
        "host": os.getenv(f"{prefix}_HOST", "127.0.0.1"),
        "port": _env_int(f"{prefix}_PORT", default_port),
        "user": os.getenv(f"{prefix}_USER", os.getenv("MYSQL_USER", "root")),
        "password": os.getenv(f"{prefix}_PASSWORD", os.getenv("MYSQL_PASSWORD", "123456")),
        "database": os.getenv(f"{prefix}_NAME", default_database),
    }


# Cấu hình MySQL Server riêng cho Directory.
DIRECTORY_DB_CONFIG = _mysql_config(
    prefix="DIRECTORY_DB",
    default_port=3310,
    default_database="directory_db",
)


# Cấu hình MySQL Server riêng cho từng Regional Node.
NODE_DB_CONFIGS = {
    "NA": _mysql_config(
        prefix="NODE_NA_DB",
        default_port=3311,
        default_database="node_na_db",
    ),
    "EU": _mysql_config(
        prefix="NODE_EU_DB",
        default_port=3312,
        default_database="node_eu_db",
    ),
    "ASIA": _mysql_config(
        prefix="NODE_ASIA_DB",
        default_port=3313,
        default_database="node_asia_db",
    ),
}


def public_config(config):
    """
    Trả về cấu hình DB để hiển thị/debug nhưng che password.

    Không nên in password thật ra console hoặc API.
    """
    safe = dict(config)
    safe["password"] = "***"
    return safe


def get_directory_connection():
    """
    Mở kết nối tới Directory MySQL Server.

    Dùng bởi:
        - directory_server.py
        - generate_data.py

    Kết nối tới:
        port 3310
        database directory_db
        table directory
    """
    return mysql.connector.connect(**DIRECTORY_DB_CONFIG)


def get_node_connection(region):
    """
    Mở kết nối tới MySQL Server của một Regional Node.

    Input:
        region: NA / EU / ASIA

    Ví dụ:
        get_node_connection("EU")
        -> kết nối MySQL port 3312, database node_eu_db.

    Dùng bởi:
        - regional_node.py
        - generate_data.py
    """
    region = region.upper()

    if region not in VALID_REGIONS:
        raise ValueError(f"Invalid region: {region}. Use NA, EU, or ASIA.")

    return mysql.connector.connect(**NODE_DB_CONFIGS[region])


def get_node_db_config(region):
    """
    Lấy cấu hình DB của một Regional Node để hiển thị/debug.

    Không trả password thật.
    """
    region = region.upper()

    if region not in VALID_REGIONS:
        raise ValueError(f"Invalid region: {region}. Use NA, EU, or ASIA.")

    return public_config(NODE_DB_CONFIGS[region])


def get_directory_db_config():
    """
    Lấy cấu hình DB của Directory Server để hiển thị/debug.

    Không trả password thật.
    """
    return public_config(DIRECTORY_DB_CONFIG)


def user_table():
    """
    Trả tên bảng lưu User object trong từng node database.

    Vì mỗi node đã có database riêng nên bảng user ở tất cả node đều tên là:
        users

    Bản cũ:
        users_na, users_eu, users_asia trong cùng 1 database.

    Bản mới:
        node_na_db.users
        node_eu_db.users
        node_asia_db.users
    """
    return "users"
