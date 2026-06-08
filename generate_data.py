import json #Chuyển danh sách interests[] thành JSON để lưu vào MySQL.
import uuid#Sinh OID duy nhất cho mỗi User object.
from faker import Faker#Tạo dữ liệu giả như username, bio, interests.
from db import (
    VALID_REGIONS,#Lấy thông tin DB của từng node để debug.
    get_directory_connection,#Kết nối tới directory_db port 3310.
    get_node_connection,#Kết nối tới DB node theo region: NA/EU/ASIA.
    get_directory_db_config,#Lấy thông tin Directory DB để in ra console, che password.
    get_node_db_config,#Lấy thông tin DB của từng node để debug.
    user_table,
)

# ============================================================
# GENERATE DATA - MULTI MYSQL SERVER VERSION
#
# Vai trò:
#   - Tạo dữ liệu demo 300 User object.
#   - Insert mapping OID -> Region vào Directory MySQL Server.
#   - Insert User object vào đúng MySQL Server của từng region.
#
# Kiến trúc database:
#   - Directory DB server: directory_db.directory
#   - NA DB server:        node_na_db.users
#   - EU DB server:        node_eu_db.users
#   - ASIA DB server:      node_asia_db.users
#
# Chạy:
#   python generate_data.py
#
# Kết quả mong đợi:
#   directory_db.directory = 300 rows
#   node_na_db.users       = 100 rows
#   node_eu_db.users       = 100 rows
#   node_asia_db.users     = 100 rows
# ============================================================

fake = Faker()
REGIONS = ["NA", "EU", "ASIA"]


def close_db(conn=None, cursor=None):
    """
    cursor = đối tượng dùng để chạy câu SQL
    conn = kết nối đến database
    Đóng cursor và connection an toàn.
    Sau khi dùng xong phải đóng lại để tránh treo kết nối.
    Hàm này dùng nhiều lần để đảm bảo kết nối MySQL được đóng đúng,
    kể cả khi chương trình có lỗi.
    """
    try:
        if cursor is not None:
            cursor.close()
    finally:
        if conn is not None:
            conn.close()


def ensure_directory_schema():
    """
    Tạo bảng directory nếu chưa tồn tại.

    Vì dùng nhiều MySQL Server container, khi container mới tạo có thể chưa có bảng.
    Hàm này giúp generate_data.py tự tạo bảng cần thiết.

    Bảng directory:
        oid: khóa chính, định danh object.
        region: vị trí hiện tại của OID.
        updated_at: thời điểm mapping được cập nhật.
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


def ensure_node_schema(region):
    """
    Tạo bảng users trong database của một Regional Node nếu chưa tồn tại.

    Input:
        region: NA / EU / ASIA

    Bảng users:
        oid: OID của object.
        username: tên đăng nhập.
        bio: tiểu sử.
        region: region hiện tại.
        interests: mảng sở thích, lưu dạng JSON.
        created_at/updated_at: thời gian tạo/cập nhật.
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


def ensure_all_schemas():
    """
    Tạo tất cả bảng cần thiết trên 4 MySQL Server.
Không cần tạo bảng thủ công nếu database mới tạo.
    Gồm:
        - directory_db.directory
        - node_na_db.users
        - node_eu_db.users
        - node_asia_db.users
    """
    ensure_directory_schema()

    for region in REGIONS:
        ensure_node_schema(region)


def generate_users(n=300):
    """
    Sinh n User object giả bằng Faker và UUID.

    Cách chia region:
        i % 3 để chia đều:
            0 -> NA
            1 -> EU
            2 -> ASIA

    Với n=300:
        NA   = 100
        EU   = 100
        ASIA = 100
    """
    users = []

    for i in range(n):
        region = REGIONS[i % len(REGIONS)]

        users.append({
            "oid": str(uuid.uuid4()),
            "username": fake.user_name(),
            "bio": fake.text(max_nb_chars=120),
            "region": region,
            "interests": [fake.word() for _ in range(3)]
        })

    return users


def clear_directory_data():
    """
    Xóa toàn bộ dữ liệu cũ trong Directory DB.

    Chỉ xóa bảng:
        directory_db.directory
    """
    conn = None
    cursor = None

    try:
        conn = get_directory_connection()
        cursor = conn.cursor()
        cursor.execute("DELETE FROM directory")
        conn.commit()
    finally:
        close_db(conn, cursor)


def clear_node_data(region):
    """
    Xóa toàn bộ dữ liệu cũ trong DB của một Regional Node.

    Ví dụ:
        region = EU
        -> xóa dữ liệu trong node_eu_db.users
    """
    conn = None
    cursor = None

    try:
        conn = get_node_connection(region)
        cursor = conn.cursor()
        cursor.execute("DELETE FROM users")
        conn.commit()
    finally:
        close_db(conn, cursor)


