from flask import Flask, request, jsonify, render_template_string
import json
import os
import time
import sys
import platform
import subprocess
import requests

# ============================================================
# DEMO UI AJAX VERSION - DISTRIBUTED MYSQL SERVERS - DIRECTORY REPLICA SUPPORT
#
# Vai trò của file này:
#   - Cung cấp giao diện web demo tại http://127.0.0.1:8000.
#   - Cho phép health check, query user theo OID, move user, tạo user thủ công,
#     kill/restart Regional Node và kiểm tra failure case.
#   - Hỗ trợ nhiều Directory Server replica. Nếu Directory port 5000 chết,
#     Demo UI sẽ thử tiếp Directory port 5010 hoặc 5020.
#
# Cách chạy bản có Directory replica:
#   1) python generate_data.py
#   2) python directory_server.py 5000
#   3) python directory_server.py 5010
#   4) python directory_server.py 5020
#   5) python regional_node.py NA 5001
#   6) python regional_node.py EU 5002
#   7) python regional_node.py ASIA 5003
#   8) python demo_ui.py
#   9) Mở: http://127.0.0.1:8000
#
# Lưu ý để nút Kill Regional Node hoạt động ổn định:
#   - regional_node.py nên chạy với:
#       app.run(host='0.0.0.0', port=port, debug=False, use_reloader=False)
# ============================================================

BASE_DIR = os.path.dirname(os.path.abspath(__file__))#Dòng này lấy thư mục hiện tại của project.

# Danh sách Directory Server replica.
# Tất cả các Directory Server này cùng đọc/ghi bảng `directory` trên Directory MySQL Server port 3310.
# Demo UI sẽ thử theo thứ tự từ trên xuống. Nếu 5000 chết, sẽ tự thử 5010, rồi 5020.
DIRECTORY_URLS = [
    "http://127.0.0.1:5000",
    "http://127.0.0.1:5010",
    "http://127.0.0.1:5020",
]

# Giữ biến này để dùng cho hiển thị / tương thích tư duy cũ.
DIRECTORY_URL = DIRECTORY_URLS[0]
SITE_URLS = {
    "NA": "http://127.0.0.1:5001",
    "EU": "http://127.0.0.1:5002",#Khi Directory trả về EU, Demo UI biết phải gọi:
    "ASIA": "http://127.0.0.1:5003",
}
REGIONS = ["NA", "EU", "ASIA"]
NODE_PORTS = {"NA": 5001, "EU": 5002, "ASIA": 5003}

# Các Directory Server replica dùng để demo lỗi Directory.
# Key dùng trong dropdown UI, port là port cần kill/restart.
DIRECTORY_PORTS = {
    "DIRECTORY_5000": 5000,
    "DIRECTORY_5010": 5010,
    "DIRECTORY_5020": 5020,
}

# Cấu hình tất cả service có thể kill/restart từ Demo UI.
# Regional Node chạy regional_node.py với tham số region + port.
# Directory Server chạy directory_server.py với tham số port.
SERVICE_CONFIG = {
    "NA": {
        "label": "Node NA",
        "port": 5001,
        "script": "regional_node.py",
        "args": ["NA", "5001"],
        "process_marker": "regional_node.py",
    },
    "EU": {#Nếu bấm Restart Node EU: Demo UI chạy lại file regional_node.py với tham số EU 5002.
        "label": "Node EU",
        "port": 5002,
        "script": "regional_node.py",
        "args": ["EU", "5002"],
        "process_marker": "regional_node.py",
    },
    "ASIA": {
        "label": "Node ASIA",
        "port": 5003,
        "script": "regional_node.py",
        "args": ["ASIA", "5003"],
        "process_marker": "regional_node.py",
    },
    "DIRECTORY_5000": {
        "label": "Directory 5000",
        "port": 5000,
        "script": "directory_server.py",
        "args": ["5000"],
        "process_marker": "directory_server.py",
    },
    "DIRECTORY_5010": {
        "label": "Directory 5010",
        "port": 5010,
        "script": "directory_server.py",
        "args": ["5010"],
        "process_marker": "directory_server.py",
    },
    "DIRECTORY_5020": {
        "label": "Directory 5020",
        "port": 5020,
        "script": "directory_server.py",
        "args": ["5020"],
        "process_marker": "directory_server.py",
    },
}

STARTED_PROCESSES = {}
app = Flask(__name__)

LOG_DIR = os.path.join(BASE_DIR, "logs")
os.makedirs(LOG_DIR, exist_ok=True)


def get_project_python_executable():
    """
    Lấy đúng Python interpreter của project.

    Lý do cần hàm này:
    - Nút Restart trong Demo UI dùng subprocess để chạy directory_server.py/regional_node.py.
    - Nếu Demo UI đang chạy bằng Python ngoài hệ thống thay vì .venv,
      service con có thể lỗi thiếu thư viện mysql-connector-python.
    - Hàm này ưu tiên dùng .venv trong project nếu tồn tại.
    ì khi Demo UI bấm Restart service, nó dùng subprocess để chạy lại:
        regional_node.py
        directory_server.py
        Nếu chạy sai Python, có thể lỗi thiếu thư viện như:
        mysql-connector-python
        Flask
        requests
        Nói ngắn gọn:
        Hàm này đảm bảo service restart bằng đúng môi trường Python của project.
            """
    if is_windows():
        venv_python = os.path.join(BASE_DIR, ".venv", "Scripts", "python.exe")
    else:
        venv_python = os.path.join(BASE_DIR, ".venv", "bin", "python")

    if os.path.exists(venv_python):
        return venv_python

    return sys.executable


# ========================= DIRECTORY REPLICA HELPER =========================

def directory_request(method, path, **kwargs):
    """
    Gửi request tới Directory Server theo cơ chế fallback.

    Vì sao cần hàm này?
    - Trước đây Demo UI chỉ gọi Directory Server chính ở port 5000.
    - Nếu port 5000 chết thì toàn bộ thao tác lookup/update/register bị lỗi.
    - Bản này có nhiều Directory Server replica: 5000, 5010, 5020.
    - Hàm này sẽ thử lần lượt từng Directory Server.

    Cách hoạt động:
    1. Gửi request tới Directory 5000.
    2. Nếu 5000 không kết nối được hoặc lỗi 5xx, thử Directory 5010.
    3. Nếu 5010 cũng lỗi, thử Directory 5020.
    4. Nếu tất cả đều chết, raise RequestException.

    Lưu ý:
    - Lỗi 404 / 409 không phải lỗi server chết, nên không fallback.
      Ví dụ: OID không tồn tại hoặc Duplicate OID thì trả về luôn.
    - Hàm trả về tuple: (response, used_directory_url).
    """
    timeout = kwargs.pop("timeout", 3)
    last_error = None

    for base_url in DIRECTORY_URLS:
        try:
            url = f"{base_url}{path}"
            resp = requests.request(method, url, timeout=timeout, **kwargs)

            # Nếu Directory replica trả lỗi 5xx, thử replica tiếp theo.
            # Nếu trả 200/201/400/404/409 thì trả về cho code xử lý nghiệp vụ.
            if resp.status_code >= 500:
                last_error = f"{base_url} returned HTTP {resp.status_code}: {resp.text}"
                continue

            return resp, base_url

        except requests.exceptions.RequestException as exc:
            last_error = f"{base_url} unavailable: {exc}"

    raise requests.exceptions.RequestException(
        f"All Directory Servers are unavailable. Last error: {last_error}"
    )


