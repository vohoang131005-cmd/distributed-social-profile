import json
import time
import requests

# ============================================================
# CLIENT FOR DISTRIBUTED SOCIAL MEDIA PROFILES
# DISTRIBUTED MYSQL SERVERS + DIRECTORY SERVER REPLICA FALLBACK
#
# Vai trò file này:
#   - Client terminal dùng để demo dự phòng ngoài Demo UI.
#   - Query User object bằng OID.
#   - Move User object sang region khác nhưng giữ nguyên OID.
#   - Demo failure case: kill Node B/EU, target node down, Directory replica fallback.
#
# Cách chạy hệ thống:
#   1) python generate_data.py
#
#   2) python directory_server.py 5000
#   3) python directory_server.py 5010
#   4) python directory_server.py 5020
#
#   5) python regional_node.py NA 5001
#   6) python regional_node.py EU 5002
#   7) python regional_node.py ASIA 5003
#
#   8) python client.py
#
# Ý tưởng Directory replica:
#   - Có nhiều Directory Server cùng đọc/ghi bảng MySQL directory.
#   - Nếu Directory 5000 chết, client thử Directory 5010.
#   - Nếu Directory 5010 chết, client thử Directory 5020.
#   - Nếu cả 3 Directory đều chết thì client mới báo lỗi.
# ============================================================


# ========================= CONFIG =========================

# Danh sách Directory Server replica.
# Tất cả Directory Server replicas cùng dùng Directory MySQL Server port 3310, database directory_db, table directory.
DIRECTORY_URLS = [
    "http://127.0.0.1:5000",
    "http://127.0.0.1:5010",
    "http://127.0.0.1:5020",
]

# Giữ lại biến này để dễ đọc, nhưng các hàm chính dùng DIRECTORY_URLS.
DIRECTORY_URL = DIRECTORY_URLS[0]

# Các Regional Node.
# Mỗi node tương ứng với một region và một bảng MySQL.
SITE_URLS = {
    "NA": "http://127.0.0.1:5001",
    "EU": "http://127.0.0.1:5002",
    "ASIA": "http://127.0.0.1:5003",
}

VALID_REGIONS = set(SITE_URLS.keys())


# ========================= BASIC HTTP HELPERS =========================

def safe_json_response(resp):
    """
    Chuyển response HTTP thành JSON nếu có thể.

    Nếu server trả JSON:
        -> return resp.json()

    Nếu server trả HTML/text:
        -> return {"raw_response": resp.text}

    Mục đích:
        - Tránh lỗi khi print response không phải JSON.
        - Giúp debug dễ hơn.
    """
    try:
        return resp.json()
    except ValueError:
        return {"raw_response": resp.text}


def directory_request(method, path, **kwargs):
    """
    Gửi request đến Directory Server có cơ chế fallback replica.

    Input:
        method: "GET", "POST", "PUT", ...
        path: ví dụ "/lookup/<oid>", "/all", "/update"
        kwargs: json=..., timeout=...

    Luồng xử lý:
        1. Thử Directory Server 5000.
        2. Nếu 5000 không phản hồi thì thử 5010.
        3. Nếu 5010 không phản hồi thì thử 5020.
        4. Nếu tất cả đều chết thì raise lỗi.

    Output:
        (resp, used_directory)

    Trong đó:
        resp: HTTP response.
        used_directory: URL Directory Server đã phản hồi.
    """
    timeout = kwargs.pop("timeout", 3)
    last_error = None

    for base_url in DIRECTORY_URLS:
        try:
            url = f"{base_url}{path}"
            resp = requests.request(method, url, timeout=timeout, **kwargs)
            return resp, base_url
        except requests.exceptions.RequestException as exc:
            last_error = exc
            print(f"Directory unavailable: {base_url} -> {exc}")

    raise requests.exceptions.RequestException(
        f"All Directory Servers are unavailable. Last error: {last_error}"
    )


