import json
import time
import requests

# ============================================================
# CLIENT FOR DISTRIBUTED SOCIAL MEDIA PROFILES - MYSQL VERSION
#
# Chạy sau khi đã chạy:
#   python generate_data.py
#   python directory_server.py
#   python regional_node.py NA 5001
#   python regional_node.py EU 5002
#   python regional_node.py ASIA 5003
#
# Sau đó:
#   python client.py
# ============================================================

# Dùng 127.0.0.1 thay vì localhost để tránh lỗi localhost trỏ nhầm service.
DIRECTORY_URL = "http://127.0.0.1:5000"
SITE_URLS = {
    "NA": "http://127.0.0.1:5001",
    "EU": "http://127.0.0.1:5002",
    "ASIA": "http://127.0.0.1:5003",
}

VALID_REGIONS = set(SITE_URLS.keys())


# ========================= BASIC HTTP HELPERS =========================

def safe_json_response(resp):
    """Trả về JSON nếu response là JSON, nếu không thì trả text."""
    try:
        return resp.json()
    except ValueError:
        return {"raw_response": resp.text}


def lookup_oid(oid):
    """Hỏi Directory Server xem OID hiện đang ở region nào."""
    try:
        resp = requests.get(f"{DIRECTORY_URL}/lookup/{oid}", timeout=2)

        if resp.status_code == 200:
            data = resp.json()
            return data.get("location")

        print(f"OID {oid} not found in Directory. Response: {safe_json_response(resp)}")
        return None

    except requests.exceptions.RequestException as exc:
        print(f"Directory Server unavailable: {exc}")
        return None


def fetch_user(region, oid, retries=3):
    """Lấy User object từ Regional Node, có retry khi node bị lỗi."""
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
    """Tạo/copy User object sang Regional Node mới."""
    try:
        resp = requests.post(f"{SITE_URLS[region]}/user", json=user, timeout=3)
        return resp.status_code == 201, resp.text
    except requests.exceptions.RequestException as exc:
        return False, str(exc)


def delete_user(region, oid):
    """Xóa User object khỏi Regional Node cũ."""
    try:
        resp = requests.delete(f"{SITE_URLS[region]}/user/{oid}", timeout=3)
        return resp.status_code in (200, 404), resp.text
    except requests.exceptions.RequestException as exc:
        return False, str(exc)


# ========================= CORE FEATURES =========================

def get_user(oid):
    """
    Truy vấn User bằng OID:
    Client -> Directory -> Regional Node.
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
    1. Lookup old_region
    2. Fetch user từ old_region
    3. Insert user sang new_region với cùng OID
    4. Update Directory
    5. Xóa old copy
    6. Nếu update Directory lỗi thì rollback copy mới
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
        update_resp = requests.put(
            f"{DIRECTORY_URL}/update",
            json={
                "oid": oid,
                "new_region": new_region,
                "expected_old_region": old_region
            },
            timeout=3
        )

        if update_resp.status_code != 200:
            # Rollback copy mới nếu Directory update thất bại.
            delete_user(new_region, oid)
            return {"error": f"Directory update failed. Rolled back new copy. Response: {update_resp.text}"}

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

        return {
            "success": True,
            "oid": oid,
            "old_region": old_region,
            "new_region": new_region,
            "message": "OID is unchanged"
        }

    except requests.exceptions.RequestException as exc:
        # Nếu lỗi xảy ra sau khi tạo copy mới nhưng trước/sau khi update Directory,
        # cố gắng rollback copy mới. Đây chưa phải 2PC nhưng đủ an toàn cho demo.
        delete_user(new_region, oid)
        return {"error": f"Move failed and new copy was rolled back: {exc}"}


# ========================= LOCAL DATA HELPERS =========================

def load_directory_file():
    """Lấy Directory mapping từ Directory Server thay vì đọc file JSON local."""
    try:
        resp = requests.get(f"{DIRECTORY_URL}/all", timeout=3)
        if resp.status_code == 200:
            data = resp.json()
            return data.get("directory", {})

        print(f"Cannot load directory from server. Response: {safe_json_response(resp)}")
        return {}

    except requests.exceptions.RequestException as exc:
        print(f"Cannot connect to Directory Server to load OID samples: {exc}")
        return {}


def first_oid_in_region(target_region=None):
    """
    Lấy OID đầu tiên trong directory.
    Nếu target_region được truyền vào thì lấy OID thuộc region đó.
    """
    directory = load_directory_file()

    for oid, region in directory.items():
        if target_region is None or region == target_region:
            return oid

    return None


def print_oid_samples(limit=5):
    """In vài OID mẫu để dễ demo."""
    directory = load_directory_file()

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
    """Kiểm tra trạng thái Directory Server và các Regional Nodes."""
    print("\nSYSTEM HEALTH")

    try:
        resp = requests.get(f"{DIRECTORY_URL}/health", timeout=2)
        print("Directory:", safe_json_response(resp))
    except requests.exceptions.RequestException:
        print("Directory: DOWN")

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
    1. Query một user bằng OID
    2. Move user sang region khác
    3. Query lại cùng OID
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
    Demo failure case:
    Chọn Node B = EU.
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
    Demo move user khi target node bị down.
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


def manual_query():
    oid = input("Enter OID: ").strip()

    if not oid:
        print("OID is required")
        return

    get_user(oid)


def manual_move():
    oid = input("Enter OID: ").strip()
    new_region = input("Enter new region (NA/EU/ASIA): ").strip().upper()

    if not oid:
        print("OID is required")
        return

    result = move_user(oid, new_region)
    print(json.dumps(result, indent=2, ensure_ascii=False))


# ========================= MENU =========================

def print_menu():
    print("""
================ MENU ================
1. Normal demo: query + move user
2. Failure demo: kill Node B/EU
3. Failure demo: target node down during move
4. Health check
5. Show sample OIDs
6. Manual query by OID
7. Manual move user
0. Exit
======================================
""")


def main():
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
        elif choice == "0":
            print("Bye.")
            break
        else:
            print("Invalid choice")


if __name__ == "__main__":
    check_health()
    main()