# ========================= PROCESS HELPERS =========================

def is_windows():#iểm tra hệ điều hành có phải Windows không.Vì lệnh kill process trên Windows khác Linux/macOS.
    return platform.system().lower().startswith("windows")


def run_silent(cmd):#Nó hỗ trợ cho các chức năng Kill / Restart service trên Demo UI.
    kwargs = {
        "capture_output": True,
        "text": True,
        "check": False,
    }
    if is_windows() and hasattr(subprocess, "CREATE_NO_WINDOW"):
        kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW
    return subprocess.run(cmd, **kwargs)


def get_pids_by_port(port):
    """Return PIDs listening on a port. Để kill đúng service.

Ví dụ kill Node EU thì phải kill PID đang listen port 5002, không kill nhầm Directory hay Node khác."""
    pids = set()

    if is_windows():
        result = run_silent(["netstat", "-ano"])
        for line in result.stdout.splitlines():
            parts = line.split()
            if len(parts) >= 5:
                local_address = parts[1]
                state = parts[3]
                pid = parts[-1]
                if local_address.endswith(f":{port}") and state.upper() == "LISTENING" and pid.isdigit():
                    pids.add(int(pid))
    else:
        result = run_silent(["lsof", "-ti", f":{port}"])
        for line in result.stdout.splitlines():
            if line.strip().isdigit():
                pids.add(int(line.strip()))

    return sorted(pids)


def get_windows_process_info(pid):
    """
    Return (parent_pid, command_line) for a Windows process.
    Used to kill Flask debug reloader parent safely.
    """
    if not is_windows():
        return None, ""

    try:
        ps_command = (
            f"$p = Get-CimInstance Win32_Process -Filter \"ProcessId={pid}\"; "
            "$p | Select-Object -Property ParentProcessId,CommandLine | ConvertTo-Json -Compress"
        )
        result = run_silent(["powershell", "-NoProfile", "-Command", ps_command])
        if result.returncode != 0 or not result.stdout.strip():
            return None, ""

        data = json.loads(result.stdout)
        parent_pid = data.get("ParentProcessId")
        command_line = data.get("CommandLine") or ""
        return int(parent_pid) if parent_pid is not None else None, command_line
    except Exception:
        return None, ""


def kill_pid_only(pid):
    """
    Kill đúng một PID đang listen trên port được chọn.



    Vì sao chỉ kill PID theo port?
    - Mỗi Flask service đang listen trên một port riêng.
    - Muốn kill Directory 5000 thì chỉ kill PID đang listen port 5000.
    - Các service khác có port khác nên không bị ảnh hưởng.
    """
    if is_windows():
        result = run_silent(["taskkill", "/PID", str(pid), "/F"])
        return result.returncode == 0, (result.stdout + result.stderr).strip()

    result = run_silent(["kill", "-9", str(pid)])
    return result.returncode == 0, (result.stdout + result.stderr).strip()


def kill_node_process(target):
    """
    Kill một service theo lựa chọn trên Demo UI.

    Service có thể là:
        - Node NA / EU / ASIA
        - Directory 5000 / 5010 / 5020

    Bản sửa hoàn chỉnh:
        1. Chỉ tìm PID đang listen trên port của service được chọn.
        2. Chỉ kill đúng PID đó.
        3. Không kill parent process.
        4. Không dùng taskkill /T.
        5. Không kill cả process tree.

    Lý do sửa:
        Bản cũ dùng taskkill /T và có logic kill parent process.
        Khi nhiều service được chạy/restart từ cùng Demo UI hoặc cùng PyCharm,
        kill một Directory có thể kéo theo Directory khác hoặc Regional Node khác.
    """
    target = (target or "").upper()

    if target not in SERVICE_CONFIG:
        return False, f"Invalid service target: {target}"

    service = SERVICE_CONFIG[target]
    label = service["label"]
    port = service["port"]

    # Lấy đúng PID đang listen trên port của service được chọn.
    listening_pids = get_pids_by_port(port)

    if not listening_pids:
        return False, f"{label} is not running on port {port}."

    killed = []
    errors = []

    # Chỉ kill từng PID đang listen trên đúng port đó.
    # Không kill parent, không kill child tree.
    for pid in listening_pids:
        ok, msg = kill_pid_only(pid)
        if ok:
            killed.append(pid)
        else:
            errors.append(f"PID {pid}: {msg}")

    time.sleep(1)

    # Kiểm tra lại đúng port vừa kill.
    still_running = get_pids_by_port(port)
    if still_running:
        return False, (
            f"Tried to kill {label}, but port {port} is still running. "
            f"Remaining PID(s): {still_running}. "
            "Hãy kiểm tra service có bị tự restart từ PyCharm hoặc terminal khác không."
        )

    if killed:
        return True, f"Killed only {label} on port {port}. PID(s): {killed}"

    return False, "; ".join(errors) if errors else f"Could not kill {label}."

def start_node_process(target):
    """
    Restart/start một service theo lựa chọn trên Demo UI.

    Bản sửa hoàn chỉnh:
    - Ưu tiên chạy bằng .venv/Scripts/python.exe của project.
    - Ghi log riêng cho từng service vào thư mục logs/.
    - Chờ lâu hơn để Flask có thời gian khởi động.
    - Nếu service không ALIVE, trả về nội dung log để biết lỗi thật.

    Service có thể là:
        - Node NA / EU / ASIA
        - Directory 5000 / 5010 / 5020
    """
    target = (target or "").upper()

    if target not in SERVICE_CONFIG:
        return False, f"Invalid service target: {target}"

    service = SERVICE_CONFIG[target]
    label = service["label"]
    port = service["port"]
    script_name = service["script"]
    args = service["args"]

    existing = get_pids_by_port(port)
    if existing:
        return True, f"{label} is already running on port {port}. PID(s): {existing}"

    script_path = os.path.join(BASE_DIR, script_name)
    if not os.path.exists(script_path):
        return False, f"{script_name} not found at: {script_path}"

    python_exe = get_project_python_executable()
    if not os.path.exists(python_exe):
        return False, f"Python executable not found: {python_exe}"

    log_path = os.path.join(LOG_DIR, f"{target.lower()}_{port}.log")

    try:
        command = [python_exe, script_path] + args

        env = os.environ.copy()
        env["PYTHONIOENCODING"] = "utf-8"

        # Ghi log ra file để biết vì sao service không start được.
        log_file = open(log_path, "w", encoding="utf-8", errors="replace")
        log_file.write("COMMAND: " + " ".join(command) + "\n")
        log_file.write("WORKDIR: " + BASE_DIR + "\n")
        log_file.write("=" * 80 + "\n")
        log_file.flush()

        if is_windows():
            proc = subprocess.Popen(
                command,
                cwd=BASE_DIR,
                stdout=log_file,
                stderr=log_file,
                env=env,
                creationflags=subprocess.CREATE_NO_WINDOW,
            )
        else:
            proc = subprocess.Popen(
                command,
                cwd=BASE_DIR,
                stdout=log_file,
                stderr=log_file,
                env=env,
            )

        STARTED_PROCESSES[target] = proc

        # Chờ tối đa 6 giây để server kịp listen port.
        for _ in range(12):
            time.sleep(0.5)
            if get_pids_by_port(port):
                return True, (
                    f"Started {label} on port {port}. PID: {proc.pid}. "
                    f"Python: {python_exe}. Log: {log_path}"
                )

            # Nếu process chết sớm thì đọc log trả về luôn.
            if proc.poll() is not None:
                break

        # Nếu không listen port, đọc log để hiện lỗi thật.
        try:
            log_file.flush()
            log_file.close()
        except Exception:
            pass

        log_content = ""
        try:
            with open(log_path, "r", encoding="utf-8", errors="replace") as f:
                log_content = f.read().strip()
        except Exception as log_exc:
            log_content = f"Cannot read log file {log_path}: {log_exc}"

        return False, (
            f"Tried to start {label}, but port {port} is still not listening.\n"
            f"Python used: {python_exe}\n"
            f"Log file: {log_path}\n"
            f"Log content:\n{log_content}"
        )

    except Exception as exc:
        return False, f"Cannot start {label}: {exc}"