def lookup_oid(oid):
    """
    Hỏi Directory Server xem OID hiện đang nằm ở region nào.

    Ví dụ:
        OID abc-123 -> Directory trả EU

    Luồng:
        Client -> Directory replica -> Directory MySQL Server port 3310 -> table directory
        Directory -> Client: location hiện tại của OID

    Nếu Directory 5000 chết:
        directory_request() tự thử 5010 hoặc 5020.
    """
    try:
        resp, used_directory = directory_request("GET", f"/lookup/{oid}", timeout=2)

        if resp.status_code == 200:
            data = resp.json()
            location = data.get("location")
            print(f"Directory lookup used: {used_directory} | {oid} -> {location}")
            return location

        print(f"OID {oid} not found in Directory. Response: {safe_json_response(resp)}")
        return None

    except requests.exceptions.RequestException as exc:
        print(f"All Directory Servers unavailable: {exc}")
        return None


def fetch_user(region, oid, retries=3):
    """
    Lấy User object từ Regional Node.

    Input:
        region: NA/EU/ASIA
        oid: OID cần truy xuất
        retries: số lần thử lại nếu node down

    Luồng:
        1. Xác định URL node theo region.
        2. Gọi GET /user/<oid>.
        3. Nếu node down thì retry tối đa retries lần.
        4. Nếu vẫn lỗi thì trả thông báo rõ ràng.

    Ý nghĩa:
        - Demo failure case không crash.
        - Client báo lỗi có kiểm soát khi node bị kill.
    """
    site_url = SITE_URLS.get(region)

    if not site_url:
        return None, f"Unknown region: {region}"

    last_error = None

    for attempt in range(1, retries + 1):
        try:
            resp = requests.get(f"{site_url}/user/{oid}", timeout=3)

            if resp.status_code == 200:
                return resp.json(), None

            return None, f"User {oid} not found in {region}. Response: {safe_json_response(resp)}"

        except requests.exceptions.RequestException as exc:
            last_error = f"Retry {attempt}/{retries}: cannot connect to {region}: {exc}"
            print(last_error)
            time.sleep(1)

    return None, f"Cannot connect to {region} after {retries} retries. Last error: {last_error}"


def post_user(region, user):
    """
    Insert/copy User object sang Regional Node.

    Dùng trong luồng move:
        - Copy user từ old_region sang new_region.
        - OID giữ nguyên.
        - Field region được đổi thành new_region.

    Thành công khi Regional Node trả status code 201.
    """
    try:
        resp = requests.post(f"{SITE_URLS[region]}/user", json=user, timeout=3)
        return resp.status_code == 201, resp.text
    except requests.exceptions.RequestException as exc:
        return False, str(exc)


def delete_user(region, oid):
    """
    Xóa User object khỏi Regional Node.

    Dùng trong 2 trường hợp:
        1. Move thành công -> xóa old copy ở old_region.
        2. Directory update thất bại -> xóa copy mới ở new_region để rollback.

    Trả True nếu:
        - Xóa thành công, hoặc
        - Object không tồn tại nữa.
    """
    try:
        resp = requests.delete(f"{SITE_URLS[region]}/user/{oid}", timeout=3)
        return resp.status_code in (200, 404), resp.text
    except requests.exceptions.RequestException as exc:
        return False, str(exc)


# ========================= CORE FEATURES =========================

def get_user(oid):
    """
    Truy vấn User bằng OID.

    Đây là luồng chính của đề tài:
        Client chỉ biết OID.
        Client hỏi Directory: OID này đang ở region nào?
        Client gọi đúng Regional Node để lấy User object.

    Ý nghĩa CSDL phân tán:
        - Chứng minh location transparency.
        - Client không cần biết trước object nằm ở NA/EU/ASIA.
    """
    print(f"\nLooking up OID: {oid}")

    region = lookup_oid(oid)

    if not region:
        print("ERROR: Cannot locate OID")
        return {"error": "Cannot locate OID"}

    print(f"Directory says {oid} is in {region}")

    user, error = fetch_user(region, oid)

    if error:
        print(f"ERROR: {error}")
        return {"error": error}

    print("User object returned:")
    print(json.dumps(user, indent=2, ensure_ascii=False))

    return user