def clear_old_data():
    """
    Xóa dữ liệu cũ ở cả 4 database server.
Đảm bảo sau khi generate lại thì dữ liệu sạch:
Directory = 300
NA = 100
EU = 100
ASIA = 100

Nếu không xóa, có thể bị trùng OID hoặc dữ liệu cũ còn sót.
    Dùng trước khi generate lại dữ liệu mới để đảm bảo:
        directory = 300
        NA = 100
        EU = 100
        ASIA = 100
    """
    clear_directory_data()

    for region in REGIONS:
        clear_node_data(region)


def insert_directory_mapping(cursor, oid, region):
    """
    Insert mapping OID -> Region vào Directory DB.

    Ví dụ:
        oid abc-123 nằm ở EU
        -> directory_db.directory: abc-123 | EU
    """
    cursor.execute(
        """
        INSERT INTO directory (oid, region)
        VALUES (%s, %s)
        """,
        (oid, region)
    )


def insert_user_into_node(cursor, user):
    """
    Insert User object vào bảng users của Regional Node tương ứng.

    Vì mỗi node đã có database riêng, bảng luôn tên là users.
    Không còn users_na/users_eu/users_asia nữa.
    """
    cursor.execute(
        """
        INSERT INTO users (oid, username, bio, region, interests)
        VALUES (%s, %s, %s, %s, CAST(%s AS JSON))
        """,
        (
            user["oid"],
            user["username"],
            user["bio"],
            user["region"],
            json.dumps(user["interests"], ensure_ascii=False),
            """
            Vì sao dùng json.dumps()?

           Vì interests trong Python là list:

          ["AI", "music", "database"]

         Nhưng MySQL cột interests là JSON, nên cần chuyển list thành chuỗi JSON:

         ["AI", "music", "database"]
         Vì sao dùng CAST(%s AS JSON)?

        Để MySQL hiểu giá trị truyền vào là kiểu JSON.
"""
                )
            )
        
        
def insert_users(users):
            """
    Insert toàn bộ user vào hệ thống phân tán.

    Luồng:
        1. Tạo schema nếu chưa có.
        2. Xóa dữ liệu cũ.
        3. Mở connection tới Directory DB.
        4. Mở connection tới 3 Node DB.
        5. Với mỗi user:
            - Insert OID -> Region vào Directory DB.
            - Insert User object vào đúng Node DB.
        6. Commit tất cả connection.

    Nếu có lỗi:
        rollback tất cả connection để tránh ghi dữ liệu nửa vời.
    """
    ensure_all_schemas()
    clear_old_data()

    dir_conn = None
    dir_cursor = None
    node_conns = {}
    node_cursors = {}

    counts = {region: 0 for region in REGIONS}

    try:
        dir_conn = get_directory_connection()
        dir_cursor = dir_conn.cursor()

        for region in REGIONS:
            node_conns[region] = get_node_connection(region)
            node_cursors[region] = node_conns[region].cursor()

        for user in users:
            oid = user["oid"]
            region = user["region"]

            insert_directory_mapping(dir_cursor, oid, region)
            insert_user_into_node(node_cursors[region], user)

            counts[region] += 1

        dir_conn.commit()
        for conn in node_conns.values():
            conn.commit()

    except Exception:#Nếu lỗi thì rollback,Hủy các thay đổi chưa commit.
        if dir_conn is not None:
            dir_conn.rollback()
        for conn in node_conns.values():
            conn.rollback()
        raise

    finally:
        close_db(dir_conn, dir_cursor)
        for region in REGIONS:
            close_db(node_conns.get(region), node_cursors.get(region))

    print(f"Generated {len(users)} users into distributed MySQL servers")
    print("Directory DB:", get_directory_db_config())

    for region in REGIONS:
        print(f"- {region}: {counts[region]} users | DB:", get_node_db_config(region))


def print_check_queries():
    """
    In các câu SQL để kiểm tra dữ liệu trong MySQL Workbench.

    Dùng khi bảo vệ với thầy.
    """
    print("\nCheck data with:")
    print("Directory DB port 3310: SELECT COUNT(*) FROM directory;")
    print("NA DB port 3311:        SELECT COUNT(*) FROM users;")
    print("EU DB port 3312:        SELECT COUNT(*) FROM users;")
    print("ASIA DB port 3313:      SELECT COUNT(*) FROM users;")


if __name__ == "__main__":
    insert_users(generate_users(300))
    print_check_queries()