# ========================= DATA HELPERS =========================

def fetch_directory_from_server():
    """
    Lấy toàn bộ mapping OID -> Region từ Directory Server.

    API được gọi:
        GET /all

    Điểm mới:
    - Không gọi cố định port 5000 nữa.
    - Dùng directory_request() để tự chuyển sang Directory replica khác nếu port 5000 chết.

    Kết quả trả về:
        {
            "oid-1": "NA",
            "oid-2": "EU",
            "oid-3": "ASIA"
        }
    Directory Mapping Preview
    Total OIDs
    """
    try:
        resp, used_directory = directory_request("GET", "/all", timeout=3)
        if resp.status_code == 200:
            return resp.json().get("directory", {})
    except requests.exceptions.RequestException:
        pass

    return {}


# ========================= SYSTEM HELPERS =========================

def health_check():
    """
    Kiểm tra trạng thái toàn bộ hệ thống.

    Thành phần được kiểm tra:
    1. Các Directory Server replica: 5000, 5010, 5020.
    2. Ba Regional Node: NA, EU, ASIA.

    Demo UI dùng hàm này để hiển thị ALIVE/DOWN trên màn hình.
    """
    results = {}

    # Kiểm tra từng Directory Server replica.
    for directory_url in DIRECTORY_URLS:
        name = f"Directory {directory_url.rsplit(':', 1)[-1]}"
        try:
            r = requests.get(f"{directory_url}/health", timeout=1.5)
            if r.status_code == 200:
                results[name] = {"status": "alive", "detail": r.json()}
            else:
                results[name] = {"status": "error", "detail": r.text}
        except requests.exceptions.RequestException as exc:
            results[name] = {"status": "down", "detail": str(exc)}

    # Kiểm tra 3 Regional Nodes.
    for region, url in SITE_URLS.items():
        try:
            r = requests.get(f"{url}/health", timeout=1.5)
            if r.status_code == 200:
                results[region] = {"status": "alive", "detail": r.json()}
            else:
                results[region] = {"status": "error", "detail": r.text}
        except requests.exceptions.RequestException as exc:
            results[region] = {"status": "down", "detail": str(exc)}

    return results


def lookup_oid(oid):
    """
    Lookup OID để biết object đang nằm ở region nào.

    API được gọi:
        GET /lookup/<oid>

    Luồng:
    1. Gửi OID tới Directory Server.
    2. Directory đọc bảng MySQL `directory`.
    3. Directory trả về region hiện tại: NA / EU / ASIA.

    Có hỗ trợ fallback Directory replica:
    - Nếu Directory 5000 chết, thử 5010.
    - Nếu 5010 chết, thử 5020.
    """
    try:
        resp, used_directory = directory_request("GET", f"/lookup/{oid}", timeout=2)
        if resp.status_code == 200:
            return resp.json().get("location"), None
        return None, f"Directory lookup failed via {used_directory}: {resp.text}"
    except requests.exceptions.RequestException as exc:
        return None, f"All Directory Servers unavailable: {exc}"


def fetch_user(region, oid, retries=3):
    """
    Lấy User object từ Regional Node tương ứng.

    Input:
        region: NA / EU / ASIA
        oid: OID cần tìm
        retries: số lần thử lại khi node bị down

    API được gọi:
        GET /user/<oid> ở node tương ứng

    Ví dụ:
        region = EU -> gọi http://127.0.0.1:5002/user/<oid>

    Nếu node bị kill:
        Hàm thử lại tối đa 3 lần rồi trả lỗi rõ ràng, không làm UI crash.
    """
    url = SITE_URLS.get(region)
    if not url:
        return None, f"Unknown region: {region}"

    last_error = None
    for attempt in range(1, retries + 1):
        try:
            resp = requests.get(f"{url}/user/{oid}", timeout=2)
            if resp.status_code == 200:
                return resp.json(), None
            return None, f"User not found in {region}: {resp.text}"
        except requests.exceptions.RequestException as exc:
            last_error = f"Attempt {attempt}/{retries}: cannot connect to {region}: {exc}"
            time.sleep(0.5)

    return None, last_error


def query_user_by_oid(oid):
    """
    Luồng Query User by OID.

    Đây là luồng chính chứng minh location transparency:
    1. Client chỉ nhập OID, không nhập region.
    2. Demo UI hỏi Directory: OID này đang ở region nào?
    3. Sau khi có region, Demo UI gọi đúng Regional Node để lấy User object.
    4. Trả kết quả và các bước xử lý về giao diện.
    """
    steps = [f"Client receives OID: {oid}"]

    region, error = lookup_oid(oid)
    if error:
        steps.append(f"ERROR: {error}")
        return None, steps, error

    steps.append(f"Directory mapping: {oid} -> {region}")

    user, error = fetch_user(region, oid, retries=3)
    if error:
        steps.append(f"ERROR: {error}")
        return None, steps, error

    steps.append(f"Regional Node {region} returned the User object.")
    return user, steps, None


def post_user(region, user):
    """
    Gửi User object sang Regional Node.

    Dùng trong 2 trường hợp:
    - Move user: copy object sang node mới.
    - Create user: tạo user object thủ công ở region được chọn.

    API được gọi:
        POST /user
    """
    resp = requests.post(f"{SITE_URLS[region]}/user", json=user, timeout=3)
    return resp.status_code == 201, resp.text


def delete_user(region, oid):
    """
    Xóa User object khỏi một Regional Node.

    Dùng trong 2 trường hợp:
    - Sau khi move thành công: xóa old copy ở node cũ.
    - Khi rollback: xóa bản copy mới nếu Directory update/register thất bại.
    """
    try:
        requests.delete(f"{SITE_URLS[region]}/user/{oid}", timeout=3)
    except requests.exceptions.RequestException:
        pass