def move_user(oid, new_region):
    """
    Di chuyển User sang region mới nhưng giữ nguyên OID.

    Thứ tự an toàn:
        1. Lookup old_region từ Directory.
        2. Fetch User object từ old_region.
        3. Insert User object sang new_region với cùng OID.
        4. Update Directory: OID -> new_region.
        5. Nếu Directory update thành công, delete old copy.
        6. Nếu Directory update thất bại, rollback bằng cách xóa copy mới.

    Vì sao cần rollback?
        Nếu insert sang node mới thành công nhưng Directory update lỗi,
        hệ thống sẽ có 2 bản object ở 2 node khác nhau.
        Vì vậy phải xóa bản copy mới để dữ liệu không bị lệch.

    Directory replica:
        Bước update Directory dùng directory_request().
        Nếu Directory 5000 chết, client tự thử 5010 hoặc 5020.
    """
    new_region = new_region.upper().strip()

    print(f"\nMoving OID {oid} to {new_region}")

    if new_region not in VALID_REGIONS:
        return {"error": f"Invalid target region: {new_region}. Must be one of {sorted(VALID_REGIONS)}"}

    old_region = lookup_oid(oid)

    if not old_region:
        return {"error": "Cannot find old region"}

    if old_region == new_region:
        return {
            "success": True,
            "message": "User already in target region",
            "oid": oid,
            "region": old_region
        }

    user, error = fetch_user(old_region, oid)

    if error:
        return {"error": f"Cannot fetch user from {old_region}: {error}"}

    moved_user = dict(user)
    moved_user["oid"] = oid
    moved_user["region"] = new_region

    ok, msg = post_user(new_region, moved_user)

    if not ok:
        return {"error": f"Cannot create user in {new_region}: {msg}"}

    try:
        update_resp, used_directory = directory_request(
            "PUT",
            "/update",
            json={
                "oid": oid,
                "new_region": new_region,
                "expected_old_region": old_region
            },
            timeout=3
        )

        if update_resp.status_code != 200:
            delete_user(new_region, oid)
            return {
                "error": (
                    "Directory update failed. Rolled back new copy. "
                    f"Used Directory: {used_directory}. Response: {update_resp.text}"
                )
            }

        delete_ok, delete_msg = delete_user(old_region, oid)

        if not delete_ok:
            return {
                "warning": "Move mostly completed, but old copy could not be deleted",
                "oid": oid,
                "old_region": old_region,
                "new_region": new_region,
                "delete_error": delete_msg
            }

        print(f"Move successful. OID is unchanged: {oid}")
        print(f"Directory update used: {used_directory}")

        return {
            "success": True,
            "oid": oid,
            "old_region": old_region,
            "new_region": new_region,
            "directory_used": used_directory,
            "message": "OID is unchanged"
        }

    except requests.exceptions.RequestException as exc:
        delete_user(new_region, oid)
        return {"error": f"Move failed and new copy was rolled back: {exc}"}


# ========================= DIRECTORY SAMPLE HELPERS =========================

def load_directory_mapping():
    """
    Lấy toàn bộ mapping OID -> Region từ Directory Server.

    Bản hiện tại không đọc file JSON local nữa.
    Hàm này gọi API /all của Directory Server để lấy mapping từ Directory DB server.

    Có hỗ trợ Directory replica fallback.
    """
    try:
        resp, used_directory = directory_request("GET", "/all", timeout=3)

        if resp.status_code == 200:
            data = resp.json()
            print(f"Loaded directory mapping from: {used_directory}")
            return data.get("directory", {})

        print(f"Cannot load directory from server. Response: {safe_json_response(resp)}")
        return {}

    except requests.exceptions.RequestException as exc:
        print(f"Cannot connect to any Directory Server to load OID samples: {exc}")
        return {}