def move_user(oid, new_region):
    """
    Di chuyển User object sang region mới nhưng giữ nguyên OID.

    Thứ tự an toàn:
    1. Lookup Directory để biết old_region.
    2. Fetch object từ old_region.
    3. Insert object sang new_region với cùng OID.
    4. Update Directory: OID -> new_region.
    5. Nếu update Directory thành công, delete old copy ở old_region.
    6. Nếu update Directory thất bại, rollback bằng cách delete bản copy mới.

    Điểm mới:
    - Bước update Directory dùng directory_request(), nên nếu Directory 5000 chết
      thì có thể tự chuyển sang Directory 5010/5020.
    """
    steps = [f"Move request: OID {oid} -> {new_region}"]

    if new_region not in SITE_URLS:
        return None, steps, f"Invalid target region: {new_region}"

    old_region, error = lookup_oid(oid)
    if error:
        steps.append(f"ERROR: {error}")
        return None, steps, error

    steps.append(f"Old location from Directory: {old_region}")

    if old_region == new_region:
        steps.append("User is already in the target region. Please choose another region to demonstrate migration.")
        user, _, _ = query_user_by_oid(oid)
        return user, steps, "Target region is the same as current region."

    user, error = fetch_user(old_region, oid, retries=3)
    if error:
        steps.append(f"ERROR: Cannot fetch old object: {error}")
        return None, steps, error

    steps.append(f"Fetched User object from Node {old_region}")

    moved_user = dict(user)
    moved_user["oid"] = oid
    moved_user["region"] = new_region

    try:
        ok, msg = post_user(new_region, moved_user)
        if not ok:
            steps.append(f"ERROR: Cannot insert object into Node {new_region}: {msg}")
            return None, steps, f"Cannot insert object into Node {new_region}: {msg}"

        steps.append(f"Inserted same OID into Node {new_region}")

        update_resp, used_directory = directory_request(
            "PUT",
            "/update",
            json={"oid": oid, "new_region": new_region, "expected_old_region": old_region},
            timeout=3,
        )

        if update_resp.status_code != 200:
            delete_user(new_region, oid)
            steps.append("Directory update failed. Rolled back the new copy.")
            return None, steps, f"Directory update failed via {used_directory}: {update_resp.text}"

        steps.append(f"Updated Directory via {used_directory}: {oid} -> {new_region}")

        delete_user(old_region, oid)
        steps.append(f"Deleted old copy from Node {old_region}")
        steps.append("Move completed. OID is unchanged.")

        user_after, _, _ = query_user_by_oid(oid)
        return user_after, steps, None

    except requests.exceptions.RequestException as exc:
        steps.append(f"ERROR: Move failed: {exc}")
        return None, steps, str(exc)



def create_user_object_manually(oid, username, bio, region, interests_text):
    """
    Tạo User object thủ công từ Demo UI.

    Luồng xử lý:
    1. Kiểm tra input: OID, username, region.
    2. Check duplicate OID trong Directory.
    3. Nếu OID đã tồn tại -> báo Duplicate OID, không tạo user.
    4. Nếu OID chưa tồn tại -> insert user vào Regional Node được chọn.
    5. Register OID -> Region vào Directory.
    6. Nếu register Directory thất bại -> rollback bằng cách xóa user vừa tạo.

    Điểm mới:
    - Check duplicate/register Directory đều có fallback sang Directory replica.
    """
    steps = [f"Create request received for OID: {oid}"]

    oid = (oid or "").strip()
    username = (username or "").strip()
    bio = (bio or "").strip()
    region = (region or "").strip().upper()
    interests_text = interests_text or ""

    if not oid:
        return None, steps, "OID is required."

    if not username:
        return None, steps, "Username is required."

    if region not in SITE_URLS:
        return None, steps, f"Invalid region: {region}. Must be one of {REGIONS}."

    # 1. Check duplicate OID in Directory first.
    try:
        lookup_resp, used_directory = directory_request("GET", f"/lookup/{oid}", timeout=2)
        if lookup_resp.status_code == 200:
            current_region = lookup_resp.json().get("location", "UNKNOWN")
            error = f"Duplicate OID: {oid} already exists in Directory at region {current_region}."
            steps.append(f"ERROR: {error}")
            return None, steps, error

        if lookup_resp.status_code != 404:
            error = f"Cannot verify duplicate OID via {used_directory}. Directory response: {lookup_resp.text}"
            steps.append(f"ERROR: {error}")
            return None, steps, error

        steps.append(f"Directory check passed via {used_directory}: OID does not exist.")
    except requests.exceptions.RequestException as exc:
        error = f"Directory Server unavailable while checking duplicate OID: {exc}"
        steps.append(f"ERROR: {error}")
        return None, steps, error

    interests = [
        item.strip()
        for item in interests_text.split(",")
        if item.strip()
    ]

    user = {
        "oid": oid,
        "username": username,
        "bio": bio,
        "region": region,
        "interests": interests,
    }

    # 2. Extra safety: check duplicate object inside target Regional Node.
    try:
        node_check_resp = requests.get(f"{SITE_URLS[region]}/user/{oid}", timeout=2)
        if node_check_resp.status_code == 200:
            error = f"Duplicate OID: {oid} already exists in Regional Node {region}."
            steps.append(f"ERROR: {error}")
            return None, steps, error
    except requests.exceptions.RequestException:
        # If the target node is down, the POST step below will report a clearer error.
        pass

    # 3. Insert into Regional Node.
    try:
        create_resp = requests.post(f"{SITE_URLS[region]}/user", json=user, timeout=3)
        if create_resp.status_code != 201:
            error = f"Cannot create user in Node {region}: {create_resp.text}"
            steps.append(f"ERROR: {error}")
            return None, steps, error

        steps.append(f"Inserted User object into Regional Node {region}.")
    except requests.exceptions.RequestException as exc:
        error = f"Cannot connect to Regional Node {region}: {exc}"
        steps.append(f"ERROR: {error}")
        return None, steps, error

    # 4. Register OID in Directory Server.
    try:
        register_resp, used_directory = directory_request(
            "POST",
            "/register",
            json={"oid": oid, "region": region},
            timeout=3,
        )

        if register_resp.status_code not in (200, 201):
            # Rollback object if Directory registration fails.
            delete_user(region, oid)
            error = f"Directory registration failed via {used_directory}. Rolled back user in Node {region}. Response: {register_resp.text}"
            steps.append(f"ERROR: {error}")
            return None, steps, error

        steps.append(f"Registered Directory mapping via {used_directory}: {oid} -> {region}.")
        steps.append("Create completed. New User object is now queryable by OID.")
        return user, steps, None
    except requests.exceptions.RequestException as exc:
        delete_user(region, oid)
        error = f"Directory Server unavailable during register. Rolled back user in Node {region}: {exc}"
        steps.append(f"ERROR: {error}")
        return None, steps, error


def get_ui_state():
    """
    Gom dữ liệu trạng thái để trả về cho front-end.

    API /api/state dùng hàm này để lấy:
    - health của Directory replicas và Regional Nodes.
    - danh sách OID trong bảng directory.
    - 10 OID đầu tiên để preview.
    - tổng số OID.
    """
    directory = fetch_directory_from_server()
    items = list(directory.items())
    return {
        "health": health_check(),
        "directory_items": items,
        "directory_preview": items[:10],
        "directory_count": len(directory),
        "directory_file": "Directory DB 3310 | Node DBs: NA 3311, EU 3312, ASIA 3313 | Directory replicas: 5000, 5010, 5020",
    }


# ========================= HTML =========================

HTML = """
<!doctype html>
<html lang="vi">
<head>
    <meta charset="utf-8">
    <title>Distributed Social Media Profiles - Demo UI</title>
    <style>
        body { margin: 0; font-family: Arial, sans-serif; background: #f3f6fb; color: #172033; }
        header { background: #172033; color: white; padding: 22px 36px; }
        header h1 { margin: 0 0 6px 0; font-size: 28px; }
        header p { margin: 0; opacity: 0.9; font-size: 16px; }
        main { max-width: 1180px; margin: 24px auto; padding: 0 20px; }
        .grid { display: grid; grid-template-columns: 1fr 1fr; gap: 18px; }
        .card { background: white; border-radius: 14px; padding: 20px; box-shadow: 0 6px 18px rgba(0,0,0,0.08); margin-bottom: 18px; }
        .card h2 { margin: 0 0 14px 0; font-size: 20px; color: #172033; }
        label { display: block; font-weight: bold; margin: 10px 0 6px; }
        select, input { width: 100%; padding: 10px; border: 1px solid #cbd5e1; border-radius: 8px; font-size: 14px; box-sizing: border-box; }
        .oid-tools { display: grid; grid-template-columns: 1fr; gap: 10px; }
        .field-hint { font-size: 13px; color: #475569; margin-top: 4px; line-height: 1.35; }
        .manual-oid-row { display: grid; grid-template-columns: 1fr auto; gap: 8px; align-items: end; }
        .manual-oid-row button { margin-top: 0; white-space: nowrap; }
        @media (max-width: 760px) { .manual-oid-row { grid-template-columns: 1fr; } }
        button, .button-link { margin-top: 12px; padding: 10px 14px; background: #2563eb; color: white; border: none; border-radius: 8px; cursor: pointer; font-weight: bold; text-decoration: none; display: inline-block; }
        button:hover, .button-link:hover { background: #1d4ed8; }
        button:disabled { background: #94a3b8; cursor: not-allowed; }
        .status-row { display: flex; justify-content: space-between; border-bottom: 1px solid #e5e7eb; padding: 10px 0; }
        .badge { padding: 4px 10px; border-radius: 999px; font-weight: bold; font-size: 12px; }
        .alive { background: #dcfce7; color: #166534; }
        .down { background: #fee2e2; color: #991b1b; }
        .error { background: #fef3c7; color: #92400e; }
        pre { background: #0f172a; color: #e5e7eb; padding: 14px; border-radius: 10px; overflow-x: auto; white-space: pre-wrap; }
        .steps { background: #f8fafc; border: 1px solid #e2e8f0; border-radius: 10px; padding: 12px; }
        .steps li { margin: 6px 0; }
        table { width: 100%; border-collapse: collapse; font-size: 14px; }
        th, td { text-align: left; padding: 10px; border-bottom: 1px solid #e5e7eb; }
        th { background: #f8fafc; }
        .note { background: #eff6ff; border-left: 4px solid #2563eb; padding: 12px; border-radius: 8px; line-height: 1.45; }
        .warning-note { background: #fff7ed; border-left: 4px solid #f97316; }
        .full { grid-column: 1 / -1; }
        .small { font-size: 13px; color: #475569; }
        .hidden { display: none; }
        #result-area { scroll-margin-top: 24px; }
    </style>

    <script>
        function escapeHtml(value) {
            return String(value)
                .replaceAll("&", "&amp;")
                .replaceAll("<", "&lt;")
                .replaceAll(">", "&gt;")
                .replaceAll('"', "&quot;")
                .replaceAll("'", "&#039;");
        }

        function setBusy(button, busyText) {
            if (!button) return;
            button.dataset.originalText = button.textContent;
            button.textContent = busyText;
            button.disabled = true;
        }

        function clearBusy(button) {
            if (!button) return;
            button.textContent = button.dataset.originalText || button.textContent;
            button.disabled = false;
        }

        function generateUuidValue() {
            if (window.crypto && window.crypto.randomUUID) {
                return window.crypto.randomUUID();
            }

            return "xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx".replace(/[xy]/g, function(c) {
                const r = Math.random() * 16 | 0;
                const v = c === "x" ? r : (r & 0x3 | 0x8);
                return v.toString(16);
            });
        }

        function renderHealth(health) {
            const box = document.getElementById("health-box");
            box.innerHTML = "";

            for (const [name, info] of Object.entries(health)) {
                const row = document.createElement("div");
                row.className = "status-row";
                row.innerHTML = `
                    <span><strong>${escapeHtml(name)}</strong></span>
                    <span class="badge ${escapeHtml(info.status)}">${escapeHtml(info.status).toUpperCase()}</span>
                `;
                box.appendChild(row);
            }
        }

        function renderDirectory(state) {
            const previewBody = document.getElementById("directory-preview-body");
            const count = document.getElementById("directory-count");
            const file = document.getElementById("directory-file");
            const emptyWarning = document.getElementById("directory-empty-warning");

            previewBody.innerHTML = "";
            for (const [oid, region] of state.directory_preview) {
                const tr = document.createElement("tr");
                tr.innerHTML = `<td>${escapeHtml(oid)}</td><td><strong>${escapeHtml(region)}</strong></td>`;
                previewBody.appendChild(tr);
            }

            count.textContent = state.directory_count;
            file.textContent = state.directory_file;
            emptyWarning.classList.toggle("hidden", state.directory_count !== 0);
            renderOidSelects(state.directory_items);
        }

        let directoryItemsCache = [];
        let oidRegionMap = new Map();

        function getRegionForOid(oid) {
            return oidRegionMap.get((oid || "").trim()) || "";
        }

        function getChosenOid(selectId, inputId) {
            const input = document.getElementById(inputId);
            const select = document.getElementById(selectId);
            const typedOid = input ? input.value.trim() : "";
            const selectedOid = select ? select.value.trim() : "";
            return typedOid || selectedOid;
        }

        function fillManualOidFromSelect(selectId, inputId) {
            const select = document.getElementById(selectId);
            const input = document.getElementById(inputId);
            if (!select || !input) return;
            input.value = select.value || "";
        }

        function syncSelectFromInput(selectId, inputId) {
            const select = document.getElementById(selectId);
            const input = document.getElementById(inputId);
            if (!select || !input) return;
            const typedOid = input.value.trim();
            const exact = [...select.options].find(o => o.value === typedOid);
            if (exact) select.value = typedOid;
        }

        function syncHiddenOid(selectId, inputId, hiddenId) {
            const hidden = document.getElementById(hiddenId);
            if (!hidden) return "";
            const oid = getChosenOid(selectId, inputId);
            hidden.value = oid;
            return oid;
        }

        function renderOidSelects(items) {
            directoryItemsCache = items || [];
            oidRegionMap = new Map(directoryItemsCache.map(([oid, region]) => [oid, region]));

            const querySelect = document.getElementById("query-oid-select");
            const moveSelect = document.getElementById("move-oid-select");
            const queryInput = document.getElementById("query-oid-input");
            const moveInput = document.getElementById("move-oid-input");
            const queryList = document.getElementById("query-oid-suggestions");
            const moveList = document.getElementById("move-oid-suggestions");

            const oldQuery = getChosenOid("query-oid-select", "query-oid-input");
            const oldMove = getChosenOid("move-oid-select", "move-oid-input");

            querySelect.innerHTML = "";
            moveSelect.innerHTML = "";
            queryList.innerHTML = "";
            moveList.innerHTML = "";

            for (const [oid, region] of directoryItemsCache) {
                const displayText = `${oid} - ${region}`;

                const opt1 = document.createElement("option");
                opt1.value = oid;
                opt1.dataset.region = region;
                // Query section must show only OID, not the region.
                // The region is still kept internally in data-region for lookup logic.
                opt1.textContent = oid;
                querySelect.appendChild(opt1);

                const opt2 = document.createElement("option");
                opt2.value = oid;
                opt2.dataset.region = region;
                opt2.textContent = displayText;
                moveSelect.appendChild(opt2);

                const suggest1 = document.createElement("option");
                // Query suggestions show only OID. Do not show NA/EU/ASIA here.
                suggest1.value = oid;
                queryList.appendChild(suggest1);

                const suggest2 = document.createElement("option");
                suggest2.value = oid;
                suggest2.label = region;
                moveList.appendChild(suggest2);
            }

            const queryHasOld = [...querySelect.options].some(o => o.value === oldQuery);
            const moveHasOld = [...moveSelect.options].some(o => o.value === oldMove);

            if (queryHasOld) querySelect.value = oldQuery;
            if (moveHasOld) moveSelect.value = oldMove;

            // One visible combobox field: show the preserved OID if available,
            // otherwise show the first available OID so the UI does not look empty.
            if (queryInput) {
                queryInput.value = queryHasOld ? oldQuery : (querySelect.value || "");
            }
            if (moveInput) {
                moveInput.value = moveHasOld ? oldMove : (moveSelect.value || "");
            }

            syncHiddenOid("query-oid-select", "query-oid-input", "query-oid-final");
            syncHiddenOid("move-oid-select", "move-oid-input", "move-oid-final");
            updateMoveRegionInfo();

            const noDataMessages = document.querySelectorAll(".no-data-message");
            for (const message of noDataMessages) {
                message.classList.toggle("hidden", directoryItemsCache.length > 0);
            }
        }

        function renderResult(data, shouldScroll = false) {
            const resultArea = document.getElementById("result-area");
            let html = "";

            if (data.steps && data.steps.length > 0) {
                html += `
                    <section class="card full">
                        <h2>Execution Steps</h2>
                        <ol class="steps">
                            ${data.steps.map(step => `<li>${escapeHtml(step)}</li>`).join("")}
                        </ol>
                    </section>
                `;
            }

            if (data.error) {
                html += `
                    <section class="card full">
                        <h2 style="color:#dc2626;">Error / Failure Result</h2>
                        <pre>${escapeHtml(data.error)}</pre>
                        <div class="note">Nếu lỗi xuất hiện sau khi kill node, đây là kết quả đúng: client retry/báo lỗi, không crash.</div>
                    </section>
                `;
            }

            if (data.user) {
                html += `
                    <section class="card full">
                        <h2>User Object Result</h2>
                        <pre>${escapeHtml(JSON.stringify(data.user, null, 2))}</pre>
                    </section>
                `;
            }

            resultArea.innerHTML = html;

            if (shouldScroll && html) {
                resultArea.scrollIntoView({ behavior: "smooth", block: "start" });
            }
        }

        async function refreshState() {
            const response = await fetch("/api/state", { method: "GET" });
            const state = await response.json();
            renderHealth(state.health);
            renderDirectory(state);
        }

        function updateMoveRegionInfo() {
            const newRegionSelect = document.getElementById("new-region");
            const currentRegionText = document.getElementById("current-region");
            const warning = document.getElementById("same-region-warning");
            const manualWarning = document.getElementById("manual-oid-warning");

            if (!newRegionSelect || !currentRegionText) return;

            const oid = syncHiddenOid("move-oid-select", "move-oid-input", "move-oid-final");
            const currentRegion = getRegionForOid(oid);
            currentRegionText.textContent = currentRegion || "UNKNOWN";

            for (const option of newRegionSelect.options) {
                option.disabled = currentRegion ? option.value === currentRegion : false;
            }

            if (currentRegion && newRegionSelect.value === currentRegion) {
                for (const option of newRegionSelect.options) {
                    if (!option.disabled) {
                        newRegionSelect.value = option.value;
                        break;
                    }
                }
            }

            if (warning) {
                warning.style.display = currentRegion && newRegionSelect.value === currentRegion ? "block" : "none";
            }

            if (manualWarning) {
                const inputValue = (document.getElementById("move-oid-input")?.value || "").trim();
                manualWarning.style.display = inputValue && !currentRegion ? "block" : "none";
            }
        }

        document.addEventListener("DOMContentLoaded", function () {
            const refreshBtn = document.getElementById("refresh-btn");
            const generateBtn = document.getElementById("generate-btn");
            const queryForm = document.getElementById("query-form");
            const moveForm = document.getElementById("move-form");
            const createUserForm = document.getElementById("create-user-form");
            const generateCreateOidBtn = document.getElementById("generate-create-oid-btn");
            const querySelect = document.getElementById("query-oid-select");
            const queryInput = document.getElementById("query-oid-input");
            const moveSelect = document.getElementById("move-oid-select");
            const moveInput = document.getElementById("move-oid-input");
            const newRegionSelect = document.getElementById("new-region");
            const killNodeBtn = document.getElementById("kill-node-btn");
            const startNodeBtn = document.getElementById("start-node-btn");
            const failureRegionSelect = document.getElementById("failure-region");

            if (refreshBtn) {
                refreshBtn.addEventListener("click", async function (event) {
                    event.preventDefault();
                    setBusy(refreshBtn, "Refreshing...");
                    try { await refreshState(); } finally { clearBusy(refreshBtn); }
                });
            }

            if (killNodeBtn) {
                killNodeBtn.addEventListener("click", async function (event) {
                    event.preventDefault();
                    const region = failureRegionSelect ? failureRegionSelect.value : "EU";
                    if (!confirm(`Kill selected service: ${region}?`)) return;
                    setBusy(killNodeBtn, "Killing...");
                    try {
                        const response = await fetch("/api/kill-node", {
                            method: "POST",
                            headers: { "Content-Type": "application/json" },
                            body: JSON.stringify({ region })
                        });
                        const data = await response.json();
                        renderResult(data, false);
                        await refreshState();
                    } finally {
                        clearBusy(killNodeBtn);
                    }
                });
            }

            if (startNodeBtn) {
                startNodeBtn.addEventListener("click", async function (event) {
                    event.preventDefault();
                    const region = failureRegionSelect ? failureRegionSelect.value : "EU";
                    setBusy(startNodeBtn, "Starting...");
                    try {
                        const response = await fetch("/api/start-node", {
                            method: "POST",
                            headers: { "Content-Type": "application/json" },
                            body: JSON.stringify({ region })
                        });
                        const data = await response.json();
                        renderResult(data, false);
                        await refreshState();
                    } finally {
                        clearBusy(startNodeBtn);
                    }
                });
            }

            if (generateBtn) {
                generateBtn.addEventListener("click", async function (event) {
                    event.preventDefault();
                    setBusy(generateBtn, "Generating...");
                    try {
                        const response = await fetch("/api/generate-data", { method: "POST" });
                        const data = await response.json();
                        renderResult(data, false);
                        await refreshState();
                    } finally {
                        clearBusy(generateBtn);
                    }
                });
            }

            if (queryForm) {
                queryForm.addEventListener("submit", async function (event) {
                    event.preventDefault();
                    const button = queryForm.querySelector("button[type='submit']");
                    setBusy(button, "Querying...");
                    try {
                        syncHiddenOid("query-oid-select", "query-oid-input", "query-oid-final");
                        const formData = new FormData(queryForm);
                        const response = await fetch("/api/query", { method: "POST", body: formData });
                        const data = await response.json();
                        renderResult(data, true);
                        await refreshState();
                    } finally {
                        clearBusy(button);
                    }
                });
            }

            if (moveForm) {
                moveForm.addEventListener("submit", async function (event) {
                    event.preventDefault();
                    const button = moveForm.querySelector("button[type='submit']");
                    setBusy(button, "Moving...");
                    try {
                        syncHiddenOid("move-oid-select", "move-oid-input", "move-oid-final");
                        const formData = new FormData(moveForm);
                        const response = await fetch("/api/move", { method: "POST", body: formData });
                        const data = await response.json();
                        renderResult(data, true);
                        await refreshState();
                    } finally {
                        clearBusy(button);
                    }
                });
            }

            if (generateCreateOidBtn) {
                generateCreateOidBtn.addEventListener("click", function (event) {
                    event.preventDefault();
                    const oidInput = document.getElementById("create-oid");
                    if (oidInput) oidInput.value = generateUuidValue();
                });
            }

            if (createUserForm) {
                createUserForm.addEventListener("submit", async function (event) {
                    event.preventDefault();
                    const button = createUserForm.querySelector("button[type='submit']");
                    setBusy(button, "Creating...");
                    try {
                        const formData = new FormData(createUserForm);
                        const response = await fetch("/api/create-user", { method: "POST", body: formData });
                        const data = await response.json();
                        renderResult(data, true);
                        await refreshState();

                        if (!data.error && data.user) {
                            const createdOid = data.user.oid || "";
                            const queryInput = document.getElementById("query-oid-input");
                            const moveInput = document.getElementById("move-oid-input");
                            if (queryInput) queryInput.value = createdOid;
                            if (moveInput) moveInput.value = createdOid;
                            createUserForm.reset();
                        }
                    } finally {
                        clearBusy(button);
                    }
                });
            }

            if (querySelect) {
                querySelect.addEventListener("change", function () {
                    fillManualOidFromSelect("query-oid-select", "query-oid-input");
                    syncHiddenOid("query-oid-select", "query-oid-input", "query-oid-final");
                });
            }
            if (queryInput) {
                queryInput.addEventListener("input", function () {
                    syncSelectFromInput("query-oid-select", "query-oid-input");
                    syncHiddenOid("query-oid-select", "query-oid-input", "query-oid-final");
                });
            }
            if (moveSelect) {
                moveSelect.addEventListener("change", function () {
                    fillManualOidFromSelect("move-oid-select", "move-oid-input");
                    updateMoveRegionInfo();
                });
            }
            if (moveInput) moveInput.addEventListener("input", updateMoveRegionInfo);
            if (newRegionSelect) newRegionSelect.addEventListener("change", updateMoveRegionInfo);
            refreshState();
        });
    </script>
</head>

<body>
<header>
    <h1>Distributed Social Media Profiles - Demo UI</h1>
    <p>Horizontal Object Fragmentation by Region | OID remains unchanged when moving users</p>
</header>

<main>
    <div class="grid">
        <section class="card">
            <h2>1. System Health</h2>
            <div id="health-box"></div>

            <button id="refresh-btn" type="button">Refresh</button>

            <label style="margin-top: 12px;">Chọn service để test fail case</label>
            <select id="failure-region">
                <optgroup label="Regional Nodes">
                    <option value="NA">Node NA</option>
                    <option value="EU" selected>Node EU</option>
                    <option value="ASIA">Node ASIA</option>
                </optgroup>
                <optgroup label="Directory Servers">
                    <option value="DIRECTORY_5000">Directory 5000</option>
                    <option value="DIRECTORY_5010">Directory 5010</option>
                    <option value="DIRECTORY_5020">Directory 5020</option>
                </optgroup>
            </select>

            <button id="kill-node-btn" type="button" style="background:#dc2626;">Kill Selected Service</button>
            <button id="start-node-btn" type="button" style="background:#16a34a;">Restart Selected Service</button>

            <div class="note" style="margin-top: 12px;">
                Có thể kill/restart NA, EU, ASIA hoặc từng Directory Server. Nếu Directory 5000 bị kill,
                hệ thống vẫn có thể fallback sang Directory 5010 hoặc 5020 nếu các replica đó còn ALIVE.
            </div>
        </section>

        <section class="card">
            <h2>2. Directory Mapping Preview</h2>
            <table>
                <tr>
                    <th>OID</th>
                    <th>Region</th>
                </tr>
                <tbody id="directory-preview-body"></tbody>
            </table>

            <p><strong>Total OIDs:</strong> <span id="directory-count">0</span></p>

            <div id="directory-empty-warning" class="note warning-note hidden">
                Chưa đọc được OID nào. Hãy bấm nút Generate Data bên dưới hoặc chạy:
                <br><strong>python generate_data.py</strong>
                <br><button id="generate-btn" type="button">Generate 300 Users</button>
            </div>

            <p class="small">
                Storage: <span id="directory-file"></span>
            </p>
        </section>

        <section class="card">
            <h2>3. Query User by OID</h2>
            <form id="query-form">
                <input type="hidden" name="oid" id="query-oid-final">

                <label>Chọn hoặc nhập OID</label>
                <select id="query-oid-select" style="display:none;"></select>
                <input id="query-oid-input" type="text" list="query-oid-suggestions" placeholder="Chọn/gõ/dán OID, ví dụ: 03b0a9f9-...">
                <datalist id="query-oid-suggestions"></datalist>
                <div class="field-hint">
                    Có thể gõ để hiện gợi ý OID có sẵn hoặc dán OID thủ công. Phần Query chỉ hiển thị OID, không hiển thị region.
                </div>

                <div class="note warning-note no-data-message hidden" style="margin-top: 10px;">
                    Dropdown đang trống vì chưa có dữ liệu trong MySQL Directory table.
                </div>

                <button type="submit">Query User</button>
            </form>

            <div class="note" style="margin-top: 12px;">
                Client chỉ nhập/chọn một OID trong cùng một ô. Ở phần Query không hiển thị region trước; hệ thống sẽ hỏi Directory Server để tìm region, sau đó mới gọi đúng Regional Node.
            </div>
        </section>

        <section class="card">
            <h2>4. Move User to Another Region</h2>
            <form id="move-form">
                <input type="hidden" name="oid" id="move-oid-final">

                <label>Chọn hoặc nhập OID</label>
                <select id="move-oid-select" style="display:none;"></select>
                <input id="move-oid-input" type="text" list="move-oid-suggestions" placeholder="Chọn/gõ/dán OID cần move">
                <datalist id="move-oid-suggestions"></datalist>
                <div class="field-hint">
                    Có thể gõ để hiện gợi ý OID có sẵn hoặc dán OID thủ công. Nếu OID có trong Directory, hệ thống sẽ tự hiện khu vực hiện tại.
                </div>

                <div class="note" style="margin-top: 10px;">
                    Khu vực hiện tại theo Directory:
                    <strong id="current-region">...</strong>
                </div>

                <div id="manual-oid-warning" class="note warning-note" style="margin-top: 10px; display:none;">
                    OID nhập tay chưa có trong Directory. Nếu bấm Move, hệ thống sẽ báo lỗi lookup OID.
                </div>

                <label>Region mới</label>
                <select name="new_region" id="new-region">
                    <option value="NA">NA</option>
                    <option value="EU">EU</option>
                    <option value="ASIA">ASIA</option>
                </select>

                <div id="same-region-warning" class="note warning-note" style="margin-top: 10px; display:none;">
                    Region mới đang trùng với khu vực hiện tại. Hãy chọn region khác để chứng minh thao tác move.
                </div>

                <div class="note warning-note no-data-message hidden" style="margin-top: 10px;">
                    Chưa có OID để move. Hãy tạo dữ liệu trước.
                </div>

                <button type="submit">Move User</button>
            </form>

            <div class="note" style="margin-top: 12px;">
                Phần này cho phép chọn OID có sẵn hoặc nhập OID thủ công. Khi move, OID không đổi; hệ thống cập nhật Directory và chuyển object sang node mới.
            </div>
        </section>

        <section class="card full">
            <h2>5. Create User Object Manually</h2>
            <form id="create-user-form">
                <label>OID</label>
                <div class="manual-oid-row">
                    <input id="create-oid" name="oid" type="text" placeholder="Nhập OID thủ công hoặc bấm Generate UUID" required>
                    <button id="generate-create-oid-btn" type="button">Generate UUID</button>
                </div>
                <div class="field-hint">
                    Nếu OID đã tồn tại trong Directory, hệ thống sẽ báo trùng OID và không tạo user mới.
                </div>

                <label>Username</label>
                <input name="username" type="text" placeholder="Ví dụ: hoang_demo" required>

                <label>Bio</label>
                <input name="bio" type="text" placeholder="Mô tả ngắn về user object">

                <label>Region</label>
                <select name="region" required>
                    <option value="NA">NA</option>
                    <option value="EU">EU</option>
                    <option value="ASIA">ASIA</option>
                </select>

                <label>Interests</label>
                <input name="interests" type="text" placeholder="Ví dụ: music, football, ai">
                <div class="field-hint">
                    Nhập các sở thích cách nhau bằng dấu phẩy. Ví dụ: music, football, ai
                </div>

                <button type="submit">Create User Object</button>
            </form>

            <div class="note" style="margin-top: 12px;">
                Chức năng này thêm một User object mới vào Regional Node đã chọn, sau đó đăng ký OID vào Directory Server.
                Nếu OID bị trùng, hệ thống báo lỗi và không ghi đè dữ liệu cũ.
            </div>
        </section>

        <div id="result-area" class="full"></div>
    </div>
</main>
</body>
</html>
"""