def first_oid_in_region(target_region=None):
    """
    Lấy OID đầu tiên trong Directory.

    Nếu target_region được truyền vào:
        - Chỉ lấy OID thuộc region đó.
        - Ví dụ first_oid_in_region("EU") lấy một OID đang ở EU.
    """
    directory = load_directory_mapping()

    for oid, region in directory.items():
        if target_region is None or region == target_region:
            return oid

    return None


def print_oid_samples(limit=5):
    """
    In vài OID mẫu để dễ copy khi demo terminal.
    """
    directory = load_directory_mapping()

    if not directory:
        print("No data found in MySQL Directory table. Run: python generate_data.py")
        return

    print("\nSAMPLE OIDs:")
    count = 0
    for oid, region in directory.items():
        print(f"- {oid} -> {region}")
        count += 1
        if count >= limit:
            break


# ========================= HEALTH CHECK =========================

def check_health():
    """
    Kiểm tra trạng thái toàn hệ thống.

    Kiểm tra:
        - Tất cả Directory Server replica: 5000, 5010, 5020.
        - Regional Node NA/EU/ASIA.

    Ý nghĩa:
        Nếu Directory 5000 down nhưng 5010 hoặc 5020 còn alive,
        hệ thống vẫn có thể lookup OID qua replica.
    """
    print("\nSYSTEM HEALTH")

    print("\nDIRECTORY SERVERS:")
    for url in DIRECTORY_URLS:
        try:
            resp = requests.get(f"{url}/health", timeout=2)
            print(f"{url}:", safe_json_response(resp))
        except requests.exceptions.RequestException:
            print(f"{url}: DOWN")

    print("\nREGIONAL NODES:")
    for region, url in SITE_URLS.items():
        try:
            resp = requests.get(f"{url}/health", timeout=2)
            print(region + ":", safe_json_response(resp))
        except requests.exceptions.RequestException:
            print(region + ": DOWN")


# ========================= DEMO FLOWS =========================

def normal_demo():
    """
    Demo bình thường:
        1. Query một user bằng OID.
        2. Move user sang region khác.
        3. Query lại cùng OID.

    Mục tiêu chứng minh:
        - Client chỉ cần OID.
        - Directory resolve OID -> Region.
        - Move không làm đổi OID.
    """
    oid = first_oid_in_region()

    if not oid:
        print("No data in MySQL Directory table. Run: python generate_data.py")
        return

    print("\n========== NORMAL DEMO: QUERY + MOVE ==========")

    print("\nStep 1: Query user before move")
    get_user(oid)

    old_region = lookup_oid(oid)

    if not old_region:
        print("Cannot continue because old region was not found.")
        return

    target = "EU" if old_region != "EU" else "NA"

    print(f"\nStep 2: Move user from {old_region} to {target}")
    result = move_user(oid, target)
    print(json.dumps(result, indent=2, ensure_ascii=False))

    print("\nStep 3: Query the same OID after move")
    get_user(oid)


def demo_kill_node_b():
    """
    Demo failure case: kill Node B/EU.

    Luồng:
        1. Chọn một OID thuộc EU.
        2. Query trước khi kill EU.
        3. Người dùng tự kill terminal EU.
        4. Query lại OID đó.
        5. Client retry và báo lỗi rõ ràng.
        6. Restart EU rồi query lại.
    """
    oid = first_oid_in_region("EU")

    if not oid:
        print("No EU user found. Run: python generate_data.py first to insert MySQL data.")
        return

    print("\n========== FAILURE DEMO: KILL NODE B / EU ==========")

    print("\nStep 1: Query EU user before killing Node B/EU")
    get_user(oid)

    input("\nNow kill the EU terminal with Ctrl+C, then press ENTER here...")

    print("\nStep 2: Query the same EU user after Node B/EU is killed")
    get_user(oid)

    input("\nRestart EU with: python regional_node.py EU 5002, then press ENTER...")

    print("\nStep 3: Query again after restart")
    get_user(oid)


def demo_move_target_down():
    """
    Demo failure case: target node down during move.

    Ví dụ:
        - User đang ở NA.
        - Muốn move sang EU.
        - Nhưng Node EU đang down.

    Kết quả đúng:
        - Insert sang EU thất bại.
        - Directory không update.
        - Old copy ở NA không bị xóa.
    """
    oid = first_oid_in_region("NA")

    if not oid:
        print("No NA user found. Run: python generate_data.py first to insert MySQL data.")
        return

    print("\n========== FAILURE DEMO: TARGET NODE DOWN DURING MOVE ==========")

    print("\nStep 1: Query NA user before move")
    get_user(oid)

    input("\nKill Node EU first, then press ENTER to test interrupted move...")

    print("\nStep 2: Try moving NA user to EU while EU is down")
    result = move_user(oid, "EU")
    print(json.dumps(result, indent=2, ensure_ascii=False))

    print("\nStep 3: User should still be available in old region")
    get_user(oid)


def demo_directory_replica_failure():
    """
    Demo failure case: Directory Server chính chết nhưng replica vẫn hoạt động.

    Cách demo:
        1. Chạy Directory 5000, 5010, 5020.
        2. Tắt Directory 5000.
        3. Chạy chức năng này.
        4. Client sẽ fallback sang 5010 hoặc 5020.

    Ý nghĩa:
        - Khắc phục single point of failure ở mức Directory Server process.
        - Nếu một Directory process chết, hệ thống vẫn lookup được OID.
    """
    oid = first_oid_in_region()

    if not oid:
        print("No OID found. Make sure at least one Directory replica and MySQL are running.")
        return

    print("\n========== FAILURE DEMO: DIRECTORY REPLICA FALLBACK ==========")
    print("Try query while primary Directory 5000 is down.")
    get_user(oid)


def manual_query():
    """
    Cho phép nhập OID thủ công để query.
    """
    oid = input("Enter OID: ").strip()

    if not oid:
        print("OID is required")
        return

    get_user(oid)


def manual_move():
    """
    Cho phép nhập OID và region mới thủ công để move.
    """
    oid = input("Enter OID: ").strip()
    new_region = input("Enter new region (NA/EU/ASIA): ").strip().upper()

    if not oid:
        print("OID is required")
        return

    result = move_user(oid, new_region)
    print(json.dumps(result, indent=2, ensure_ascii=False))


# ========================= MENU =========================

def print_menu():
    """
    In menu chức năng cho client terminal.
    """
    print("""
================ MENU ================
1. Normal demo: query + move user
2. Failure demo: kill Node B/EU
3. Failure demo: target node down during move
4. Health check
5. Show sample OIDs
6. Manual query by OID
7. Manual move user
8. Failure demo: Directory replica fallback
0. Exit
======================================
""")


def main():
    """
    Vòng lặp chính của client terminal.

    Người dùng chọn số trong menu,
    chương trình gọi hàm demo tương ứng.
    """
    while True:
        print_menu()
        choice = input("Choose: ").strip()

        if choice == "1":
            normal_demo()
        elif choice == "2":
            demo_kill_node_b()
        elif choice == "3":
            demo_move_target_down()
        elif choice == "4":
            check_health()
        elif choice == "5":
            print_oid_samples()
        elif choice == "6":
            manual_query()
        elif choice == "7":
            manual_move()
        elif choice == "8":
            demo_directory_replica_failure()
        elif choice == "0":
            print("Bye.")
            break
        else:
            print("Invalid choice")


if __name__ == "__main__":
    check_health()
    main()