# ========================= ROUTES =========================

@app.route("/", methods=["GET"])
def index():
    """Render trang web Demo UI chính."""
    return render_template_string(HTML)


@app.route("/api/state", methods=["GET"])
def api_state():
    """API cho front-end lấy health + directory preview để refresh giao diện."""
    return jsonify(get_ui_state())


@app.route("/api/generate-data", methods=["POST"])
def api_generate_data():
    """
    API chạy generate_data.py từ Demo UI.

    Dùng khi MySQL chưa có dữ liệu hoặc muốn reset lại 300 users.
    Hàm dùng subprocess để gọi file generate_data.py bằng đúng Python hiện tại.
    """
    try:
        env = os.environ.copy()
        env["PYTHONIOENCODING"] = "utf-8"

        result = subprocess.run(
            [sys.executable, os.path.join(BASE_DIR, "generate_data.py")],
            cwd=BASE_DIR,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=env,
            check=False,
        )

        output = (result.stdout or "") + ("\n" + result.stderr if result.stderr else "")

        return jsonify({
            "steps": [
                "Run generate_data.py to insert 300 users into MySQL.",
                output.strip() or "No output returned.",
                "Refresh Directory Mapping Preview after generation."
            ],
            "error": None if result.returncode == 0 else output.strip(),
            "user": None,
        })

    except Exception as exc:
        return jsonify({
            "steps": ["Failed to run generate_data.py from Demo UI."],
            "error": str(exc),
            "user": None,
        })


@app.route("/api/create-user", methods=["POST"])
def api_create_user():
    """API nhận form Create User Object Manually từ giao diện."""
    oid = request.form.get("oid", "").strip()
    username = request.form.get("username", "").strip()
    bio = request.form.get("bio", "").strip()
    region = request.form.get("region", "").strip().upper()
    interests_text = request.form.get("interests", "").strip()

    user, steps, error = create_user_object_manually(
        oid=oid,
        username=username,
        bio=bio,
        region=region,
        interests_text=interests_text,
    )

    return jsonify({
        "steps": steps,
        "error": error,
        "user": user,
    })


@app.route("/api/query", methods=["POST"])
def api_query():
    """API xử lý Query User by OID từ giao diện."""
    oid = request.form.get("oid", "").strip()
    if not oid:
        return jsonify({"steps": [], "error": "OID is required. Directory is empty or no OID was selected.", "user": None})

    user, steps, error = query_user_by_oid(oid)
    return jsonify({"steps": steps, "error": error, "user": user})


@app.route("/api/move", methods=["POST"])
def api_move():
    """API xử lý Move User sang region khác từ giao diện."""
    oid = request.form.get("oid", "").strip()
    new_region = request.form.get("new_region", "").strip()

    if not oid:
        return jsonify({"steps": [], "error": "OID is required. Directory is empty or no OID was selected.", "user": None})
    if not new_region:
        return jsonify({"steps": [], "error": "New region is required.", "user": None})

    user, steps, error = move_user(oid, new_region)
    return jsonify({"steps": steps, "error": error, "user": user})


@app.route("/api/kill-node", methods=["POST"])
def api_kill_node():
    """API kill Regional Node được chọn để demo failure case."""
    data = request.get_json(silent=True) or {}
    region = data.get("region", "EU").upper()
    ok, message = kill_node_process(region)

    return jsonify({
        "steps": [
            f"Requested failure demo: Kill service {region}.",
            message,
            "Refresh System Health to verify node status.",
            "If a Regional Node was killed, query an OID in that node. If a Directory was killed, query any OID to test replica fallback.",
        ],
        "error": None if ok else message,
        "user": None,
    })


@app.route("/api/start-node", methods=["POST"])
def api_start_node():
    """API restart Regional Node đã kill để demo recovery."""
    data = request.get_json(silent=True) or {}
    region = data.get("region", "EU").upper()
    ok, message = start_node_process(region)

    return jsonify({
        "steps": [
            f"Requested restart: service {region}.",
            message,
            "Refresh System Health to verify node status.",
            "Query again to prove recovery or Directory replica fallback.",
        ],
        "error": None if ok else message,
        "user": None,
    })


if __name__ == "__main__":
    print("Demo UI running at http://127.0.0.1:8000")
    print("Project folder:", BASE_DIR)
    print("Storage: distributed MySQL servers")
    print("Directory replicas:", ", ".join(DIRECTORY_URLS))
    print("Make sure Docker MySQL servers, at least one Directory Server, and all Regional Nodes are running.")
    app.run(host="127.0.0.1", port=8000, debug=False, use_reloader=False)
